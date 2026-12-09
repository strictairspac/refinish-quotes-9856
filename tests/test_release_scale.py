"""Scale guard for the release change readback.

Builds a 200 000-document released catalog with a draft of 50 000 real changes, then
publishes it and checks the 95th-percentile latency of a single readback page and the
peak memory the process used.
"""

import os
import sqlite3
import tempfile
import time
import unittest
from resource import getrusage, RUSAGE_SELF

from app.access import Actor
from app.domain.contracts import POLICY
from app.inventory import snapshot_digest_stream
from app.jsoncodec import dump
from app.schema import SCHEMA
from app.service import CatalogService

RECORDS = 200_000
CHANGES = 50_000
PAGE_LIMIT = 25
LATENCY_BUDGET = 0.3
MEMORY_BUDGET_MB = 512
TRIALS = 100


class ReadbackScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(prefix="catalog-scale-")
        cls.database = os.path.join(cls.folder.name, "catalog.sqlite3")
        cls._seed_release()
        cls.service = CatalogService(cls.database)
        cls.publisher = Actor("scale-publisher", "publisher")

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    @classmethod
    def _seed_release(cls):
        """Create a released baseline directly, then stage changed bodies as a draft."""
        db = sqlite3.connect(cls.database, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("PRAGMA user_version=2")
            original = dump({"id": "d000000", "title": "原漆", "tags": ["oak"]})
            changed = dump({"id": "d000000", "title": "新漆", "tags": ["oak"]})
            db.execute("BEGIN")
            db.execute("INSERT INTO policies(body,author) VALUES (?, 'seed')", (dump(POLICY),))
            db.executemany("INSERT INTO documents VALUES (?,?,?,?)",
                           ((f"d{index:06d}", 1, original, 0) for index in range(RECORDS)))
            signature = snapshot_digest_stream(
                ((f"d{index:06d}", 1, original) for index in range(RECORDS)))
            # Seed published snapshot: the stored bodies already carry canonical JSON.
            db.executemany("INSERT INTO release_documents VALUES (1,?,?,?)",
                           ((f"d{index:06d}", 1, original) for index in range(RECORDS)))
            db.execute("INSERT INTO releases(revision,parent,high_water,checksum,reason,actor) "
                       "VALUES (1,NULL,?,?,'seed','seed')", (RECORDS, signature))
            db.execute("INSERT INTO live VALUES (1,1)")
            db.commit()
            # Stage 50 000 genuine content changes; the rest replay unchanged.
            db.execute("BEGIN")
            db.executemany("UPDATE documents SET sequence=2, body=? WHERE id=?",
                           ((changed, f"d{index:06d}") for index in range(CHANGES)))
            db.executemany("INSERT INTO changes(document_id,sequence,body,withdrawn) VALUES (?,?,?,?)",
                           ((f"d{index:06d}", 2, changed, 0) for index in range(CHANGES)))
            db.commit()
        finally:
            db.close()

    def test_single_page_p95_and_peak_memory(self):
        started = time.perf_counter()
        published = self.service.edit(self.publisher, "publish",
                                      {"expected_generation": 1, "revision": 1}, "scale-publish")
        publish_seconds = time.perf_counter() - started
        self.assertEqual(published["changed"], CHANGES)
        self.assertLessEqual(publish_seconds, 30, f"publish took {publish_seconds:.1f}s")
        batch = self.service.release_changes(self.publisher)
        self.assertEqual(batch["changed"], CHANGES)

        samples = []
        first, last = batch["ceiling"] - batch["changed"], batch["ceiling"]
        for trial in range(TRIALS):
            after = first if trial % 4 == 0 else last - (trial % (CHANGES - 1))
            started = time.perf_counter()
            page = self.service.release_changes(self.publisher, None, after, None, PAGE_LIMIT)
            samples.append(time.perf_counter() - started)
            self.assertLessEqual(len(page["changes"]), PAGE_LIMIT)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95) - 1]
        self.assertLessEqual(p95, LATENCY_BUDGET, f"p95 readback {p95:.4f}s")

        peak_mb = getrusage(RUSAGE_SELF).ru_maxrss / 1024
        self.assertLessEqual(peak_mb, MEMORY_BUDGET_MB, f"peak RSS {peak_mb:.1f}MB")


if __name__ == "__main__":
    unittest.main()
