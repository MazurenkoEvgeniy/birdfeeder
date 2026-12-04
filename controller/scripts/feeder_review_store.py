"""Owner decisions for first sightings. SQLite belongs to the recorder."""
import json
import secrets
import sqlite3
import time
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

CONFIG = Path('/config/.storage/feeder-species-review.json')
TZ = ZoneInfo('Europe/Moscow')

SCHEMA = """
CREATE TABLE IF NOT EXISTS species_reviews(
 id TEXT PRIMARY KEY, species_id TEXT NOT NULL, scientific_name TEXT NOT NULL,
 name TEXT NOT NULL, created REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
 decided REAL, selected TEXT, announced INTEGER, reminded_on TEXT,
 public_message INTEGER, publication TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS species_review_pending
 ON species_reviews(species_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS species_review_evidence(
 review_id TEXT NOT NULL REFERENCES species_reviews(id), visit_id TEXT NOT NULL,
 clip_id TEXT, observed REAL NOT NULL, score REAL NOT NULL, event_ids TEXT NOT NULL, rejected INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(review_id, visit_id)
);
"""


def open_store(path):
    conn = sqlite3.connect(path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    return conn


def seed(conn):
    """Register already observed species before enabling the importer gate."""
    conn.executescript(SCHEMA)
    with conn:
        conn.execute("""INSERT OR IGNORE INTO meta(k,v)
            SELECT DISTINCT 'review:known:' || o.species_id,'1'
            FROM visits v JOIN ai_analyses a ON a.id=v.latest_ai_analysis_id
            JOIN bird_observations o ON o.analysis_id=a.id WHERE a.status='identified'""")


def stage(conn, registration, clip_id, species):
    """Part of the same transaction that imports the model result."""
    if not CONFIG.exists():
        return species
    visit = registration['visit_id']
    observed_row = conn.execute('SELECT started_at FROM visits WHERE id=?', (visit,)).fetchone()
    if observed_row is None:
        raise ValueError('missing review visit')
    known = []
    for sid, scientific, name, score in species:
        if scientific == 'Passer sp' or conn.execute(
            "SELECT 1 FROM meta WHERE k IN (?,?)",
            ('review:known:' + sid, 'new-species:' + sid),
        ).fetchone():
            known.append((sid, scientific, name, score))
            continue
        if conn.execute("""SELECT 1 FROM species_review_evidence e
                JOIN species_reviews r ON r.id=e.review_id
                WHERE r.species_id=? AND e.visit_id=?""", (sid, visit)).fetchone():
            continue
        row = conn.execute(
            "SELECT id FROM species_reviews WHERE species_id=? AND status='pending'", (sid,),
        ).fetchone()
        ident = row['id'] if row else secrets.token_hex(8)
        if row is None:
            conn.execute('INSERT INTO species_reviews(id,species_id,scientific_name,name,created) VALUES(?,?,?,?,?)',
                         (ident, sid, scientific, name, time.time()))
        conn.execute('INSERT INTO species_review_evidence(review_id,visit_id,clip_id,observed,score,event_ids) VALUES(?,?,?,?,?,?)',
                     (ident, visit, clip_id, observed_row[0], score, json.dumps(registration['event_ids'])))
    return known


def is_test_review(row):
    return row['scientific_name'] == 'Feeder test' and row['species_id'].startswith('test-review:')


def record_choice(conn, ident, visit, approve, now=None):
    """A repeated button cannot create a second decision or publication."""
    row = conn.execute('SELECT * FROM species_reviews WHERE id=?', (ident,)).fetchone()
    if row is None or row['status'] != 'pending':
        return False
    evidence = conn.execute(
        'SELECT * FROM species_review_evidence WHERE review_id=? AND visit_id=? AND rejected=0', (ident, visit)
    ).fetchone()
    if evidence is None:
        return False
    now = time.time() if now is None else now
    if not approve:
        conn.execute('UPDATE species_review_evidence SET rejected=1 WHERE review_id=? AND visit_id=?',(ident,visit))
        if conn.execute('SELECT 1 FROM species_review_evidence WHERE review_id=? AND rejected=0',(ident,)).fetchone():
            return True
    status = 'approved' if approve else 'rejected'
    conn.execute('UPDATE species_reviews SET status=?,decided=?,selected=?,publication=? WHERE id=?',
                 (status, now, visit, 'ready' if approve and not is_test_review(row) else None, ident))
    if not approve or is_test_review(row):
        return True
    conn.execute('INSERT OR IGNORE INTO meta(k,v) VALUES(?,?)', ('review:known:' + row['species_id'], '1'))
    conn.execute('INSERT OR IGNORE INTO species(id,russian_name,scientific_name) VALUES(?,?,?)',
                 (row['species_id'], row['name'], row['scientific_name']))
    for event_id in json.loads(evidence['event_ids']):
        source = conn.execute('''SELECT a.* FROM visits v JOIN ai_analyses a
            ON a.id=v.latest_ai_analysis_id WHERE v.id=?''', (event_id,)).fetchone()
        if source is None:
            continue
        analysis_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'review:{ident}:{event_id}'))
        details = json.loads(source['result_json'] or '{}')
        details.update(reason='owner_confirmed', manual_review={'review_id': ident})
        conn.execute('INSERT INTO ai_analyses(id,visit_id,model,model_version,status,analyzed_at,result_json) VALUES(?,?,?,?,?,?,?)',
                     (analysis_id,event_id,source['model'],source['model_version'],'identified',now,json.dumps(details)))
        existing = {o['species_id']:(o['bird_count'],o['confidence']) for o in conn.execute(
            'SELECT * FROM bird_observations WHERE analysis_id=?', (source['id'],))}
        existing[row['species_id']] = (None, evidence['score'])
        for sid, (count, confidence) in existing.items():
            observation_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'{analysis_id}:{sid}'))
            conn.execute('INSERT INTO bird_observations(id,analysis_id,species_id,bird_count,confidence) VALUES(?,?,?,?,?)',
                         (observation_id,analysis_id,sid,count,confidence))
        conn.execute("UPDATE visits SET latest_ai_analysis_id=?,ai_status='identified',updated_at=? WHERE id=?",
                     (analysis_id,now,event_id))
        conn.execute('INSERT OR IGNORE INTO meta(k,v) VALUES(?,?)',
                     ('ai:manual:'+event_id,json.dumps({'review_id':ident,'action':'confirmed_species'})))
    return True


def reminder_date(created, sent, last, now):
    today = now.date().isoformat()
    deadline = now.replace(hour=20, minute=0, second=0, microsecond=0)
    if now >= deadline and last != today and sent and max(created, sent) < deadline.timestamp():
        return today
    return None
