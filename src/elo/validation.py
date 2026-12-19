"""Validacao do produto recebido da origem.
Valores monetarios serializados como strings para evitar arredondamento binario.
"""
from decimal import Decimal, InvalidOperation
from datetime import date
import re
import json

EAN_RE = re.compile(r'^[0-9]{1,14}$')

class ValidationError(ValueError):
    pass


def validate_ean(value):
    if not isinstance(value, str) or not EAN_RE.fullmatch(value):
        raise ValidationError('EAN deve conter de 1 a 14 digitos, em string')
    return value


def money(value, *, allow_none=False, allow_zero=True):
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float, str)):
        raise ValidationError('Valor monetario invalido')
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValidationError('Valor monetario invalido') from exc
    if not amount.is_finite() or amount < 0 or amount > Decimal('999999999.99'):
        raise ValidationError('Valor monetario fora de faixa')
    if amount.as_tuple().exponent < -2 and amount != amount.quantize(Decimal('0.01')):
        raise ValidationError('Valor monetario com mais de duas casas')
    if amount == 0 and not allow_zero:
        raise ValidationError('Preco ativo deve ser maior que zero')
    return f'{amount:.2f}'


def valid_date(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError('Data invalida')
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError('Data invalida') from exc
    if parsed.isoformat() != value:
        raise ValidationError('Data deve ser AAAA-MM-DD')
    return value


def interval(data):
    start, end = valid_date(data.get('inicio')), valid_date(data.get('fim'))
    if start and end and start > end:
        raise ValidationError('Intervalo de datas invertido')
    return start, end


def validate_product(raw: dict, expected_loja: int, expected_ean: str):
    if not isinstance(raw, dict):
        raise ValidationError('Produto deve ser objeto JSON')
    ean = validate_ean(raw.get('ean'))
    if ean != expected_ean:
        raise ValidationError('EAN retornado diverge da consulta')
    if isinstance(raw.get('loja'), bool) or not isinstance(raw.get('loja'), int) or raw.get('loja') != expected_loja:
        raise ValidationError('Loja retornada nao autorizada')
    if type(raw.get('ativo')) is not bool:
        raise ValidationError('Campo ativo deve ser booleano')
    active = raw['ativo']
    description = raw.get('descricao')
    if not isinstance(description, str) or not description.strip() or len(description) > 500:
        raise ValidationError('Descricao vazia ou invalida')
    price = money(raw.get('preco'), allow_none=not active, allow_zero=not active)
    if active and price is None:
        raise ValidationError('Produto ativo sem preco')
    if not active and price is not None:
        # Preservar o preco recebido para produtos inativos, inclusive quando nulo.
        pass

    promo = raw.get('promocao')
    if promo is not None:
        if not isinstance(promo, dict) or type(promo.get('ativa')) is not bool:
            raise ValidationError('Promocao invalida')
        start, end = interval(promo)
        promo = {
            'ativa': promo['ativa'],
            'preco_de': money(promo.get('preco_de'), allow_none=True),
            'preco_por': money(promo.get('preco_por'), allow_none=True),
            'inicio': start, 'fim': end
        }
        if promo['ativa'] and active and (promo['preco_de'] is None or promo['preco_por'] is None):
            raise ValidationError('Promocao ativa sem DE/POR')

    pack = raw.get('pack_virtual')
    if pack is not None:
        if not isinstance(pack, dict) or type(pack.get('ativo')) is not bool:
            raise ValidationError('Pack virtual invalido')
        start, end = interval(pack)
        tiers = pack.get('faixas', [])
        if not isinstance(tiers, list) or len(tiers) > 100:
            raise ValidationError('Faixas de pack invalidas')
        normalized = []
        for tier in tiers:
            if not isinstance(tier, dict):
                raise ValidationError('Faixa deve ser objeto')
            lo, hi = tier.get('quantidade_minima'), tier.get('quantidade_maxima')
            if type(lo) is not int or type(hi) is not int or lo < 1 or hi < lo:
                raise ValidationError('Quantidade de pack invalida')
            unit = money(tier.get('preco_unitario'), allow_zero=False)
            total = money(tier.get('preco_total_minimo'), allow_zero=False)
            # Contrato conservador para faixas com preco unitario fixo: o total
            # da quantidade minima deve coincidir exatamente (centavos inteiros).
            # Nao recalcular nem substituir valores comerciais da origem.
            if lo * int(Decimal(unit) * 100) != int(Decimal(total) * 100):
                raise ValidationError('Total minimo do pack diverge do preco unitario e quantidade minima')
            normalized.append({
                'quantidade_minima': lo, 'quantidade_maxima': hi,
                'preco_unitario': unit, 'preco_total_minimo': total
            })
        # Se houver sobreposicao, os descontos podem ser ambiguos; segurar a carga.
        ordered = sorted(normalized, key=lambda x: (x['quantidade_minima'], x['quantidade_maxima']))
        if any(b['quantidade_minima'] <= a['quantidade_maxima'] for a,b in zip(ordered, ordered[1:])):
            raise ValidationError('Faixas de pack sobrepostas')
        if pack['ativo'] and active and not normalized:
            raise ValidationError('Pack ativo sem faixas')
        pack = {'ativo':pack['ativo'],'inicio':start,'fim':end,'faixas':ordered}
    return {
        'ean':ean,'descricao':description.strip(),'loja':expected_loja,
        'ativo':active,'preco':price,'promocao':promo,'pack_virtual':pack
    }


def canonical_json(product):
    return json.dumps(product, sort_keys=True, ensure_ascii=False, separators=(',',':'))
