from collections import Counter

from .calibration import Estimate, area_band, evidence_for, offer_projection, validate_policy


def offers_and_quotes(records):
    offers, quotes = [], []
    for record in records:
        kind = record.get('kind')
        if kind == 'offer':
            offers.append(record)
        elif kind == 'quote':
            quotes.append(record)
    return offers, quotes


def present(offer, projected, evidence):
    cents, day = projected
    return {
        'id': offer['id'], 'title': offer['title'], 'bench': offer['site'],
        'offer_revision': offer['revision'], 'estimated_cents': cents,
        'collection_day': day, 'evidence': evidence,
    }


def evaluate(query, records, policy, context):
    validate_policy(policy)
    estimate = Estimate.from_query(query, policy)
    offers, quotes = offers_and_quotes(records)
    excluded = Counter()
    items = []
    for offer in offers:
        projected, reason = offer_projection(offer, estimate)
        if projected is None:
            excluded[reason] += 1
            continue
        evidence = evidence_for(offer, estimate, quotes, policy)
        items.append(present(offer, projected, evidence))
    items.sort(key=lambda item: (-item['evidence']['acceptance_bps'], item['estimated_cents'],
                                 item['collection_day'], item['id']))
    return {
        'items': items[:estimate.limit], 'matching_offers': len(items),
        'excluded': dict(excluded), 'cohort': {'material': estimate.material, 'surface_band': area_band(estimate.area),
                                             'first_day': max(0, estimate.day - policy['window_days']),
                                             'last_day': estimate.day},
    }
