"""Projecao de idade da ultima conferencia; nao certifica preco vigente."""
from datetime import datetime, timezone
from .pack_validity import commercial_date

MAX_REPORT_AGE_SECONDS = 86400


def data_age(product, *, now, limit):
    if type(limit) is not int or not 1 <= limit <= MAX_REPORT_AGE_SECONDS:
        raise ValueError('limite de atualidade invalido')
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('instante sem fuso horario')
    now = now.astimezone(timezone.utc)
    result = {'situacao': 'INDETERMINADO', 'motivo': 'HORARIO_AUSENTE_OU_INVALIDO',
              'idade_segundos': None, 'limite_segundos': limit,
              'referencia_em': now.isoformat()}
    try:
        checked = datetime.fromisoformat(product.get('last_checked_at'))
        if checked.tzinfo is None or checked.utcoffset() is None:
            return result
        age = (now - checked.astimezone(timezone.utc)).total_seconds()
        if age < 0:
            result['motivo'] = 'HORARIO_FUTURO'
            return result
        result['idade_segundos'] = int(age)
        if commercial_date(now) != commercial_date(checked):
            result.update(situacao='DESATUALIZADO', motivo='DIA_COMERCIAL_DIFERENTE')
        elif age >= limit:
            result.update(situacao='DESATUALIZADO', motivo='LIMITE_ATINGIDO')
        else:
            result.update(situacao='RECENTE', motivo='DENTRO_DO_LIMITE')
    except (TypeError, ValueError, OverflowError):
        return result
    return result


def products_age_view(response, *, now, limit):
    if 'produtos' not in response:
        return response
    return {**response, 'produtos': [
        {**p, 'atualidade': data_age(p, now=now, limit=limit)}
        for p in response['produtos']
    ]}
