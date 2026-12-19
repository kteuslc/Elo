"""Cache opt-in; origem simulada, persistencia real em testes isolados."""
import threading
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psycopg
from elo.client import SourceError
from elo.server import create_server
from elo.storage import Store
from test_api_contract import HTTPMixin, KEY, EAN
from test_on_demand import product, FakeSource
from _pg import isolated_database

INSTANT = '2032-12-01T18:00:00+00:00'
PATH = '/consulta?ean=' + EAN
OPT = PATH + '&idade_maxima_segundos=15'


def normal():
    return dict(product(), promocao=None, pack_virtual=None)


class CacheMixin(HTTPMixin):
    def start_cache(self, store, db='mock', scheduled=False):
        self.store = store
        self.source = FakeSource()
        self.source.result = normal()
        self.clock = Mock(wraps=datetime)
        self.clock.now.return_value = datetime.fromisoformat(INSTANT)
        self.timer = Mock(return_value=100.0)
        for target, value in [('elo.server.datetime', self.clock),
                              ('elo.server.monotonic', self.timer),
                              ('elo.storage.utc_now', Mock(return_value=INSTANT)),
                              ('elo.query_service.utc_now', Mock(return_value=INSTANT)),
                              ('elo.server.SourceClient', Mock(return_value=self.source)),
                              ('elo.server.Store', Mock(return_value=store))]:
            p = patch(target, value)
            p.start()
            self.addCleanup(p.stop)
        cfg = SimpleNamespace(database=db, shop_id=71, api_key=KEY,
                              listen_host='127.0.0.1', listen_port=0, schedule_enabled=scheduled)
        self.server = create_server(cfg)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'

    def assert_source(self, path=PATH):
        status, body = self.get(path)
        self.assertEqual(status, 200)
        self.assertEqual(body['origem'], 'Simulada')
        self.assertNotIn('reutilizado', body)
        return body

    def assert_hit(self):
        status, body = self.get(OPT)
        self.assertEqual(status, 200)
        self.assertEqual(body['origem'], 'Elo')
        self.assertIs(body['reutilizado'], True)
        self.assertIs(body['alterado'], False)
        self.assertEqual(body['consultado_em'], INSTANT)
        self.assertEqual(body['produto'], dict(normal(), pack_vigencia=None))


class TestControlledCache(CacheMixin, unittest.TestCase):
    def setUp(self):
        store = Mock(spec=Store)
        def publish(loja, products, started, *, receipt):
            receipt['run_id'] = 7
            return 1
        store.publish.side_effect = publish
        store.cache_candidate.return_value = dict(normal(), last_checked_at=INSTANT)
        self.start_cache(store)

    def test_padrao_sempre_origem(self):
        self.assert_source()
        self.assert_source()
        self.assertEqual(self.store.publish.call_count, 2)
        self.store.cache_candidate.assert_not_called()

    def test_hit_explicito_sem_publicacao_ou_consulta(self):
        self.assert_source()
        self.assert_hit()
        self.assert_hit()
        self.store.publish.assert_called_once()
        self.assertEqual(len(self.source.calls), 2)
        self.store.cache_candidate.assert_called_with(71, EAN, 7)

    def test_falha_invalida_sem_fallback(self):
        self.assert_source()
        self.source.result = SourceError(409, 'ambigua')
        self.assert_error(PATH, 409, 'CONDICAO_COMERCIAL_AMBIGUA', origem=409)
        self.assert_error(OPT, 409, 'CONDICAO_COMERCIAL_AMBIGUA', origem=409)
        self.store.cache_candidate.assert_not_called()

    def test_limite_e_reinicio_da_janela(self):
        self.assert_source()
        self.timer.return_value = 114.0
        self.assert_hit()
        self.timer.return_value = 115.0
        self.assert_source(OPT)
        self.assertEqual(self.store.publish.call_count, 2)

    def test_execucao_posterior_ou_condicao_comercial(self):
        self.assert_source()
        self.store.cache_candidate.return_value = None
        self.assert_source(OPT)
        self.store.cache_candidate.return_value = dict(product(), last_checked_at=INSTANT)
        self.assert_source(OPT)
        self.assertEqual(self.store.publish.call_count, 3)

    def test_banco_indisponivel_invalida_recibo(self):
        self.assert_source()
        self.store.cache_candidate.side_effect = psycopg.OperationalError('simulado')
        self.assert_error(OPT, 503, 'BANCO_INDISPONIVEL')
        self.store.cache_candidate.side_effect = None
        self.assert_source(OPT)
        self.assertEqual(self.store.cache_candidate.call_count, 1)

    def test_outro_ean_invalida_recibo(self):
        self.assert_source()
        other = '0000000000103'
        self.source.result = dict(normal(), ean=other)
        self.assert_source('/consulta?ean='+other)
        self.source.result = normal()
        self.assert_source(OPT)
        self.store.cache_candidate.assert_not_called()

    def test_parametros_e_autorizacao(self):
        for value in ['', '-1', '61', 'x', '1.2', '1&idade_maxima_segundos=2']:
            self.assert_error(PATH+'&idade_maxima_segundos='+value, 422, 'PARAMETROS_INVALIDOS')
        self.assert_error(OPT, 401, 'NAO_AUTORIZADO', key=None)
        self.assertEqual(self.source.calls, [])
        self.store.publish.assert_not_called()
        self.store.cache_candidate.assert_not_called()


class TestControlledCacheScheduled(CacheMixin, unittest.TestCase):
    def test_cache_desabilitado_com_agendamento(self):
        store = Mock(spec=Store)
        def publish(loja, products, started, *, receipt):
            receipt['run_id'] = 7
            return 1
        store.publish.side_effect = publish
        self.start_cache(store, scheduled=True)
        self.assert_source()
        self.assert_source(OPT)
        store.cache_candidate.assert_not_called()
        self.assertEqual(store.publish.call_count, 2)


class TestControlledCachePostgres(CacheMixin, unittest.TestCase):
    def test_hit_sem_escrita_e_invalidacao_por_lote(self):
        db = isolated_database(self)
        store = Store(db)
        self.start_cache(store, db)
        self.assert_source()
        before = store.status(71)
        with store.connect() as con:
            runs = con.execute('SELECT COUNT(*) AS n FROM runs').fetchone()['n']
        self.assert_hit()
        self.assertEqual(store.status(71), before)
        with store.connect() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) AS n FROM runs').fetchone()['n'], runs)
        store.fail(71, INSTANT, 0, 'falha de lote simulada')
        self.source.result = SourceError(503, 'indisponivel')
        self.assert_error(OPT, 503, 'ORIGEM_INDISPONIVEL', origem=503)
        self.assertEqual(store.status(71)['ultima_versao'], before['ultima_versao'])
        self.source.result = normal()
        self.assert_source(OPT)
        self.assert_hit()
        store.publish(71, [dict(normal(), preco='3.19')], INSTANT)
        self.source.result = dict(normal(), preco='3.19')
        self.assertEqual(self.assert_source(OPT)['produto']['preco'], '3.19')
