"""Projecao de vigencia temporal, sem modificar o dado comercial persistido."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

COMMERCIAL_TZ = ZoneInfo('America/Sao_Paulo')


def commercial_date(now=None):
    now = datetime.now(timezone.utc) if now is None else now
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Instante deve incluir fuso horario')
    return now.astimezone(COMMERCIAL_TZ).date()


def pack_validity(product, reference: date):
    pack = product.get('pack_virtual')
    if pack is None:
        return None
    start = date.fromisoformat(pack['inicio']) if pack.get('inicio') else None
    end = date.fromisoformat(pack['fim']) if pack.get('fim') else None
    if product.get('ativo') is not True or pack.get('ativo') is not True:
        status = 'INATIVO'
    elif start and reference < start:
        status = 'FUTURO'
    elif end and reference > end:
        status = 'EXPIRADO'
    elif start is None or end is None:
        # Sem homologacao de limites abertos, nao declarar vigencia positiva.
        status = 'INDETERMINADO'
    else:
        status = 'VIGENTE'
    return {'situacao': status, 'data_referencia': reference.isoformat(),
            'fuso_horario': COMMERCIAL_TZ.key}


def with_pack_validity(product, reference):
    return {**product, 'pack_vigencia': pack_validity(product, reference)}


def consultation_view(response, reference):
    if 'produto' not in response:
        return response
    return {**response, 'produto': with_pack_validity(response['produto'], reference)}


def products_view(response, reference):
    if 'produtos' not in response:
        return response
    return {**response, 'produtos': [with_pack_validity(p, reference) for p in response['produtos']]}
