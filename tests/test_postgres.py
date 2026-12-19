"""Garantias especificas do PostgreSQL: transacoes, isolamento e concorrencia."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from _pg import isolated_database
from elo.storage import Store, utc_now


def product(price='25.35'):
    return {'ean': '0000000000106', 'descricao': 'Modulo de ensaio azul',
            'loja': 71, 'ativo': True, 'preco': price,
            'promocao': None, 'pack_virtual': None}


class TestPostgresStorage(unittest.TestCase):
    def setUp(self):
        self.store = Store(isolated_database(self))

    def test_publicacao_atomica_rollback_total(self):
        with self.assertRaises(KeyError):
            self.store.publish(71, [product(), {'sem_ean': True}], utc_now())
        self.assertEqual(self.store.status(71)['produtos_monitorados'], 0)
        self.assertEqual(self.store.status(71)['ultima_versao'], 0)
        self.assertIsNone(self.store.status(71)['ultima_execucao'])

    def test_idempotencia_e_historico_versionado(self):
        self.assertEqual(self.store.publish(71, [product()], utc_now()), 1)
        self.assertEqual(self.store.publish(71, [product()], utc_now()), 0)
        self.assertEqual(self.store.publish(71, [product('24.45')], utc_now()), 1)
        self.assertEqual(self.store.status(71)['ultima_versao'], 2)
        self.assertEqual(self.store.snapshot(71, '', 1, 20)['produtos'][0]['preco'], '25.35')
        self.assertEqual(self.store.snapshot(71, '', 2, 20)['produtos'][0]['preco'], '24.45')

    def test_publicacoes_simultaneas_mesmo_produto(self):
        barrier = Barrier(2)

        def publicar(_):
            barrier.wait(timeout=10)
            return self.store.publish(71, [product()], utc_now())

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(publicar, range(2)))
        self.assertEqual(sorted(results), [0, 1])
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)
        self.assertEqual(len(self.store.changes(71, 0, 10)['alteracoes']), 1)

    def test_esquemas_de_testes_isolados(self):
        other = Store(isolated_database(self))
        self.store.publish(71, [product()], utc_now())
        self.assertEqual(self.store.status(71)['produtos_monitorados'], 1)
        self.assertEqual(other.status(71)['produtos_monitorados'], 0)


if __name__ == '__main__':
    unittest.main()
