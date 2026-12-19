"""Consulta sob demanda à origem simulada e armazenamento de alteracoes.

Componente independente do Elo; nao exige lista predefinida de EANs.
"""
from .client import SourceClient, SourceError
from .storage import Store, utc_now
from .validation import ValidationError, validate_ean, validate_product


def consultar_ean(cfg, ean: str, store: Store | None = None,
                  client: SourceClient | None = None, *, receipt=None) -> dict:
    """Consulta sempre a origem. Nunca retorna preco antigo como vigente.

    A publicacao so acontece apos autenticar, conferir loja e validar o
    objeto inteiro. Falhas sao registradas, sem alterar um produto anterior.
    """
    ean = validate_ean(ean)
    store = store or Store(cfg.database)
    client = client or SourceClient(cfg)
    started = utc_now()
    consulted = 0
    try:
        client.verify_shop()
        raw = client.get_product(ean)
        consulted = 1
        product = validate_product(raw, cfg.shop_id, ean)
        if receipt is None:
            changed = store.publish(cfg.shop_id, [product], started)
        else:
            changed = store.publish(cfg.shop_id, [product], started, receipt=receipt)
        return {
            'status': 'OK',
            'loja': cfg.shop_id,
            'consultado_em': utc_now(),
            'alterado': bool(changed),
            'produto': product,
            'origem': 'Simulada',
        }
    except (SourceError, ValidationError, ValueError) as exc:
        # Sem retornar payload bruto, senha ou token ao chamador.
        store.fail(cfg.shop_id, started, consulted, str(exc))
        raise
    except OSError:
        store.fail(cfg.shop_id, started, consulted, 'Falha local na persistencia')
        raise
