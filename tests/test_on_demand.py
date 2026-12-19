"""Testes da consulta sob demanda, com origem simulada e sem rede privada."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from elo.client import SourceClient, SourceError
from elo.query_service import consultar_ean
from elo.server import create_server
from elo.storage import Store
from elo.validation import ValidationError
from _pg import isolated_database

EAN = '0000000000101'


def product(preco='9.35', ean=EAN):
    return {
        'ean': ean, 'descricao': 'Modulo de ensaio azul', 'loja': 71,
        'ativo': True, 'preco': preco,
        'promocao': {'ativa': True, 'preco_de': '11.75', 'preco_por': preco,
                     'inicio': '2032-11-06', 'fim': '2032-11-22'},
        'pack_virtual': {
            'ativo': True, 'inicio': '2032-11-06', 'fim': '2032-11-22',
            'faixas': [{'quantidade_minima': 4, 'quantidade_maxima': 999999,
                       'preco_unitario': '7.25', 'preco_total_minimo': '29.00'}]
        }
    }


class FakeSource:
    def __init__(self):
        self.result = product()
        self.calls = []

    def verify_shop(self):
        self.calls.append('GET /lojas')

    def get_product(self, ean):
        self.calls.append('GET /produtos/' + ean)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class TestOnDemand(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = SimpleNamespace(database=isolated_database(self), shop_id=71)
        self.store = Store(self.cfg.database)
        self.api = FakeSource()

    def test_primeira_consulta_grava_preco_promocao_e_pack(self):
        result = consultar_ean(self.cfg, EAN, self.store, self.api)
        self.assertEqual(result['status'], 'OK')
        self.assertTrue(result['alterado'])
        self.assertEqual(result['produto']['preco'], '9.35')
        self.assertEqual(result['produto']['pack_virtual']['faixas'][0]['preco_unitario'], '7.25')
        self.assertEqual(self.store.status(71)['produtos_monitorados'], 1)
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)

    def test_repeticao_nao_gera_versao(self):
        consultar_ean(self.cfg, EAN, self.store, self.api)
        result = consultar_ean(self.cfg, EAN, self.store, self.api)
        self.assertFalse(result['alterado'])
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)

    def test_mudanca_gera_historico(self):
        consultar_ean(self.cfg, EAN, self.store, self.api)
        self.api.result = product('8.85')
        result = consultar_ean(self.cfg, EAN, self.store, self.api)
        self.assertTrue(result['alterado'])
        self.assertEqual(self.store.status(71)['ultima_versao'], 2)
        self.assertEqual(self.store.changes(71, 0, 10)['alteracoes'][1]['dados']['preco'], '8.85')

    def test_origem_indisponivel_nao_devolve_preco_antigo(self):
        consultar_ean(self.cfg, EAN, self.store, self.api)
        self.api.result = SourceError(503, 'Origem simulada respondeu HTTP 503')
        with self.assertRaises(SourceError):
            consultar_ean(self.cfg, EAN, self.store, self.api)
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)
        self.assertEqual(self.store.status(71)['ultima_execucao']['status'], 'ERRO')

    def test_ean_invalido_nao_consulta(self):
        with self.assertRaises(ValidationError):
            consultar_ean(self.cfg, '123ABC', self.store, self.api)
        self.assertEqual(self.api.calls, [])

    def test_loja_errada_nao_publica(self):
        self.api.result = dict(product(), loja=2)
        with self.assertRaises(ValidationError):
            consultar_ean(self.cfg, EAN, self.store, self.api)
        self.assertEqual(self.store.status(71)['ultima_versao'], 0)


class TestAuthFlow(unittest.TestCase):
    def test_autentica_antes_de_consultar_e_reutiliza_token(self):
        calls = []

        def transport(path, method, headers, payload):
            calls.append((path, method, dict(headers)))
            if path == 'session':
                self.assertEqual(method, 'POST')
                self.assertEqual(set(payload), {'credential'})
                self.assertTrue(payload['credential'])
                return {'ticket': 'fake-token', 'ttl': 3600}
            self.assertEqual(headers.get('Authorization'), 'Bearer fake-token')
            if path == 'shops':
                return [71]
            if path.startswith('item/71/'):
                return product()
            self.fail('Rota nao esperada: ' + path)

        cfg = SimpleNamespace(shop_id=71)
        client = SourceClient(cfg, transport=transport)
        client.verify_shop()
        self.assertEqual(client.get_product(EAN)['ean'], EAN)
        self.assertEqual(client.get_product(EAN)['ean'], EAN)
        self.assertEqual([x[0] for x in calls], [
            'session', 'shops',
            'item/71/' + EAN,
            'item/71/' + EAN,
        ])


class TestAPIHTTP(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = SimpleNamespace(database=isolated_database(self),
                                   shop_id=71, api_key='s' * 48,
                                   listen_host='127.0.0.1', listen_port=0)
        self.calls = []
        self.source_error = None

        def fake_consult(ean):
            self.calls.append(ean)
            if self.source_error is not None:
                raise self.source_error
            return {'status': 'OK', 'produto': product(ean=ean)}

        self.server = create_server(self.cfg, consult_fn=fake_consult)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'

    def request(self, path, authorized=True):
        headers = {'Authorization': 'Bearer ' + 's'*48} if authorized else {}
        return Request(self.base + path, headers=headers)

    def test_health_e_consulta_autenticada(self):
        self.assertEqual(json.load(urlopen(self.request('/health', False)))['status'], 'running')
        data = json.load(urlopen(self.request('/consulta?ean=' + EAN)))
        self.assertEqual(data['produto']['ean'], EAN)
        self.assertEqual(self.calls, [EAN])

    def test_produtos_expoe_horarios_sem_alterar_historico(self):
        store = Store(self.cfg.database)
        store.publish(71, [product()], '2032-11-30T18:00:00+00:00')
        row = json.load(urlopen(self.request('/produtos?limite=1')))['produtos'][0]
        self.assertEqual(row['ean'], EAN)
        self.assertEqual(row['last_checked_at'], row['last_change_at'])
        self.assertIsNotNone(row['last_checked_at'])
        data = json.load(urlopen(self.request('/historico?cursor=0&limite=1')))
        self.assertNotIn('last_checked_at', data['alteracoes'][0]['dados'])
        self.assertEqual(data['ultima_versao'], 1)

    def test_consulta_nega_sem_chave(self):
        with self.assertRaises(HTTPError) as err:
            urlopen(self.request('/consulta?ean=' + EAN, False))
        self.addCleanup(err.exception.close)
        self.assertEqual(err.exception.code, 401)
        self.assertEqual(self.calls, [])

    def test_consulta_rejeita_ean_invalido(self):
        with self.assertRaises(HTTPError) as err:
            urlopen(self.request('/consulta?ean=invalid'))
        self.addCleanup(err.exception.close)
        self.assertEqual(err.exception.code, 422)
        self.assertEqual(self.calls, [])

    def test_consulta_rejeita_ean_ausente(self):
        with self.assertRaises(HTTPError) as err:
            urlopen(self.request('/consulta'))
        self.addCleanup(err.exception.close)
        self.assertEqual(err.exception.code, 422)

    def test_409_preserva_status_origem_e_mensagem_comercial(self):
        self.source_error = SourceError(409, 'Origem simulada respondeu HTTP 409')
        with self.assertRaises(HTTPError) as err:
            urlopen(self.request('/consulta?ean=' + EAN))
        self.addCleanup(err.exception.close)
        self.assertEqual(err.exception.code, 409)
        body = json.load(err.exception)
        self.assertEqual(body['status'], 'ERRO')
        self.assertEqual(body['codigo'], 'CONDICAO_COMERCIAL_AMBIGUA')
        self.assertEqual(body['mensagem'], 'Condição comercial não homologada ou ambígua')
        self.assertEqual(body['erro'], body['mensagem'])
        self.assertEqual(body['status_origem'], 409)
        self.assertEqual(self.calls, [EAN])
        self.assertEqual(Store(self.cfg.database).status(71)['ultima_versao'], 0)

    def test_404_continua_404(self):
        self.source_error = SourceError(404, 'Origem simulada respondeu HTTP 404')
        with self.assertRaises(HTTPError) as err:
            urlopen(self.request('/consulta?ean=' + EAN))
        self.addCleanup(err.exception.close)
        self.assertEqual(err.exception.code, 404)
        body = json.load(err.exception)
        self.assertEqual(body['status_origem'], 404)
        self.assertEqual(body['codigo'], 'ORIGEM_NAO_ENCONTRADO')
        self.assertEqual(body['erro'], 'Origem simulada respondeu HTTP 404')
        self.assertEqual(body['mensagem'], body['erro'])
        self.assertEqual(body['status'], 'ERRO')

    def test_503_continua_503(self):
        self.source_error = SourceError(503, 'Origem simulada respondeu HTTP 503')
        with self.assertRaises(HTTPError) as err:
            urlopen(self.request('/consulta?ean=' + EAN))
        self.addCleanup(err.exception.close)
        self.assertEqual(err.exception.code, 503)
        self.assertEqual(json.load(err.exception)['status_origem'], 503)


if __name__ == '__main__':
    unittest.main()
