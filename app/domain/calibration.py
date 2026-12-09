from collections import Counter
from dataclasses import dataclass
import re
import unicodedata


IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}\Z')
CLOSED = {'accepted', 'declined'}


def integer(value, name, minimum=0, maximum=10_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{name} 必须是 {minimum} 至 {maximum} 之间的整数')
    return value


def identifier(value, name):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f'{name} 编号格式不合法')
    return value


def normalized_text(value):
    if not isinstance(value, str) or len(value) > 100:
        raise ValueError('工艺名称必须是最多 100 个字符的文本')
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


@dataclass(frozen=True)
class Estimate:
    material: str
    area: int
    day: int
    due: int
    budget: int
    text: str
    limit: int

    @classmethod
    def from_query(cls, query, policy):
        material = query.get('material')
        if material not in policy['materials']:
            raise ValueError('请选择一种登记的贴面或实木材质')
        day = integer(query.get('day'), '受理日')
        due = integer(query.get('due'), '交工日', day)
        return cls(material, integer(query.get('area'), '表面平方厘米', 100, 500_000),
                   day, due, integer(query.get('budget_cents'), '预算分', 1),
                   normalized_text(query.get('text', '')),
                   integer(query.get('limit', policy['max_results']), '候选条数', 1, policy['max_results']))


def area_band(area):
    return '小面' if area < 8000 else '标准面' if area < 20000 else '大面'


def offer_projection(offer, estimate):
    cents = offer['base_cents'] + (offer['meter_cents'] * estimate.area + 9999) // 10000
    day = estimate.day + offer['days']
    indexed = [offer['title'], *offer.get('tags', ())]
    if estimate.text and not any(estimate.text in normalized_text(term) for term in indexed):
        return None, '工艺词不匹配'
    if not offer['open']:
        return None, '工位暂停'
    if estimate.material not in offer['materials']:
        return None, '材质不匹配'
    if offer['capacity'] < estimate.area:
        return None, '超出接件面积'
    if day > estimate.due:
        return None, '超过交工日'
    if cents > estimate.budget:
        return None, '超出预算'
    return (cents, day), None


def comparable(quote, offer, estimate, policy):
    if (quote['offer'] != offer['id'] or quote['offer_revision'] != offer['revision'] or
            quote['material'] != estimate.material or area_band(quote['area']) != area_band(estimate.area)):
        return None
    if not estimate.day - policy['window_days'] <= quote['opened'] <= estimate.day:
        return None
    if quote['state'] in CLOSED and quote['closed'] <= estimate.day:
        return quote['state']
    if quote['expires'] < estimate.day:
        return 'censored'
    return 'pending'


def evidence_for(offer, estimate, quotes, policy):
    reasons = Counter()
    for quote in quotes:
        result = comparable(quote, offer, estimate, policy)
        if result:
            reasons[result] += 1
    accepted = policy['prior_accept'] + reasons['accepted']
    observed = accepted + policy['prior_reject'] + reasons['declined']
    return {'accepted': reasons['accepted'], 'declined': reasons['declined'],
            'awaiting_reply': reasons['pending'], 'expired_without_reply': reasons['censored'],
            'acceptance_bps': (accepted * 10000 + observed // 2) // observed}


def validate_policy(policy):
    if not isinstance(policy.get('materials'), list) or not policy['materials']:
        raise ValueError('报价配置需要已登记的材质')
    integer(policy.get('window_days'), '样本回望天数', 1, 365)
    integer(policy.get('quote_age'), '报价保留天数', 1, 30)
    integer(policy.get('prior_accept'), '接受先验', 1, 100)
    integer(policy.get('prior_reject'), '拒绝先验', 1, 100)
    integer(policy.get('max_results'), '候选上限', 1, 30)
