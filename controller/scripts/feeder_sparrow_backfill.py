"""Apply one completed WatchMyBirds review to the controller's visit history."""
import argparse
import hashlib
import json
import sqlite3
import time
from datetime import date, datetime, time as midnight, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from feeder_bioclip_v2 import DB, apply_group_result, connect, identity, remember
from feeder_ai_sampling import WATCH_VERSION
from visit_groups import groups_from_db


def backfill(c, snapshot):
    day = date.fromisoformat(snapshot['date'])
    timezone = ZoneInfo('Europe/Moscow')
    start = datetime.combine(day, midnight(), timezone).timestamp()
    end = datetime.combine(day + timedelta(days=1), midnight(), timezone).timestamp()
    groups = {group['id']: group for group in groups_from_db(c, start, end)}
    jobs = snapshot['jobs']
    ids = {job['id'] for job in jobs}
    if len(ids) != len(jobs) or len(jobs) != snapshot['expected']:
        raise ValueError('incomplete or duplicate review jobs')

    prior_taxa = {row[0] for row in c.execute("""
        SELECT DISTINCT b.species_id FROM visits v
        JOIN bird_observations b ON b.analysis_id=v.latest_ai_analysis_id
    """)}
    existing_posts = c.execute("SELECT 1 FROM meta WHERE k='new-species:initialized'").fetchone()
    coverage = set()
    applied = protected = unavailable = 0
    published_taxa = set()
    for job in jobs:
        ident, result = job['id'], job['result']
        state = c.execute('SELECT v FROM meta WHERE k=?', ('ai:v2:job:' + ident,)).fetchone()
        reviewed = c.execute('SELECT 1 FROM meta WHERE k=?', ('ai:v2:reviewed:' + ident,)).fetchone()
        if not state or not reviewed or result.get('version') != WATCH_VERSION:
            raise ValueError('review job has not been imported')
        registration = json.loads(state[0])
        group = groups.get(registration['visit_id'])
        if not registration.get('review_only') or not group or group['raw_event_ids'] != registration['event_ids']:
            raise ValueError('visit changed during review')
        visit, = result['visits']
        if visit.get('reason') in ('processing_error', 'frame_extraction_failed', 'source_video_unavailable',
                                   'expired', 'no_video', 'outside_daylight'):
            unavailable += 1
            continue
        diag = visit.get('diagnostics', {})
        if diag.get('missing_source_clips', 0) == 0:
            coverage.update(registration['clip_ids'])
        else:
            matched = set()
            for clip in registration['clip_ids']:
                bounds = c.execute('SELECT started_at,ended_at FROM clips WHERE id=?', (clip,)).fetchone()
                if bounds and any(bounds[0] <= at < bounds[1] for at in job.get('frames_at', [])):
                    matched.add(clip)
            if len(matched) <= diag.get('source_clips', 0):
                coverage.update(matched)
        if any(c.execute('SELECT 1 FROM meta WHERE k=?', ('ai:manual:' + event,)).fetchone()
               for event in group['raw_event_ids']):
            protected += 1
            continue

        promotion = hashlib.sha256(('sparrow-promote:' + ident).encode()).hexdigest()
        remember(c, promotion, group, [{'id': clip} for clip in registration['clip_ids']])
        apply_group_result(c, promotion, result)
        normal_job = identity(group, registration['clip_ids'], watch=True)
        c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)', ('ai:v2:done:' + group['id'], normal_job))
        published_taxa.update(sp['id'] for sp in visit['species'])
        applied += 1

    # Retrospective publication updates the site without sending discovery posts.
    if existing_posts:
        for taxon in published_taxa - prior_taxa:
            c.execute('INSERT OR IGNORE INTO meta VALUES(?,?)',
                      ('new-species:' + taxon, json.dumps({'status': 'baseline', 'at': time.time()})))
    return {'applied': applied, 'protected': protected, 'unavailable': unavailable,
            'covered_clips': len(coverage)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    snapshot = json.loads(args.snapshot.read_text())
    with connect() as c:
        if args.apply:
            backup = DB.parent / ('birdfeeder.pre-sparrow-backfill.' + str(time.time_ns()) + '.sqlite3')
            backup.touch(mode=0o600, exist_ok=False)
            with sqlite3.connect(backup) as out:
                c.backup(out)
        c.execute('BEGIN IMMEDIATE')
        result = backfill(c, snapshot)
        if args.apply:
            c.commit()
        else:
            c.rollback()
    print('SPARROW_BACKFILL', json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
