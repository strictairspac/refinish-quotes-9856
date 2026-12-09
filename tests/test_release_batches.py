from app.access import Actor
from app.domain.contracts import RECORDS
from app.errors import BusinessError, Conflict, Forbidden, Missing
from tests.support import CatalogCase, PUBLISHER


class ReleaseBatchTests(CatalogCase):
    """Readback of the net changes a single publication moved."""

    def setUp(self):
        super().setUp()
        self.keys = 0

    def publish(self, revision=1):
        self.keys += 1
        return self.edit("publish", {"expected_generation": self.catalog.status()["generation"],
                                     "revision": revision}, f"publish-{self.keys}")

    def ingest(self, events):
        self.keys += 1
        return self.edit("ingest", {"events": events}, f"ingest-{self.keys}")

    def batch(self, generation=None, after=0, ceiling=None, limit=25):
        return self.catalog.release_changes(PUBLISHER, generation, after, ceiling, limit)

    def test_seed_batch_counts_only_real_records(self):
        self.seed()
        page = self.batch()
        self.assertEqual(page["changed"], len(RECORDS))
        self.assertEqual([row["id"] for row in page["changes"]], sorted(row["id"] for row in RECORDS))
        self.assertEqual({row["kind"] for row in page["changes"]}, {"added"})
        self.assertEqual(page["generation"], self.catalog.status()["generation"])

    def test_replayed_record_does_not_add_a_change(self):
        self.seed()
        record = {"id": "replay-a", "sequence": 1, "record": {"id": "replay-a", "title": "同批补录"}}
        first = self.ingest([record])
        self.assertEqual(first["accepted"], ["replay-a"])
        released = self.publish()
        self.assertEqual(released["changed"], 1)
        replay = self.ingest([record])
        self.assertEqual(replay["duplicates"], ["replay-a"])
        again = self.publish()
        self.assertEqual(again["generation"], released["generation"])
        self.assertEqual(again["changed"], 1)

    def test_changing_away_and_back_counts_nothing(self):
        self.seed()
        original = {"id": "round-trip", "sequence": 1, "record": {"id": "round-trip", "title": "原样"}}
        self.ingest([original])
        self.publish()  # The record now belongs to the published baseline.
        changed = {"id": "round-trip", "sequence": 2, "record": {"id": "round-trip", "title": "改走"}}
        self.ingest([changed])
        back = {"id": "round-trip", "sequence": 3, "record": {"id": "round-trip", "title": "原样"}}
        self.ingest([back])
        released = self.publish()
        self.assertEqual(released["changed"], 0)
        self.assertEqual(self.batch()["changes"], [])

    def test_content_change_counts_exactly_one(self):
        self.seed()
        record = {"id": "edited", "sequence": 1, "record": {"id": "edited", "title": "初版"}}
        self.ingest([record])
        self.publish()
        revised = {"id": "edited", "sequence": 2, "record": {"id": "edited", "title": "改版"}}
        self.ingest([revised])
        second = self.publish()
        page = self.batch()
        self.assertEqual(second["changed"], 1)
        self.assertEqual([(row["id"], row["kind"]) for row in page["changes"]], [("edited", "updated")])

    def test_rollback_rebuilds_its_own_batch(self):
        self.seed()
        original = self.catalog.status()["generation"]
        record = {"id": "roll", "sequence": 1, "record": {"id": "roll", "title": "后加"}}
        self.ingest([record])
        added = self.publish()
        self.assertEqual(added["changed"], 1)
        rolled = self.edit("rollback", {"expected_generation": self.catalog.status()["generation"],
                                        "target_generation": original}, "roll-back")
        self.assertEqual(rolled["reason"], "rollback")
        page = self.batch()
        self.assertEqual(page["generation"], rolled["generation"])
        self.assertEqual(page["changed"], 1)
        self.assertEqual([(row["id"], row["kind"]) for row in page["changes"]], [("roll", "removed")])

    def test_late_record_lands_in_the_next_batch(self):
        self.seed()
        first = self.publish()
        self.assertEqual(self.batch()["changed"], len(RECORDS))
        late = {"id": "late", "sequence": 1, "record": {"id": "late", "title": "迟到"}}
        self.ingest([late])
        second = self.publish()
        self.assertGreater(second["generation"], first["generation"])
        page = self.batch()
        self.assertEqual(page["generation"], second["generation"])
        self.assertEqual([row["id"] for row in page["changes"]], ["late"])

    def test_pagination_stays_in_one_batch_across_a_publication(self):
        self.seed()
        for index in range(3):
            self.ingest([{"id": f"page-{index}", "sequence": 1,
                          "record": {"id": f"page-{index}", "title": f"第{index}件"}}])
        released = self.publish()
        self.assertEqual(released["changed"], 3)
        first = self.batch(limit=2)
        self.assertTrue(first["has_more"])
        self.ingest([{"id": "intruder", "sequence": 1,
                      "record": {"id": "intruder", "title": "并发发布"}}])
        newer = self.publish()
        self.assertGreater(newer["generation"], released["generation"])
        second = self.batch(after=first["after"], ceiling=first["ceiling"], limit=2)
        self.assertEqual(second["generation"], released["generation"])
        self.assertFalse(second["has_more"])
        self.assertEqual([row["id"] for row in first["changes"]] , ["page-0", "page-1"])
        self.assertEqual([row["id"] for row in second["changes"]], ["page-2"])
        self.assertEqual(self.batch()["generation"], newer["generation"])

    def test_bad_batch_cursors_and_viewer_access(self):
        self.seed()
        with self.assertRaises(Missing):
            self.batch(generation=99)
        page = self.batch()
        with self.assertRaises(Conflict):
            self.batch(after=page["ceiling"] + 1, ceiling=page["ceiling"])
        with self.assertRaises(BusinessError):
            self.batch(limit=101)
        with self.assertRaises(Forbidden):
            self.catalog.release_changes(Actor("reader", "viewer"))
