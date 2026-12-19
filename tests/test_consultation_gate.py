"""Concorrencia local com origem simulada; sem requisicoes a uma origem externa."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import unittest
from unittest.mock import Mock, patch

from elo.consultation_gate import ConsultationGate, ConsultationBusy
from elo.storage import Store
from elo.client import SourceError
from test_controlled_cache import CacheMixin, PATH, OPT, normal, INSTANT


class TestConsultationGate(unittest.TestCase):
    def test_lotacao_e_recuperacao(self):
        gate = ConsultationGate(capacity=1, wait_seconds=0)
        with gate.slot():
            with self.assertRaises(ConsultationBusy):
                with gate.slot():
                    self.fail('admissao indevida')
        with gate.slot():
            pass

    def test_timeout_libera_vaga(self):
        gate = ConsultationGate(capacity=2, wait_seconds=0)
        with gate.slot():
            for _ in range(3):
                with self.assertRaises(ConsultationBusy):
                    with gate.slot():
                        self.fail('lock indevido')
        with gate.slot():
            pass

    def test_excecao_libera_lock(self):
        gate = ConsultationGate(capacity=1, wait_seconds=0)
        with self.assertRaises(RuntimeError):
            with gate.slot():
                raise RuntimeError('simulada')
        with gate.slot():
            pass


class TestConcurrentConsultationHTTP(CacheMixin, unittest.TestCase):
    def start_case(self, capacity=8, wait_seconds=3):
        store = Mock(spec=Store)
        def publish(loja, products, started, *, receipt):
            receipt['run_id'] = 7
            return 1
        store.publish.side_effect = publish
        store.cache_candidate.return_value = dict(normal(), last_checked_at=INSTANT)
        gate = ConsultationGate(capacity, wait_seconds)
        with patch('elo.server.ConsultationGate', return_value=gate):
            self.start_cache(store)
        self.entered = Event()
        self.release = Event()
        original = self.source.get_product
        def blocked(ean):
            self.entered.set()
            if not self.release.wait(4):
                raise AssertionError('teste nao liberou origem')
            return original(ean)
        self.source.get_product = Mock(side_effect=blocked)
        return gate

    def test_fila_cheia_nao_consulta_nem_grava_e_recupera(self):
        self.start_case(capacity=1)
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.get, PATH)
            try:
                self.assertTrue(self.entered.wait(2))
                self.assert_error(OPT, 503, 'CONSULTA_OCUPADA')
                self.store.publish.assert_not_called()
                self.store.fail.assert_not_called()
                self.assertEqual(self.get('/health')[0], 200)
                self.assertEqual(self.source.get_product.call_count, 1)
            finally:
                self.release.set()
            self.assertEqual(first.result(timeout=5)[0], 200)
        self.assert_hit()
        self.assertEqual(self.source.get_product.call_count, 1)

    def test_espera_expirada_sem_invalidacao(self):
        self.start_case(capacity=2, wait_seconds=0.05)
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.get, PATH)
            try:
                self.assertTrue(self.entered.wait(2))
                self.assert_error(PATH, 503, 'CONSULTA_OCUPADA')
                self.store.fail.assert_not_called()
            finally:
                self.release.set()
            self.assertEqual(first.result(timeout=5)[0], 200)
        self.assert_source()
        self.assertEqual(self.source.get_product.call_count, 2)

    def test_mesmo_ean_reutilizacao_explicita_apos_espera(self):
        gate = self.start_case()
        second_admitted = Event()
        acquire = gate._capacity.acquire
        def tracked(*args, **kwargs):
            result = acquire(*args, **kwargs)
            if self.entered.is_set() and result:
                second_admitted.set()
            return result
        with patch.object(gate._capacity, 'acquire', side_effect=tracked):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.get, PATH)
                try:
                    self.assertTrue(self.entered.wait(2))
                    second = pool.submit(self.get, OPT)
                    self.assertTrue(second_admitted.wait(2))
                    self.assertEqual(self.source.get_product.call_count, 1)
                finally:
                    self.release.set()
                self.assertEqual(first.result(timeout=5)[0], 200)
                status, body = second.result(timeout=5)
                self.assertEqual(status, 200)
                self.assertIs(body['reutilizado'], True)
        self.assertEqual(self.source.get_product.call_count, 1)
        self.store.publish.assert_called_once()

    def test_sem_opt_in_aguarda_e_consulta_origem(self):
        self.start_case()
        self.release.set()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.get(PATH), range(2)))
        self.assertEqual([r[0] for r in results], [200, 200])
        self.assertTrue(all(r[1]['origem'] == 'Simulada' for r in results))
        self.assertEqual(self.source.get_product.call_count, 2)

    def test_falha_origem_libera_consulta_seguinte(self):
        self.start_case(capacity=1)
        self.release.set()
        self.source.result = SourceError(409, 'ambigua')
        self.assert_error(PATH, 409, 'CONDICAO_COMERCIAL_AMBIGUA', origem=409)
        self.source.result = normal()
        self.assert_source(OPT)
        self.assertEqual(self.source.get_product.call_count, 2)
