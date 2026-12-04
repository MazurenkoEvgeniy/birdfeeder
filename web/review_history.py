"""Private, read-only snapshot of species reviews received from Wiren Board."""
import hashlib
import hmac
import json
import re
from pathlib import Path


def upload(handler, connect):
    if not handler.authorized():
        return handler.reply(401, {'error': 'Unauthorized'})
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if not 0 < size <= 3_000_000:
            return handler.reply(413, {'error': 'Invalid size'})
        envelope = json.loads(handler.rfile.read(size))
        revision = envelope['revision']
        key_hash = envelope['key_hash']
        reviews = envelope['reviews']
        if type(revision) is not int or not re.fullmatch(r'[a-f0-9]{64}', key_hash):
            raise ValueError('review envelope')
        if not isinstance(reviews, list) or len(reviews) > 5000:
            raise ValueError('review list')
        data = json.dumps(reviews, ensure_ascii=False, allow_nan=False)
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            previous = db.execute("SELECT v FROM state WHERE k='review_revision'").fetchone()
            if previous is None or int(previous[0]) <= revision:
                db.executemany('INSERT OR REPLACE INTO state(k,v) VALUES(?,?)',
                               [('review_revision',str(revision)),('review_key_hash',key_hash),('review_history',data)])
        return handler.reply(200, {'revision': revision})
    except (ValueError, KeyError, TypeError):
        return handler.reply(400, {'error': 'Invalid review data'})


def download(handler, connect):
    supplied = handler.headers.get('Authorization','')
    if not re.fullmatch(r'Bearer [a-zA-Z0-9_-]{43}',supplied):
        return handler.reply(401, {'error': 'Закрытый раздел'})
    fingerprint = hashlib.sha256(supplied[7:].encode()).hexdigest()
    with connect() as db:
        data = dict(db.execute("SELECT k,v FROM state WHERE k IN ('review_key_hash','review_history')"))
    if not hmac.compare_digest(fingerprint,data.get('review_key_hash','')):
        return handler.reply(401, {'error': 'Закрытый раздел'})
    return handler.reply(200, {'reviews': json.loads(data.get('review_history','[]'))})


def page(handler, root):
    body = (Path(root)/'static'/'reviews.html').read_bytes()
    handler.send_response(200)
    handler.send_header('Content-Type','text/html; charset=utf-8')
    handler.send_header('Cache-Control','no-store')
    handler.send_header('Referrer-Policy','no-referrer')
    handler.send_header('X-Content-Type-Options','nosniff')
    handler.send_header('Content-Length',str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
