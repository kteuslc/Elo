"""CLI da rotina Elo: consulta individual e modo legado de lote."""
import argparse
import json
import logging
import threading
import time
import psycopg
from .config import Config
from .collector import collect_once
from .client import SourceClient, SourceError
from .query_service import consultar_ean
from .storage import Store
from .validation import ValidationError
from .server import create_server

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('elo')


def main():
    parser = argparse.ArgumentParser(description='Consulta independente de precos na origem simulada')
    parser.add_argument('comando', choices=['consultar', 'diagnosticar', 'once', 'serve', 'status'],
                        help='Consultar EAN, diagnosticar autenticacao, coletar lote, servir API ou status')
    parser.add_argument('ean', nargs='?', help='EAN para o comando consultar')
    args = parser.parse_args()
    if args.comando == 'consultar' and not args.ean:
        parser.error('Informe o EAN para consultar')
    if args.comando != 'consultar' and args.ean:
        parser.error('Somente o comando consultar recebe EAN')
    cfg = Config.from_env()
    if args.comando == 'diagnosticar':
        try:
            client = SourceClient(cfg)
            client.verify_shop()
            print(json.dumps({'status': 'OK', 'autenticacao': 'OK',
                              'loja_autorizada': cfg.shop_id}, ensure_ascii=False, indent=2))
            return 0
        except SourceError as exc:
            print(json.dumps({'status': 'ERRO', 'etapa': 'autenticacao_ou_loja',
                              'motivo': str(exc), 'status_origem': exc.status},
                             ensure_ascii=False, indent=2))
            return 1
    store = Store(cfg.database)

    if args.comando == 'status':
        print(json.dumps(store.status(cfg.shop_id), ensure_ascii=False, indent=2))
        return 0
    if args.comando == 'consultar':
        try:
            result = consultar_ean(cfg, args.ean, store=store)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        except (SourceError, ValidationError, ValueError, OSError, psycopg.Error) as exc:
            reason = str(exc) if isinstance(exc, (SourceError, ValidationError, ValueError)) else 'Falha local de persistencia'
            print(json.dumps({'status': 'ERRO', 'motivo': reason}, ensure_ascii=False, indent=2))
            return 1
    if args.comando == 'once':
        res = collect_once(cfg, store)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res['status'] == 'OK' else 1

    stopper = threading.Event()

    def poll():
        if not cfg.schedule_enabled:
            return
        if not cfg.run_on_start:
            stopper.wait(cfg.sync_interval)
        while not stopper.is_set():
            res = collect_once(cfg, store)
            if res['status'] == 'OK':
                log.info('Coleta agendada: %d EAN(s), %d alteracoes', res['consultados'], res['alteracoes'])
            else:
                log.error('Coleta agendada falhou: %s', res['motivo'])
            stopper.wait(cfg.sync_interval)

    if cfg.schedule_enabled:
        worker = threading.Thread(target=poll, name='coleta-elo', daemon=True)
        worker.start()
        log.info('Agendamento de EANs habilitado (intervalo %ss)', cfg.sync_interval)
    else:
        log.info('Modo sob demanda: agendamento de EANs desativado')
    server = create_server(cfg)
    log.info('API local da rotina ouvindo em %s:%s', cfg.listen_host, cfg.listen_port)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        log.info('Encerrando')
    finally:
        stopper.set()
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
