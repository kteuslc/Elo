"""Diagnostico HTTP sem dados privados; verificacao real de leitura no banco isolado."""
import json
import re
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import psycopg
from elo import __version__
from elo.storage import Store
from test_api_contract import HTTPMixin, KEY, EAN
from _pg import isolated_database


class TestDiagnostics(HTTPMixin, unittest.TestCase):
    def setUp(self):
        self.store = Mock(spec=Store)
        self.consult = Mock(return_value={'status': 'OK'})
        with patch('elo.server.Store', return_value=self.store):
            self.start_server('mock', self.consult)

    def request(self, path, key=KEY, extra=None):
        headers = {} if key is None else {'Authorization': 'Bearer ' + key}
        headers.update(extra or {})
        try:
            response = urlopen(Request(self.base+path, headers=headers), timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            return response.code, json.load(response), response.headers

    def assert_headers(self, headers):
        self.assertRegex(headers['X-Request-ID'], r'^[0-9a-f]{32}$')
        self.assertEqual(headers['X-Elo-Version'], __version__)
        self.assertGreaterEqual(float(headers['X-Response-Time-Ms']), 0)

    def test_health_preservado_sem_acessar_banco(self):
        status, body, headers = self.request('/health', None)
        self.assertEqual((status, body), (200, {'servico': 'elo', 'status': 'running'}))
        self.assert_headers(headers)
        self.assertEqual(self.store.mock_calls, [])
        self.consult.assert_not_called()

    def test_ready_sem_origem_ou_autenticacao(self):
        status, body, headers = self.request('/ready', None)
        self.assertEqual(status, 200)
        self.assertEqual(body, {'servico': 'elo', 'status': 'ready', 'versao': __version__, 'postgresql': 'OK'})
        self.assert_headers(headers)
        self.store.check_ready.assert_called_once_with()
        self.consult.assert_not_called()

    def test_ready_indisponivel_e_recuperacao(self):
        for exc in (psycopg.OperationalError('segredo-dsn'), psycopg.Error('segredo-sql'), OSError('segredo-local')):
            self.store.check_ready.side_effect = exc
            status, body, headers = self.request('/ready', None)
            self.assertEqual(status, 503)
            self.assertEqual(body['codigo'], 'BANCO_INDISPONIVEL')
            self.assertNotIn('segredo', json.dumps(body))
            self.assert_headers(headers)
            self.assertEqual(self.request('/health', None)[0], 200)
        self.store.check_ready.side_effect = None
        self.assertEqual(self.request('/ready', None)[0], 200)
        self.consult.assert_not_called()

    def test_identificadores_distintos_e_nao_controlados_pelo_cliente(self):
        _, _, first = self.request('/consulta?ean='+EAN, extra={'X-Request-ID': 'forjado'})
        _, _, second = self.request('/consulta?ean='+EAN)
        self.assert_headers(first)
        self.assert_headers(second)
        self.assertNotEqual(first['X-Request-ID'], second['X-Request-ID'])
        self.assertNotEqual(first['X-Request-ID'], 'forjado')

    def test_headers_em_erros_sem_mudar_corpo(self):
        status, body, headers = self.request('/produtos?limite=0')
        self.assertEqual(status, 422)
        self.assertEqual(set(body), {'status', 'codigo', 'mensagem', 'erro', 'status_origem'})
        self.assert_headers(headers)
        status, body, headers = self.request('/status', None)
        self.assertEqual(status, 401)
        self.assertEqual(body['codigo'], 'NAO_AUTORIZADO')
        self.assert_headers(headers)

    def test_logs_correlacionados_sem_dados_privados(self):
        from elo.client import SourceError
        self.consult.side_effect = SourceError(404, 'mensagem-privada-de-teste')
        with self.assertLogs('elo', level='INFO') as captured:
            _, _, headers = self.request('/consulta?ean='+EAN+'&secret=valor-secreto')
            _, _, unknown = self.request('/rota-privada?secret=valor-secreto')
            # Aguarda finalizacao dos handlers antes de analisar o logger.
            self.server.shutdown()
            self.server.server_close()
        events = [json.loads(record.getMessage()) for record in captured.records]
        by_id = {e['request_id']: e for e in events}
        event = by_id[headers['X-Request-ID']]
        self.assertEqual(event['rota'], '/consulta')
        self.assertEqual(event['http_status'], 404)
        self.assertEqual(event['codigo'], 'ORIGEM_NAO_ENCONTRADO')
        self.assertEqual(event['status_origem'], 404)
        self.assertEqual(event['duracao_ms'], float(headers['X-Response-Time-Ms']))
        self.assertEqual(by_id[unknown['X-Request-ID']]['rota'], 'desconhecida')
        for private in [KEY, EAN, 'valor-secreto', 'rota-privada', 'mensagem-privada-de-teste']:
            self.assertNotIn(private, '\n'.join(captured.output))


class TestDiagnosticsPostgres(HTTPMixin, unittest.TestCase):
    def test_ready_real_nao_modifica_estado(self):
        db = isolated_database(self)
        store = Store(db)
        store.publish(71, [{'ean': '0001', 'loja': 71, 'preco': '1.00'}], '2032-11-30T00:00:00+00:00')
        before = (store.status(71), store.current_products(71, '', 10), store.changes(71, 0, 10))
        consult = Mock()
        self.start_server(db, consult)
        self.assertEqual(self.get('/ready', None)[0], 200)
        self.assertEqual((store.status(71), store.current_products(71, '', 10), store.changes(71, 0, 10)), before)
        consult.assert_not_called()
