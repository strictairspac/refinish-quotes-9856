PROFILE = {
    'title': '回漆工房·旧家具翻新报价联选',
    'summary': '回漆的 9 人接单组为二手木家具安排翻新。店员在收件窗口核对旧漆类型、修补面积和交工日，工头按真实的同类报价接受记录调整接单顺序。',
    'direction': '线上报价接受率与未结样本管理',
    'object': '二手木家具表面翻新结算前报价单',
    'outcome': '含工艺、费用、交工时间、有效成交样本与回执凭证的可接件候选',
    'workflow': [
        '09:00 核对工位恢复接单状态及最大表面面积。',
        '09:15 为一平方米的橡木台面查询两条可及时交工的报价。',
        '09:20 记录客户选看的报价，锁定报价金额与核算依据。',
        '11:00 回录顾客对已开报价的拒绝反馈，尚无答复的样本保持未结。',
        '11:05 重查同类橡木单，核对候选排序已经随有效回执变化。',
        '16:30 用更正票号复核已结报价，再核对新查询中的样本与报价金额。',
    ],
}

POLICY = {
    'window_days': 30, 'quote_age': 3, 'prior_accept': 2, 'prior_reject': 2,
    'materials': ['oak', 'pine', 'veneer'], 'max_results': 6,
}
OTHER_POLICY = {**POLICY, 'window_days': 14, 'max_results': 4}

RECORDS = [
    {'id': 'OIL-A', 'kind': 'offer', 'title': '橡木罩油', 'tags': ['oak', 'oil'], 'site': '北台',
     'materials': ['oak', 'pine'], 'capacity': 50000, 'base_cents': 8000, 'meter_cents': 32000,
     'days': 3, 'open': True, 'revision': 1},
    {'id': 'VARNISH-B', 'kind': 'offer', 'title': '橡木透明罩漆', 'tags': ['oak', 'varnish'], 'site': '南台',
     'materials': ['oak'], 'capacity': 30000, 'base_cents': 8000, 'meter_cents': 32000,
     'days': 3, 'open': True, 'revision': 1},
    {'id': 'VENEER-C', 'kind': 'offer', 'title': '木皮贴补', 'tags': ['veneer'], 'site': '南台',
     'materials': ['veneer'], 'capacity': 18000, 'base_cents': 12000, 'meter_cents': 48000,
     'days': 5, 'open': True, 'revision': 1},
    {'id': 'Q-129', 'kind': 'quote', 'offer': 'OIL-A', 'offer_revision': 1,
     'actor': 'demo-viewer', 'material': 'oak', 'area': 10000, 'cents': 40000,
     'opened': 120, 'expires': 123, 'state': 'pending', 'history': []},
    {'id': 'Q-122', 'kind': 'quote', 'offer': 'VARNISH-B', 'offer_revision': 1,
     'actor': 'customer-22', 'material': 'oak', 'area': 10000, 'cents': 40000,
     'opened': 111, 'expires': 114, 'state': 'accepted', 'closed': 112,
     'history': [{'receipt': 'R-122', 'day': 112, 'state': 'accepted'}]},
    {'id': 'Q-124', 'kind': 'quote', 'offer': 'VARNISH-B', 'offer_revision': 1,
     'actor': 'customer-24', 'material': 'oak', 'area': 12500, 'cents': 48000,
     'opened': 117, 'expires': 120, 'state': 'declined', 'closed': 119,
     'history': [{'receipt': 'R-124', 'day': 119, 'state': 'declined'}]},
]

BASE_QUERY = {'text': 'oak', 'material': 'oak', 'area': 10000, 'day': 122, 'due': 127, 'budget_cents': 60000}
DEMOS = [
    (BASE_QUERY, 'OIL-A'),
    ({**BASE_QUERY, 'text': '透明罩漆'}, 'VARNISH-B'),
    ({**BASE_QUERY, 'material': 'veneer', 'due': 129, 'text': '', 'budget_cents': 80000}, 'VENEER-C'),
    ({**BASE_QUERY, 'budget_cents': 30000}, None),
]

COMMANDS = {
    'open_quote': '对当前可承接的工艺出具快照报价，记录客户与拟定费用。',
    'resolve_quote': '用顾客回执结清报价，下一次同类咨询就能观察到校准变化。',
    'correct_quote': '以新的回执替换错误结论，保留原记录。',
    'pause_offer': '暂停有材料短缺的工位报价。',
}
VIEWER_COMMANDS = {'open_quote'}
PUBLISHER_COMMANDS = {'correct_quote', 'pause_offer'}
