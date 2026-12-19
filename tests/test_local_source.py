import io
import os
import sys
import threading
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from elo import cli
from elo.client import SourceClient, SourceError
from elo.config import Config
from elo.simulator import SimulatedTransport
from elo.storage import Store
from elo.validation import ValidationError, validate_product

EAN = '0000000042001'
ENV = {'SYNC_API_KEY': 'x' * 40, 'ELO_DATABASE_URL': 'postgresql://elo@127.0.0.1/elo'}


class LocalSourceTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, ENV, clear=True))
        stack.enter_context(patch('socket.socket', side_effect=AssertionError('Tentativa de rede')))
        stack.enter_context(patch('socket.getaddrinfo', side_effect=AssertionError('Tentativa de DNS')))
        self.cfg = Config.from_env()
        self.clock = Mock(return_value=0)
        self.sleep = Mock()
        self.client = SourceClient(self.cfg, now=self.clock, sleep=self.sleep)

    def test_tokens_expiram_e_sao_renovados(self):
        transport = self.client.transport
        with self.assertRaises(HTTPError) as error:
            transport('session', 'POST', {}, {'credential': 'errada'})
        self.assertEqual(error.exception.code, 401)
        self.client.verify_shop()
        first = transport.ticket
        self.assertEqual(self.client.get_product(EAN)['preco'], '12.40')
        self.assertEqual(transport.ticket, first)
        for token, now in [('inventado', 0), (first, SimulatedTransport.TTL)]:
            self.clock.return_value = now
            with self.assertRaises(HTTPError) as error:
                transport('shops', 'GET', {'Authorization': 'Bearer ' + token}, None)
            self.assertEqual(error.exception.code, 401)
        self.assertEqual(self.client.get_product(EAN)['ean'], EAN)
        self.assertNotEqual(first, transport.ticket)
        transport.ticket = None  # Revogação anterior à expiração vista pelo cliente.
        self.assertEqual(self.client.get_product(EAN)['ean'], EAN)

    def test_loja_negada_em_ambas_operacoes(self):
        client = SourceClient(SimpleNamespace(shop_id=2))
        for operation in (client.verify_shop, lambda: client.get_product(EAN)):
            with self.assertRaises(SourceError) as error:
                operation()
            self.assertEqual(error.exception.status, 403)

    def test_erros_e_limite_de_tentativas(self):
        for suffix, status in [('099', 404), ('092', 409), ('094', 503)]:
            with self.assertRaises(SourceError) as error:
                self.client.get_product(EAN[:-3] + suffix)
            self.assertEqual(error.exception.status, status)
        self.assertEqual([c.args for c in self.sleep.call_args_list], [(1,), (2,)])
        self.sleep.reset_mock()
        self.client.get_product(EAN[:-3] + '093')
        self.assertEqual([c.args for c in self.sleep.call_args_list], [(1,), (2,)])
        invalid = EAN[:-3] + '091'
        with self.assertRaises(ValidationError):
            validate_product(self.client.get_product(invalid), 1, invalid)

    def run_cli(self, *args):
        import json
        with patch.object(sys, 'argv', ['elo', *args]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(), 0)
        return json.loads(output.getvalue())

    def test_diagnostico_sem_banco_e_fluxos_cli(self):
        self.assertEqual(self.run_cli('diagnosticar')['loja_autorizada'], 1)
        with patch('elo.cli.Store', autospec=True) as factory:
            store = factory.return_value
            store.publish.return_value = 1
            self.assertEqual(self.run_cli('consultar', EAN)['origem'], 'Simulada')
            self.assertEqual(self.run_cli('once')['consultados'], 3)
            self.assertEqual(len(store.publish.call_args.args[1]), 3)

    def test_agendamento_usa_catalogo_instalado(self):
        published = threading.Event()
        with patch.dict(os.environ, {'SYNC_ENABLE_SCHEDULED': 'true', 'SYNC_RUN_ON_START': 'true'}), \
                patch('elo.cli.Store', autospec=True) as factory, patch('elo.cli.create_server') as server:
            def publish(shop, products, started):
                self.assertEqual(len(products), 3)
                published.set()
                return 3
            factory.return_value.publish.side_effect = publish
            server.return_value.serve_forever.side_effect = lambda **kw: self.assertTrue(published.wait(2))
            with patch.object(sys, 'argv', ['elo', 'serve']):
                self.assertEqual(cli.main(), 0)

    def test_consulta_rest_e_cache_sem_socket(self):
        import json
        from elo.server import create_server
        from elo.storage import utc_now

        with patch('elo.server.Store', autospec=True) as factory, \
                patch('elo.server.ThreadingHTTPServer') as listener:
            create_server(self.cfg)
        handler = listener.call_args.args[1]
        store = factory.return_value

        def publish(shop, products, started, receipt):
            receipt['run_id'] = 1
            store.cache_candidate.return_value = {**products[0], 'last_checked_at': utc_now()}
            return 1

        store.publish.side_effect = publish

        def request(ean, key):
            connection = Mock()
            raw = (f'GET /consulta?ean={ean}&idade_maxima_segundos=60 HTTP/1.0\r\n'
                   f'Authorization: Bearer {key}\r\n\r\n')
            connection.makefile.return_value = io.BytesIO(raw.encode())
            handler(connection, ('127.0.0.1', 1), listener)
            wire = b''.join(call.args[0] for call in connection.sendall.call_args_list)
            head, body = wire.split(b'\r\n\r\n', 1)
            return int(head.split()[1]), json.loads(body)

        self.assertEqual(request(EAN, 'incorreta')[0], 401)
        status, result = request(EAN, self.cfg.api_key)
        self.assertEqual((status, result['origem'], result['produto']['preco']), (200, 'Simulada', '12.40'))
        status, cached = request(EAN, self.cfg.api_key)
        self.assertEqual((status, cached['origem'], cached['reutilizado']), (200, 'Elo', True))
        for suffix, status in [('091', 422), ('092', 409), ('099', 404)]:
            self.assertEqual(request(EAN[:-3] + suffix, self.cfg.api_key)[0], status)
        store.publish.assert_called_once()

    def test_401_repetido_termina(self):
        def denied(path, method, headers, payload):
            if path == 'session':
                return {'ticket': 'rejeitado', 'ttl': 1}
            raise HTTPError(path, 401, 'sem acesso', {}, None)
        transport = Mock(side_effect=denied)
        client = SourceClient(self.cfg, transport=transport)
        with self.assertRaises(SourceError) as error:
            client.get_product(EAN)
        self.assertEqual((error.exception.status, transport.call_count), (401, 4))


class SimulatedPostgresTests(unittest.TestCase):
    def test_lote_idempotente_e_consulta_no_mesmo_banco(self):
        from dataclasses import replace
        from _pg import isolated_database
        from elo.collector import collect_once
        from elo.query_service import consultar_ean

        database = isolated_database(self)
        with patch.dict(os.environ, ENV, clear=True):
            cfg = replace(Config.from_env(), database=database)
        store = Store(database)
        first = collect_once(cfg, store)
        self.assertEqual((first['status'], first['alteracoes']), ('OK', 3))
        self.assertEqual(collect_once(cfg, store)['alteracoes'], 0)
        result = consultar_ean(cfg, EAN, store)
        self.assertEqual((result['alterado'], result['origem']), (False, 'Simulada'))
