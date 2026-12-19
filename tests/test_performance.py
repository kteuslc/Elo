"""Carga controlada em loopback; nunca acessa uma origem externa."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import json
import math
from statistics import median
from threading import Barrier, Lock, Thread
from time import perf_counter, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from elo.server import create_server
from elo.storage import Store
from test_controlled_cache import normal, INSTANT
from test_api_contract import EAN, KEY
from _pg import isolated_database

WORKERS = 5
WAVES = 4
DELAY_SECONDS = 0.1


class SimulatedSource:
    def __init__(self):
        self.lock = Lock()
        self.calls = 0
        self.active = 0
        self.peak = 0

    def verify_shop(self):
        pass

    def get_product(self, ean):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            sleep(DELAY_SECONDS)
            return dict(normal(), ean=ean)
        finally:
            with self.lock:
                self.active -= 1


class PerformanceMixin:
    def workload(self, *, db, store, simulated_store, cache):
        source = SimulatedSource()
        cfg = SimpleNamespace(database=db, shop_id=71, api_key=KEY,
                              listen_host='127.0.0.1', listen_port=0,
                              schedule_enabled=False)
        clock = Mock(wraps=datetime)
        clock.now.return_value = datetime.fromisoformat(INSTANT)
        # Fixa apenas o calendario de negocio, nao os relogios de latencia/TTL.
        with ExitStack() as stack:
            stack.enter_context(patch('elo.server.SourceClient', return_value=source))
            stack.enter_context(patch('elo.server.Store', return_value=store))
            stack.enter_context(patch('elo.server.datetime', clock))
            stack.enter_context(patch('elo.storage.utc_now', return_value=INSTANT))
            stack.enter_context(patch('elo.query_service.utc_now', return_value=INSTANT))
            server = create_server(cfg)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(server.server_close)
            stack.callback(thread.join, 5)
            stack.callback(server.shutdown)
            base = f'http://127.0.0.1:{server.server_address[1]}'
            path = '/consulta?ean=' + EAN + ('&idade_maxima_segundos=60' if cache else '')

            def request(barrier):
                barrier.wait(timeout=10)
                start = perf_counter()
                req = Request(base + path, headers={'Authorization': 'Bearer ' + KEY})
                try:
                    response = urlopen(req, timeout=15)
                except HTTPError as exc:
                    response = exc
                with response:
                    body = json.load(response)
                    status = response.code
                return (status, body, (perf_counter() - start) * 1000)

            results = []
            start = perf_counter()
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                for _ in range(WAVES):
                    barrier = Barrier(WORKERS)
                    futures = [pool.submit(request, barrier) for _ in range(WORKERS)]
                    results.extend(f.result(timeout=20) for f in futures)
            elapsed = perf_counter() - start
            latencies = sorted(r[2] for r in results)
            statuses = Counter(r[0] for r in results)
            hits = sum(r[1].get('reutilizado') is True for r in results)
            report = dict(ambiente='MEMORIA' if simulated_store else 'POSTGRESQL',
                          cenario='CACHE_OPT_IN' if cache else 'ORIGEM',
                          requisicoes=len(results), http=dict(statuses),
                          chamadas_produto_origem=source.calls, cache_hits=hits,
                          pico_origem=source.peak, atraso_origem_ms=100,
                          total_ms=round(elapsed * 1000, 2),
                          p50_ms=round(median(latencies), 2),
                          p95_ms=round(latencies[math.ceil(.95 * len(latencies)) - 1], 2),
                          max_ms=round(latencies[-1], 2),
                          req_por_segundo=round(len(results) / elapsed, 2))
            print('ELO_CARGA ' + json.dumps(report, sort_keys=True), flush=True)
            expected = 1 if cache else WORKERS * WAVES
            self.assertEqual(statuses, {200: WORKERS * WAVES})
            self.assertEqual(source.calls, expected)
            self.assertEqual(hits, WORKERS * WAVES - expected)
            self.assertEqual(source.peak, 1)
            for _, body, _ in results:
                self.assertEqual(body['produto']['ean'], EAN)
                self.assertEqual(body['produto']['preco'], normal()['preco'])
                if body.get('reutilizado'):
                    self.assertEqual(body['origem'], 'Elo')
                    self.assertFalse(body['alterado'])
                else:
                    self.assertEqual(body['origem'], 'Simulada')
            self.assertEqual(sum(r[1]['alterado'] for r in results), 1)
            if simulated_store:
                self.assertEqual(store.publish.call_count, expected)
            else:
                self.assertEqual(store.status(71)['produtos_monitorados'], 1)
                self.assertEqual(store.status(71)['ultima_versao'], 1)
                with store.connect() as con:
                    self.assertEqual(con.execute('SELECT COUNT(*) AS n FROM runs').fetchone()['n'], expected)
            return report


class TestPerformanceMemory(PerformanceMixin, unittest.TestCase):
    def test_carga_origem_e_cache(self):
        for cache in (False, True):
            with self.subTest(cache=cache):
                store = Mock(spec=Store)
                def publish(loja, products, started, *, receipt):
                    receipt['run_id'] = store.publish.call_count
                    return int(store.publish.call_count == 1)
                store.publish.side_effect = publish
                store.cache_candidate.return_value = dict(normal(), last_checked_at=INSTANT)
                self.workload(db='mock', store=store, simulated_store=True, cache=cache)


class TestPerformancePostgres(PerformanceMixin, unittest.TestCase):
    def test_carga_origem_e_cache_com_banco_real(self):
        for cache in (False, True):
            with self.subTest(cache=cache):
                db = isolated_database(self)
                self.workload(db=db, store=Store(db), simulated_store=False, cache=cache)
