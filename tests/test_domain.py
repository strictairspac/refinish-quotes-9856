from unittest import TestCase

from app.domain.calibration import Estimate, evidence_for
from app.domain.contracts import BASE_QUERY, POLICY, RECORDS
from app.domain.engine import evaluate, offers_and_quotes
from app.domain.workflow import apply


PUBLISHER = {'actor': 'demo-publisher', 'role': 'publisher', 'generation': 1, 'revision': 1}
VIEWER = dict(PUBLISHER, actor='demo-viewer', role='viewer')
NOTICE = {'quote_id': 'Q-129', 'state': 'declined', 'receipt': 'R-129', 'day': 122}


def replacing(records, changes):
    by_id = {row['id']: row for row in records}
    by_id.update((row['id'], row) for row in changes)
    return list(by_id.values())


class RefinishingTests(TestCase):
    def test_pending_quote_does_not_count_as_a_rejection(self):
        result = evaluate(BASE_QUERY, RECORDS, POLICY, VIEWER)
        first, second = result['items']
        self.assertEqual((first['id'], first['evidence']['awaiting_reply']), ('OIL-A', 1))
        self.assertEqual(first['evidence']['acceptance_bps'], second['evidence']['acceptance_bps'])

    def test_declined_quote_changes_next_intake(self):
        receipt = apply('resolve_quote', NOTICE, RECORDS, POLICY, PUBLISHER)
        rows = replacing(RECORDS, receipt['changes'])
        result = evaluate(BASE_QUERY, rows, POLICY, VIEWER)
        self.assertEqual([row['id'] for row in result['items']], ['VARNISH-B', 'OIL-A'])
        self.assertEqual(result['items'][1]['evidence']['acceptance_bps'], 4000)

    def test_censoring_separates_unanswered_quote_from_decline(self):
        result = evaluate(dict(BASE_QUERY, day=124, due=128), RECORDS, POLICY, VIEWER)
        evidence = result['items'][0]['evidence']
        self.assertEqual((evidence['expired_without_reply'], evidence['declined']), (1, 0))

    def test_future_outcome_remains_pending_in_history(self):
        receipt = apply('resolve_quote', NOTICE, RECORDS, POLICY, PUBLISHER)
        rows = replacing(RECORDS, receipt['changes'])
        result = evaluate(dict(BASE_QUERY, day=121), rows, POLICY, VIEWER)
        self.assertEqual(result['items'][0]['evidence']['awaiting_reply'], 1)

    def test_price_rounds_fractional_cent_upward(self):
        result = evaluate(dict(BASE_QUERY, area=10001), RECORDS, POLICY, VIEWER)
        self.assertEqual(result['items'][0]['estimated_cents'], 40004)

    def test_older_offer_version_cannot_populate_new_price_cohort(self):
        offers, quotes = offers_and_quotes(RECORDS)
        estimate = Estimate.from_query(BASE_QUERY, POLICY)
        evidence = evidence_for(dict(offers[1], revision=2), estimate, quotes, POLICY)
        self.assertEqual((evidence['accepted'], evidence['declined']), (0, 0))

    def test_opening_quote_persists_selected_amount_and_owner(self):
        new = apply('open_quote', {'quote_id': 'Q-999', 'offer': 'OIL-A', 'offer_revision': 1,
                                  'estimate': BASE_QUERY}, RECORDS, POLICY, VIEWER)
        self.assertEqual(new['changes'][0]['actor'], VIEWER['actor'])
        self.assertEqual(new['response']['quoted_cents'], 40000)
        self.assertEqual(new['response']['valid_through'], 125)

    def test_correcting_receipt_preserves_trail_and_checks_previous_receipt(self):
        update = apply('resolve_quote', NOTICE, RECORDS, POLICY, PUBLISHER)
        rows = replacing(RECORDS, update['changes'])
        corrected = dict(NOTICE, state='accepted', receipt='R-130', previous_receipt='R-129')
        result = apply('correct_quote', corrected, rows, POLICY, PUBLISHER)
        self.assertEqual([item['receipt'] for item in result['changes'][0]['history']], ['R-129', 'R-130'])
        with self.assertRaisesRegex(ValueError, '依据过期'):
            apply('correct_quote', dict(corrected, previous_receipt='R-128'), rows, POLICY, PUBLISHER)

    def test_boolean_area_and_expired_reply_are_rejected(self):
        with self.assertRaisesRegex(ValueError, '表面平方厘米'):
            evaluate(dict(BASE_QUERY, area=True), RECORDS, POLICY, VIEWER)
        with self.assertRaisesRegex(ValueError, '答复日'):
            apply('resolve_quote', dict(NOTICE, day=124), RECORDS, POLICY, PUBLISHER)

    def test_paused_offer_cannot_be_quoted(self):
        update = apply('pause_offer', {'offer': 'OIL-A', 'offer_revision': 1}, RECORDS, POLICY, PUBLISHER)
        rows = replacing(RECORDS, update['changes'])
        result = evaluate(BASE_QUERY, rows, POLICY, VIEWER)
        self.assertEqual(result['excluded']['工位暂停'], 1)
        self.assertEqual(result['items'][0]['id'], 'VARNISH-B')
