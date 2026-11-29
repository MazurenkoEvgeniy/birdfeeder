"""Export the results of one completed, private review queue."""
import argparse
import json
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sparrow_review import SPARROW_NAMES, promote_species


def export(db, day, expected, verified=None):
    timezone = ZoneInfo('Europe/Moscow')
    start = datetime.combine(day, time(), timezone).timestamp()
    end = datetime.combine(day + timedelta(days=1), time(), timezone).timestamp()
    with sqlite3.connect(db.as_uri() + '?mode=ro', uri=True) as queue:
        rows = queue.execute("""
            SELECT id, result, state, acknowledged, manifest FROM jobs
            WHERE json_extract(manifest,'$.selection.retry_pass')=2
              AND json_extract(manifest,'$.visits[0].start')>=?
              AND json_extract(manifest,'$.visits[0].start')<?
            ORDER BY created
        """, (start, end)).fetchall()
    if len(rows) != expected or any(state != 'done' or not acknowledged
                                    for _, _, state, acknowledged, _ in rows):
        raise ValueError('review is incomplete or has not been acknowledged by WB')
    jobs = []
    verified = dict(verified or {})
    if any(name not in SPARROW_NAMES for name in verified.values()):
        raise ValueError('invalid verified sparrow species')
    for ident, encoded, _, _, manifest in rows:
        result = json.loads(encoded)
        for visit in result['visits']:
            promote_species(visit, verified_species=verified.pop(visit['visit_id'], None))
        jobs.append({'id': ident, 'result': result,
                     'frames_at': [frame['at'] for frame in json.loads(manifest)['frames']]})
    if verified:
        raise ValueError('a manually verified visit is absent from the review')
    return {'date': day.isoformat(), 'expected': expected, 'jobs': jobs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('date', type=date.fromisoformat)
    parser.add_argument('expected', type=int)
    parser.add_argument('--verified', action='append', default=[],
                        metavar='VISIT_ID=SCIENTIFIC_NAME')
    parser.add_argument('--db', type=Path, default=Path('/var/lib/birdfeeder/ai/queue.sqlite3'))
    args = parser.parse_args()
    verified = dict(item.split('=', 1) for item in args.verified)
    print(json.dumps(export(args.db.resolve(), args.date, args.expected, verified), ensure_ascii=False))


if __name__ == '__main__':
    main()
