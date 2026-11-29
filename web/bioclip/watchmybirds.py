"""WatchMyBirds classifier and locator for the existing frame queue."""
import hashlib
from pathlib import Path
import time

import numpy as np
import onnxruntime as ort
from PIL import Image
import yaml


ROOT = Path('/var/lib/birdfeeder/watchmybirds')
MODEL = 'WatchMyBirds EfficientNet-B2'
NAMES = {
    'Aegithalos caudatus': 'Длиннохвостая синица', 'Carduelis carduelis': 'Щегол',
    'Certhia brachydactyla': 'Короткопалая пищуха', 'Chloris chloris': 'Обыкновенная зеленушка',
    'Coccothraustes coccothraustes': 'Обыкновенный дубонос', 'Columba palumbus': 'Вяхирь',
    'Cyanistes caeruleus': 'Обыкновенная лазоревка', 'Dendrocopos major': 'Большой пёстрый дятел',
    'Emberiza citrinella': 'Обыкновенная овсянка', 'Erithacus rubecula': 'Зарянка',
    'Fringilla coelebs': 'Зяблик', 'Fringilla montifringilla': 'Юрок', 'Garrulus glandarius': 'Сойка',
    'Lophophanes cristatus': 'Хохлатая синица', 'Parus major': 'Большая синица', 'Passer sp': 'Воробей',
    'Phoenicurus ochruros': 'Горихвостка-чернушка', 'Phoenicurus phoenicurus': 'Обыкновенная горихвостка',
    'Pica pica': 'Сорока', 'Poecile palustris': 'Черноголовая гаичка',
    'Prunella modularis': 'Лесная завирушка', 'Pyrrhula pyrrhula': 'Обыкновенный снегирь',
    'Sitta europaea': 'Обыкновенный поползень', 'Spinus spinus': 'Чиж', 'Sturnus vulgaris': 'Обыкновенный скворец',
    'Sylvia atricapilla': 'Славка-черноголовка', 'Sylvia borin': 'Садовая славка',
    'Troglodytes troglodytes': 'Крапивник', 'Turdus merula': 'Чёрный дрозд', 'Turdus philomelos': 'Певчий дрозд',
}


def load(root=ROOT):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    models = [ort.InferenceSession(str(root / name), options, providers=['CPUExecutionProvider'])
              for name in ('det-qdq.onnx', 'best.onnx')]
    config = yaml.safe_load((root / 'model_config.yaml').read_text())
    labels = [name.replace('_', ' ') for name in (root / 'classes.txt').read_text().splitlines()]
    return (*models, config, labels)


def predict(session, values):
    return session.run(None, {session.get_inputs()[0].name: values[None].astype(np.float32)})[0][0]


def iou(first, second):
    overlap = np.maximum(0, np.minimum(first[2:], second[2:]) - np.maximum(first[:2], second[:2]))
    area = np.prod(overlap)
    return area / max(1, np.prod(first[2:] - first[:2]) + np.prod(second[2:] - second[:2]) - area)


def detect(detector, image):
    ratio = min(640 / image.width, 640 / image.height)
    resized = image.resize((int(image.width * ratio), int(image.height * ratio)), Image.Resampling.BILINEAR)
    padded = np.full((640, 640, 3), 114, dtype=np.uint8)
    padded[:resized.height, :resized.width] = np.asarray(resized)[:, :, ::-1]
    raw = predict(detector, padded.transpose(2, 0, 1))
    classes = raw[:, 5:].argmax(axis=1)
    scores = raw[:, 4] * raw[:, 5]
    center, size = raw[:, :2], raw[:, 2:4]
    boxes = np.concatenate((center - size / 2, center + size / 2), axis=1) / ratio
    keep = []
    for index in np.argsort(scores)[::-1]:
        if scores[index] < .35 or len(keep) == 4:
            break
        box = boxes[index]
        if classes[index] == 0 and np.isfinite(box).all() and not any(iou(box, other) > .5 for other in keep):
            keep.append(box)
    return keep


