"""Contrato HTTP: falhas injetadas e paginacao com PostgreSQL isolado."""
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg
from elo.client import SourceError
from elo.server import create_server
from elo.storage import Store
from _pg import isolated_database

KEY = 'k' * 48
EAN = '0000000000101'


class HTTPMixin:
    def start_server(self, database, consult):
        cfg = SimpleNamespace(database=database, shop_id=71,
                              api_key=KEY, listen_host='127.0.0.1', listen_port=0)
        self.server = create_server(cfg, consult_fn=consult)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'

    def get(self, path, key=KEY):
        headers = {} if key is None else {'Authorization': 'Bearer ' + key}
        req = Request(self.base + path, headers=headers)
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(response.headers.get_content_type(), 'application/json')
            self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
            return response.code, json.load(response)

    def assert_error(self, path, http, code, origem=None, key=KEY, message=None):
        status, body = self.get(path, key)
        self.assertEqual(status, http)
        self.assertEqual(set(body), {'status', 'codigo', 'mensagem', 'erro', 'status_origem'})
        self.assertEqual(body['status'], 'ERRO')
        self.assertEqual(body['codigo'], code)
        self.assertEqual(body['status_origem'], origem)
        self.assertEqual(body['mensagem'], body['erro'])
        self.assertTrue(body['mensagem'])
        if message is not None:
            self.assertEqual(body['erro'], message)


class TestAPIContractErrors(HTTPMixin, unittest.TestCase):
    def setUp(self):
        self.store = Mock(spec=Store)
        self.consult = Mock(return_value={'status': 'OK'})
        with patch('elo.server.Store', return_value=self.store):
            self.start_server('mock', self.consult)

    def test_todas_rotas_protegidas(self):
        for path in ['/consulta?ean='+EAN, '/status', '/produtos', '/historico']:
            for key in [None, '', 'incorreta', 'inválida']:
                with self.subTest(path=path, key=key):
                    self.assert_error(path, 401, 'NAO_AUTORIZADO', key=key, message='nao autorizado')
        self.consult.assert_not_called()
        self.assertEqual(self.store.mock_calls, [])
        self.assertEqual(self.get('/health', None), (200, {'servico': 'elo', 'status': 'running'}))

    def test_ean_ausente_vazio_duplicado(self):
        for suffix in ['', '?ean=', '?ean='+EAN+'&ean=', '?ean='+EAN+'&ean='+EAN]:
            with self.subTest(suffix=suffix):
                self.assert_error('/consulta'+suffix, 422, 'EAN_OBRIGATORIO')
        self.consult.assert_not_called()

    def test_ean_invalido(self):
        for ean in ['abc', '123456789012345', '%20', '123%00']:
            with self.subTest(ean=ean):
                self.assert_error('/consulta?ean='+ean, 422, 'DADOS_INVALIDOS')
        self.consult.assert_not_called()

    def test_limites_invalidos_em_ambas_rotas(self):
        for route in ['/produtos', '/historico']:
            for value in ['', '0', '501', '-1', 'abc', '1.2', '1_0', '1&limite=2']:
                with self.subTest(route=route, value=value):
                    self.assert_error(route+'?limite='+value, 422, 'PARAMETROS_INVALIDOS')
        self.assertEqual(self.store.mock_calls, [])

    def test_cursores_invalidos(self):
        for value in ['', '-1', 'abc', '9223372036854775808', '0&cursor=1']:
            with self.subTest(value=value):
                self.assert_error('/historico?cursor='+value, 422, 'PARAMETROS_INVALIDOS')
        for value in ['abc', '123456789012345', '%00', '1&apos_ean=2']:
            with self.subTest(value=value):
                self.assert_error('/produtos?apos_ean='+value, 422, 'PARAMETROS_INVALIDOS')
        self.assertEqual(self.store.mock_calls, [])

    def test_parametros_validos_e_limites(self):
        self.store.current_products.return_value = {'produtos': []}
        self.store.changes.return_value = {'alteracoes': []}
        self.assertEqual(self.get('/produtos')[0], 200)
        self.store.current_products.assert_called_with(71, '', 100)
        self.assertEqual(self.get('/produtos?limite=500&apos_ean=0001')[0], 200)
        self.store.current_products.assert_called_with(71, '0001', 500)
        self.assertEqual(self.get('/historico?cursor=9223372036854775807&limite=1')[0], 200)
        self.store.changes.assert_called_with(71, 2**63-1, 1)

    def test_erro_origem_preserva_status(self):
        for original, expected, code in [(404, 404, 'ORIGEM_NAO_ENCONTRADO'),
                (409, 409, 'CONDICAO_COMERCIAL_AMBIGUA'), (429, 503, 'ORIGEM_INDISPONIVEL'),
                (503, 503, 'ORIGEM_INDISPONIVEL'), (403, 502, 'FALHA_ORIGEM'),
                (500, 502, 'FALHA_ORIGEM'), (None, 502, 'FALHA_ORIGEM')]:
            with self.subTest(original=original):
                self.consult.side_effect = SourceError(original, 'Falha simulada')
                self.assert_error('/consulta?ean='+EAN, expected, code, origem=original)

    def test_banco_indisponivel_e_recuperacao(self):
        for path, method in [('/status', self.store.status), ('/produtos', self.store.current_products),
                             ('/historico', self.store.changes), ('/consulta?ean='+EAN, self.consult)]:
            with self.subTest(path=path):
                method.side_effect = psycopg.OperationalError('detalhe privado de teste')
                self.assert_error(path, 503, 'BANCO_INDISPONIVEL', message='Banco de dados temporariamente indisponivel')
                method.side_effect = None
                method.return_value = {'status': 'OK'}
                self.assertEqual(self.get(path)[0], 200)
        self.assertEqual(self.get('/health', None)[0], 200)

    def test_falha_persistencia_sem_vazar_detalhe(self):
        self.store.status.side_effect = psycopg.Error('detalhe privado de teste')
        self.assert_error('/status', 500, 'FALHA_PERSISTENCIA', message='Falha local de persistencia')
        self.consult.side_effect = OSError('detalhe privado de teste')
        self.assert_error('/consulta?ean='+EAN, 500, 'FALHA_PERSISTENCIA', message='Falha local de persistencia')

    def test_rota_inexistente(self):
        self.assert_error('/inexistente', 404, 'ROTA_NAO_ENCONTRADA')
        self.assert_error('/inexistente', 401, 'NAO_AUTORIZADO', key=None)


