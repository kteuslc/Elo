from datetime import datetime, timezone
from .pack_validity import commercial_date

MAX_AGE_SECONDS = 60


def can_reuse(product, *, now, invalidated, max_age_seconds=0):
    if type(max_age_seconds) is not int or not 0 <= max_age_seconds <= MAX_AGE_SECONDS:
        raise ValueError('max_age_seconds fora da faixa 0..60')
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('now deve incluir fuso horario')
    if max_age_seconds == 0 or invalidated is not False or product is None:
        return False
    if product.get('ativo') is not True or product.get('preco') is None:
        return False
    if ('promocao' not in product or product['promocao'] is not None or
            'pack_virtual' not in product or product['pack_virtual'] is not None):
        return False
    try:
        checked = datetime.fromisoformat(product.get('last_checked_at'))
        if checked.tzinfo is None or checked.utcoffset() is None:
            return False
        age = (now.astimezone(timezone.utc) - checked.astimezone(timezone.utc)).total_seconds()
        return 0 <= age < max_age_seconds and commercial_date(now) == commercial_date(checked)
    except (TypeError, ValueError, OverflowError):
        return False