def classify(classifier, image, box, temp):
    center = (box[:2] + box[2:]) / 2
    side = max(box[2:] - box[:2]) * 1.1
    if not 12 <= side <= max(image.size) * 1.2:
        return None
    crop = image.crop(tuple(np.rint(np.r_[center - side/2, center + side/2]).astype(int)))
    resized = crop.resize((512, 512), Image.Resampling.BOX).resize((288, 288), Image.Resampling.BILINEAR)
    normalized = (np.asarray(resized) / 255 - [.485, .456, .406]) / [.229, .224, .225]
    logits = predict(classifier, normalized.transpose(2, 0, 1)) / temp
    exp = np.exp(logits - logits.max())
    return exp / exp.sum()


def decide(observations, visit, diagnostics):
    frames = {}
    for at, sci, score in observations:
        if visit['start'] <= at <= visit['end']:
            times = frames.setdefault(sci, {})
            times[at] = max(times.get(at, 0), score)
    found = []
    for sci, times in frames.items():
        if len(times) >= 2 and max(times) - min(times) >= .12:
            found.append({'id':hashlib.sha256(sci.encode()).hexdigest()[:32], 'scientific_name':sci,
                          'russian_name':NAMES[sci], 'score':round(max(times.values()), 4)})
    return {'visit_id':visit['id'], 'species':sorted(found,key=lambda species:-species['score'])[:10],
            'status':'identified' if found else 'unknown', 'bird_detected':bool(diagnostics['detected_crops']),
            'reason':'frame_agreement' if found else ('insufficient_evidence' if diagnostics['detected_crops'] else 'no_bird_detection'),
            'diagnostics':diagnostics}


def infer(manifest, models, *, score_sparrows=None):
    detector, classifier, config, labels = models
    temp = config['calibration']['temperature']['value']
    observations = []
    sparrow_crops = []
    detected = 0
    for frame in manifest['frames']:
        with Image.open(frame['file']) as source:
            image = source.convert('RGB')
        boxes = detect(detector, image)
        if not boxes and frame.get('view') == 'full':
            width, height = image.size
            region = (round(width*.12), round(height*.35), round(width*.67), height)
            boxes = [box + np.tile(region[:2], 2) for box in detect(detector,image.crop(region))]
        detected += len(boxes)
        for box in boxes:
            probs = classify(classifier, image, box, temp)
            if probs is None:
                continue
            index = int(probs.argmax())
            sci, score = labels[index], float(probs[index])
            threshold = config['per_species_thresholds'].get(sci.replace(' ', '_'), {}).get('gallery_threshold')
            if sci in NAMES and score >= (threshold or config['detection']['gallery_threshold']):
                observations.append((frame['at'], sci, score))
                if sci == 'Passer sp' and score_sparrows is not None:
                    from sparrow_review import sharp_crop
                    candidate = sharp_crop(image, box, frame['at'])
                    if candidate is not None:
                        sparrow_crops.append(candidate)
    diagnostics = {**manifest.get('selection',{}), 'detected_crops':detected, 'qualified_frames':len({row[0] for row in observations})}
    visits = [decide(observations, visit, diagnostics) for visit in manifest['visits']]
    if score_sparrows is not None and any(
        any(species['scientific_name'] == 'Passer sp' for species in result['species'])
        for result in visits
    ):
        from sparrow_review import review_visits
        review_visits(manifest['visits'], visits, sparrow_crops, score_sparrows)
        if (ROOT / 'promote-sparrows').is_file() and manifest.get('selection', {}).get('retry_pass') != 2:
            from sparrow_review import promote_species
            for result in visits:
                promote_species(result)
    return {'model':MODEL, 'version':manifest['version'], 'analyzed_at':time.time(), 'clip_id':manifest['clip_id'],
            'visits':visits,
            'model_revision':'e8db1c3', 'score_kind':'temperature_scaled_softmax'}
