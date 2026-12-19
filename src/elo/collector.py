"""Coleta integral dos EANs monitorados, com publicacao atomica por ciclo."""
from pathlib import Path
import psycopg
from .client import SourceClient, SourceError
from .validation import validate_ean, validate_product, ValidationError
from .storage import Store, utc_now


def load_eans(path: Path, max_eans: int) -> list[str]:
    if not path.is_file():
        raise ValueError(f'Arquivo de EANs ausente: {path}')
    eans = []
    seen = set()
    for row, raw in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        value = raw.strip()
        if not value or value.startswith('#'):
            continue
        try:
            validate_ean(value)
        except ValidationError as exc:
            raise ValueError(f'EAN invalido na linha {row}: {exc}') from None
        if value in seen:
            raise ValueError(f'EAN duplicado na linha {row}')
        seen.add(value)
        eans.append(value)
        if len(eans) > max_eans:
            raise ValueError(f'Lista de EANs excedeu limite de {max_eans}')
    if not eans:
        raise ValueError('Nenhum EAN configurado: inclua codigos em SYNC_EANS_FILE')
    return eans


def collect_once(cfg, store=None, client=None):
    store = store or Store(cfg.database)
    started = utc_now()
    consulted = 0
    try:
        eans = load_eans(cfg.eans_file, cfg.max_eans)
        client = client or SourceClient(cfg)
        client.verify_shop()
        products = []
        for ean in eans:
            data = client.get_product(ean)
            consulted += 1
            products.append(validate_product(data, cfg.shop_id, ean))
        changed = store.publish(cfg.shop_id, products, started)
        return {'status':'OK', 'loja':cfg.shop_id,
                'consultados':consulted, 'alteracoes':changed}
    except (SourceError, ValidationError, ValueError, OSError, psycopg.Error) as exc:
        # Nao registrar excecoes HTTP cruas, URLs com credenciais ou payloads sensiveis.
        reason = (str(exc) if isinstance(exc, (SourceError,ValidationError,ValueError))
                  else 'Falha local de leitura ou gravacao')
        try:
            store.fail(cfg.shop_id, started, consulted, reason)
        except (psycopg.Error, OSError):
            # Falha de banco nao deve mascarar o motivo original da coleta.
            pass
        return {'status':'ERRO','loja':cfg.shop_id,'consultados':consulted,
                'alteracoes':0, 'motivo':reason}
