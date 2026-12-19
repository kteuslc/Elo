"""Configuracao exclusivamente por variaveis de ambiente."""
from dataclasses import dataclass
from pathlib import Path
import os
from urllib.parse import urlsplit


def _number(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f'{name} deve ser inteiro') from exc
    if not minimum <= value <= maximum:
        raise ValueError(f'{name} fora da faixa permitida')
    return value


@dataclass(frozen=True)
class Config:
    shop_id: int
    eans_file: Path
    database: str
    api_key: str
    sync_interval: int
    max_eans: int
    listen_host: str
    listen_port: int
    run_on_start: bool
    schedule_enabled: bool

    @classmethod
    def from_env(cls):
        api_key = os.environ.get('SYNC_API_KEY', '')
        if len(api_key) < 32 or api_key.upper().startswith(('CONFIGURAR', 'ALTERAR', 'SUBSTITUIR', 'CHANGE_ME')):
            raise ValueError('SYNC_API_KEY deve ter ao menos 32 caracteres aleatorios')
        db_url = os.environ.get('ELO_DATABASE_URL', '').strip()
        if not db_url.startswith(('postgresql://', 'postgres://')):
            raise ValueError('ELO_DATABASE_URL deve conter uma URL PostgreSQL valida')
        db_parts = urlsplit(db_url)
        if not db_parts.hostname or not db_parts.path.strip('/'):
            raise ValueError('ELO_DATABASE_URL deve definir host e banco')
        if db_parts.hostname not in ('127.0.0.1', 'localhost', '::1', 'postgres') or db_parts.query or db_parts.fragment:
            raise ValueError('ELO_DATABASE_URL deve usar banco local ou servico postgres do Compose, sem parametros')
        return cls(
            shop_id=_number('ELO_LOJA',1,1,1000000),
            eans_file=Path(os.environ.get('SYNC_EANS_FILE',Path(__file__).with_name('data') / 'eans.txt')),
            database=db_url,
            api_key=api_key,
            sync_interval=_number('SYNC_INTERVAL_SECONDS',300,60,86400),
            max_eans=_number('SYNC_MAX_EANS',10000,1,1000000),
            listen_host=os.environ.get('SYNC_HOST','127.0.0.1'),
            listen_port=_number('SYNC_PORT',9071,1,65535),
            run_on_start=os.environ.get('SYNC_RUN_ON_START','false').lower() == 'true',
            schedule_enabled=os.environ.get('SYNC_ENABLE_SCHEDULED','false').lower() == 'true'
        )
