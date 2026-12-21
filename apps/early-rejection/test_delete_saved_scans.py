import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import patch
import research_server

class DeleteSavedScansTest(unittest.TestCase):
    def test_only_scan_reports_deleted(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        reports=('daily_research_v2_saved','daily_discovery_v1_saved','weekly_a1_v1_saved','wyckoff_trial_saved')
        protected=('snapshots','reference_assets','settings')
        for table in reports+protected:
            db.execute(f'CREATE TABLE {table} (id INTEGER)')
            db.execute(f'INSERT INTO {table} VALUES (1)')
        db.commit()
        class Store:
            @contextmanager
            def connect(self):
                with db:
                    yield db
        with patch.object(research_server,'store',return_value=Store()):
            self.assertEqual(research_server.delete_saved_scans(),4)
            self.assertEqual(research_server.delete_saved_scans(),0)
        for table in reports:
            self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0],0)
        for table in protected:
            self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0],1)
