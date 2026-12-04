import sqlite3
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'controller/scripts'))
import feeder_review_store as store


class SpeciesReviewTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript((ROOT / 'database/schema.sql').read_text())
        self.db.execute("INSERT INTO cameras(id,name,timezone,created_at,updated_at) VALUES('camera','Camera','Europe/Moscow',0,0)")
        for visit in ('first', 'second'):
            self.db.execute("INSERT INTO visits(id,camera_id,started_at,source) VALUES(?,'camera',1,'motion')", (visit,))
            self.db.execute("INSERT INTO ai_analyses(id,visit_id,status) VALUES(?,?,'unknown')", (visit, visit))
            self.db.execute('UPDATE visits SET latest_ai_analysis_id=? WHERE id=?', (visit, visit))
        store.seed(self.db)

    def test_new_species_requires_owner_and_rejection_tries_next_clip(self):
        candidate = ('bird', 'Example bird', 'Птица', .9)
        with patch.object(store, 'CONFIG', ROOT / 'config/examples/feeder-species-review.json'):
            for visit in ('first', 'second'):
                self.assertEqual(store.stage(self.db, {'visit_id': visit, 'event_ids': [visit]}, None, [candidate]), [])
        review = self.db.execute('SELECT * FROM species_reviews').fetchone()
        self.assertEqual(self.db.execute('SELECT count(*) FROM bird_observations').fetchone()[0], 0)
        self.assertTrue(store.record_choice(self.db, review['id'], 'first', False))
        self.assertEqual(self.db.execute('SELECT status FROM species_reviews').fetchone()[0], 'pending')
        self.assertTrue(store.record_choice(self.db, review['id'], 'second', True))
        self.assertFalse(store.record_choice(self.db, review['id'], 'second', True))
        state = self.db.execute('SELECT status,publication,selected FROM species_reviews').fetchone()
        self.assertEqual(tuple(state), ('approved', 'ready', 'second'))
        self.assertEqual(self.db.execute('SELECT species_id FROM bird_observations').fetchone()[0], 'bird')
        self.assertIsNotNone(self.db.execute("SELECT v FROM meta WHERE k='ai:manual:second'").fetchone())

    def test_test_approval_is_never_public_or_counted(self):
        self.db.execute("INSERT INTO species_reviews(id,species_id,scientific_name,name,created) VALUES('test','test-review:1','Feeder test','Тест',1)")
        self.db.execute("INSERT INTO species_review_evidence(review_id,visit_id,observed,score,event_ids) VALUES('test','first',1,1,'[\"first\"]')")
        self.assertTrue(store.record_choice(self.db, 'test', 'first', True))
        self.assertEqual(tuple(self.db.execute('SELECT status,publication,public_message FROM species_reviews').fetchone()), ('approved', None, None))
        self.assertEqual(self.db.execute('SELECT count(*) FROM species').fetchone()[0], 0)

    def test_reminder_only_after_cutoff_and_once_per_evening(self):
        deadline = datetime(2026, 12, 4, 20, tzinfo=store.TZ)
        sent = deadline.timestamp() - 300
        self.assertIsNone(store.reminder_date(sent, sent, None, deadline.replace(hour=19)))
        self.assertEqual(store.reminder_date(sent, sent, None, deadline), '2026-12-04')
        self.assertIsNone(store.reminder_date(sent, sent, '2026-12-04', deadline))
        self.assertIsNone(store.reminder_date(sent, None, None, deadline))
