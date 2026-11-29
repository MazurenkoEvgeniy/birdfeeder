"""Offline species suggestions for visits with a confirmed WatchMyBirds sparrow."""
import hashlib

from PIL import Image, ImageFilter, ImageStat

from accuracy import square_bounds

SPARROW_NAMES = {'Passer domesticus': 'Домовый воробей', 'Passer montanus': 'Полевой воробей'}
MAX_CROPS = 6
MIN_AGREEMENT = {'Passer domesticus': 5, 'Passer montanus': 2}


def sharp_crop(image, box, at):
    width, height = box[2:] - box[:2]
    if min(width, height) < 32:
        return None
    crop = image.crop(square_bounds(box, image.size))
    crop.thumbnail((224, 224), Image.Resampling.LANCZOS)
    gray = crop.convert('L')
    edges = gray.filter(ImageFilter.FIND_EDGES).crop((2, 2, gray.width - 2, gray.height - 2))
    quality = ImageStat.Stat(edges).var[0]
    return (at, quality, crop) if quality >= 45 else None


def classify_crops(crops, models):
    torch, visual, scale, features, _, normalize, labels, verifier = models
    with torch.inference_mode():
        for at, _, crop in crops:
            vector = visual(normalize(crop).unsqueeze(0))
            vector = vector / vector.norm(dim=-1, keepdim=True)
            votes = []
            for bank in (features, verifier):
                similarities = (vector @ bank)[0]
                scores = (similarities * scale).softmax(dim=0).topk(2)
                index = int(scores.indices[0])
                sci = labels[index][0] if index < len(labels) else None
                score = float(scores.values[0])
                margin = score - float(scores.values[1])
                min_score, min_margin = (.65, .25) if sci == 'Passer domesticus' else (.5, .15)
                if sci not in SPARROW_NAMES or score < min_score or margin < min_margin:
                    break
                votes.append(sci)
            if len(votes) == 2 and votes[0] == votes[1]:
                yield at, votes[0]


def review_visits(windows, results, crops, score_crops):
    for window, result in zip(windows, results):
        if not any(label['scientific_name'] == 'Passer sp' for label in result['species']):
            continue
        selected = []
        times, digests = set(), set()
        candidates = (entry for entry in crops if window['start'] <= entry[0] <= window['end'])
        for at, quality, crop in sorted(candidates, key=lambda entry: -entry[1]):
            digest = hashlib.sha256(crop.tobytes()).digest()
            if digest in digests or any(abs(at - earlier) < .35 for earlier in times):
                continue
            selected.append((at, quality, crop))
            times.add(at)
            digests.add(digest)
            if len(selected) == MAX_CROPS:
                break
        evidence = {'status': 'uncertain', 'tested_frames': len(selected)}
        if len(selected) >= 2:
            try:
                votes = list(score_crops(selected))
            except Exception as exc:
                print('SPARROW_REVIEW_ERROR', type(exc).__name__, flush=True)
                evidence['status'] = 'review_error'
            else:
                species = {sci for _, sci in votes}
                if len(species) == 1:
                    sci = species.pop()
                    agreeing_frames = len({at for at, _ in votes})
                    if agreeing_frames >= MIN_AGREEMENT[sci]:
                        evidence.update(status='candidate', scientific_name=sci,
                                        agreeing_frames=agreeing_frames)
        result['sparrow_review'] = evidence


def promote_species(result, *, verified_species=None):
    """Use the supported species in place of the group label, once per visit."""
    review = result.get('sparrow_review', {})
    sci = verified_species or review.get('scientific_name')
    if sci not in SPARROW_NAMES:
        return
    if verified_species is None and (review.get('status') != 'candidate'
                                     or review.get('agreeing_frames', 0) < MIN_AGREEMENT[sci]):
        return
    genus = next((sp for sp in result['species'] if sp['scientific_name'] == 'Passer sp'), None)
    if genus is None:
        return
    ident = hashlib.sha256(sci.encode()).hexdigest()[:32]
    result['species'] = [sp for sp in result['species']
                         if sp['scientific_name'] not in ('Passer sp', sci)]
    # Queue schema keeps the confidence of the primary detection.
    result['species'].append({'id': ident, 'scientific_name': sci,
                              'russian_name': SPARROW_NAMES[sci], 'score': genus['score']})
    result['species'].sort(key=lambda species: -species['score'])