class TestAPIContractPostgres(HTTPMixin, unittest.TestCase):
    def setUp(self):
        db = isolated_database(self)
        self.store = Store(db)
        self.start_server(db, Mock(return_value={'status': 'OK'}))

    def seed(self):
        for ean in ['0002', '0001']:
            self.store.publish(71, [{'ean': ean, 'loja': 71, 'preco': '1.00'}], '2032-11-30T00:00:00+00:00')
        self.store.publish(5, [{'ean': '0003', 'loja': 5, 'preco': '2.00'}], '2032-11-30T00:00:00+00:00')

    def test_paginacao_produtos_e_pagina_final(self):
        self.seed()
        _, first = self.get('/produtos?limite=1')
        self.assertEqual(first['produtos'][0]['ean'], '0001')
        self.assertTrue(first['tem_mais'])
        _, second = self.get('/produtos?limite=1&apos_ean='+first['proximo_ean'])
        self.assertEqual(second['produtos'][0]['ean'], '0002')
        self.assertFalse(second['tem_mais'])
        _, end = self.get('/produtos?limite=1&apos_ean='+second['proximo_ean'])
        self.assertEqual(end['produtos'], [])
        self.assertEqual(end['proximo_ean'], second['proximo_ean'])
        self.assertFalse(end['tem_mais'])

    def test_paginacao_historico_e_cursor_final(self):
        self.seed()
        _, first = self.get('/historico?limite=1')
        self.assertTrue(first['tem_mais'])
        self.assertEqual(first['alteracoes'][0]['dados']['ean'], '0002')
        _, second = self.get('/historico?limite=1&cursor='+str(first['proximo_cursor']))
        self.assertEqual(second['alteracoes'][0]['dados']['ean'], '0001')
        self.assertFalse(second['tem_mais'])
        self.assertEqual(second['proximo_cursor'], second['ultima_versao'])
        _, end = self.get('/historico?cursor='+str(second['proximo_cursor']))
        self.assertEqual(end['alteracoes'], [])
        self.assertEqual(end['proximo_cursor'], second['proximo_cursor'])
        self.assertFalse(end['tem_mais'])

    def test_status_e_listas_vazias(self):
        _, status = self.get('/status')
        self.assertEqual(status['ultima_versao'], 0)
        self.assertEqual(status['produtos_monitorados'], 0)
        self.assertIsNone(status['ultima_execucao'])
        self.assertIsNone(status['ultima_coleta_bem_sucedida'])
        _, products = self.get('/produtos')
        self.assertEqual(products['produtos'], [])
        self.assertEqual(products['proximo_ean'], '')
        self.assertFalse(products['tem_mais'])
        _, history = self.get('/historico?cursor=99')
        self.assertEqual(history['alteracoes'], [])
        self.assertEqual(history['proximo_cursor'], 99)
        self.assertFalse(history['tem_mais'])
