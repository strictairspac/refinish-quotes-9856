from .calibration import CLOSED, Estimate, identifier, integer, offer_projection, validate_policy


def find(records, key, kind):
    record = next((row for row in records if row['id'] == key and row.get('kind') == kind), None)
    if record is None:
        raise ValueError(f'未登记的 {kind}：{key}')
    return record


def open_quote(payload, records, policy, context):
    key = identifier(payload.get('quote_id'), '报价')
    if any(row['id'] == key for row in records):
        raise ValueError('报价编号已用')
    query = payload.get('estimate')
    if not isinstance(query, dict):
        raise ValueError('请提交报价的面积与交工预算')
    estimate = Estimate.from_query(query, policy)
    offer = find(records, identifier(payload.get('offer'), '工艺'), 'offer')
    revision = integer(payload.get('offer_revision'), '工艺版本', 1)
    if revision != offer['revision']:
        raise ValueError('工位报价已改版，须重新查询')
    projected, reason = offer_projection(offer, estimate)
    if projected is None:
        raise ValueError(f'无法出单：{reason}')
    cents, day = projected
    quote = {'id': key, 'kind': 'quote', 'offer': offer['id'], 'offer_revision': revision,
             'actor': context['actor'], 'material': estimate.material, 'area': estimate.area,
             'cents': cents, 'opened': estimate.day, 'expires': estimate.day + policy['quote_age'],
             'state': 'pending', 'history': []}
    return {'changes': [quote], 'response': {'quote': key, 'quoted_cents': cents,
                                             'collection_day': day, 'valid_through': quote['expires']}}


def record_outcome(payload, records, context, correction):
    key = identifier(payload.get('quote_id'), '报价')
    quote = find(records, key, 'quote')
    if quote['actor'] != context['actor'] and context['role'] not in {'editor', 'publisher'}:
        raise ValueError('只能回录自己的报价')
    verdict = payload.get('state')
    if not isinstance(verdict, str) or verdict not in CLOSED:
        raise ValueError('请登记确认接受或拒绝的回执')
    receipt = identifier(payload.get('receipt'), '回执')
    if any(trail.get('receipt') == receipt for row in records if row.get('kind') == 'quote'
           for trail in row['history']):
        raise ValueError('回执编号已登记')
    day = integer(payload.get('day'), '答复日', quote['opened'], quote['expires'])
    if correction:
        if context['role'] != 'publisher' or quote['state'] not in CLOSED:
            raise ValueError('更正需要已结报价及复核权限')
        if payload.get('previous_receipt') != quote['history'][-1]['receipt']:
            raise ValueError('更正依据过期，请重读报价')
    elif quote['state'] != 'pending':
        raise ValueError('报价已经结清，请使用更正流程')
    revised = dict(quote, state=verdict, closed=day,
                   history=[*quote['history'], {'receipt': receipt, 'day': day, 'state': verdict}])
    return {'changes': [revised], 'response': {'quote': key, 'receipt': receipt, 'state': verdict,
                                               'replaced': quote['state'] if correction else None}}


def apply(command, payload, records, policy, context):
    validate_policy(policy)
    if command == 'open_quote':
        return open_quote(payload, records, policy, context)
    if command in {'resolve_quote', 'correct_quote'}:
        return record_outcome(payload, records, context, command == 'correct_quote')
    if command != 'pause_offer':
        raise ValueError('未知翻新报价操作')
    if context['role'] != 'publisher':
        raise ValueError('暂停工位需要复核权限')
    offer = find(records, identifier(payload.get('offer'), '工艺'), 'offer')
    revision = integer(payload.get('offer_revision'), '工艺版本', 1)
    if revision != offer['revision'] or not offer['open']:
        raise ValueError('当前工位版本不可暂停')
    return {'changes': [dict(offer, open=False)],
            'response': {'offer': offer['id'], 'accepts_orders': False, 'offer_revision': revision}}
