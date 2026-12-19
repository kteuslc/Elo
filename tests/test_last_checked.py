"""Ultima consulta por produto: metadado operacional, nao evento comercial."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from _pg import isolated_database
from elo.storage import Store
from elo.query_service import consultar_ean
from elo.collector import collect_once
from elo.client import SourceError
from test_on_demand import FakeSource, product, EAN

T1 = '2032-11-30T18:00:00+00:00'
T2 = '2032-11-30T18:01:00+00:00'
T3 = '2032-11-30T18:02:00+00:00'
EAN2 = '0000000000106'


class TestLastChecked(unittest.TestCase):
    def setUp(self):
        self.dsn = isolated_database(self)
        self.store = Store(self.dsn)
        self.cfg = SimpleNamespace(database=self.dsn, shop_id=71)
        self.client = FakeSource()

    def publish(self, products, when):
        with patch('elo.storage.utc_now', return_value=when):
            return self.store.publish(71, products, when)

    def current(self):
        return self.store.current_products(71, '', 10)['produtos'][0]

    def test_novo_repetido_e_alterado(self):
        self.assertEqual(self.publish([product()], T1), 1)
        self.assertEqual(self.current()['last_checked_at'], T1)
        self.assertEqual(self.current()['last_change_at'], T1)
        self.assertEqual(self.publish([product()], T2), 0)
        self.assertEqual(self.current()['last_checked_at'], T2)
        self.assertEqual(self.current()['last_change_at'], T1)
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)
        self.assertEqual(self.publish([product('8.85')], T3), 1)
        self.assertEqual(self.current()['last_checked_at'], T3)
        self.assertEqual(self.current()['last_change_at'], T3)
        changes = self.store.changes(71, 0, 10)['alteracoes']
        self.assertEqual(len(changes), 2)
        self.assertNotIn('last_checked_at', changes[0]['dados'])
        self.assertNotIn('last_change_at', changes[1]['dados'])
        self.assertNotIn('last_checked_at', self.store.snapshot(71, '', 1, 10)['produtos'][0])

    def test_migracao_preserva_registro_e_historico(self):
        self.publish([product()], T1)
        with self.store.connect() as con:
            con.execute('ALTER TABLE products DROP COLUMN last_checked_at')
        self.store = Store(self.dsn)
        self.assertIsNone(self.current()['last_checked_at'])
        self.assertEqual(self.current()['last_change_at'], T1)
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)
        self.store = Store(self.dsn)
        self.assertEqual(self.publish([product()], T2), 0)
        self.assertEqual(self.current()['last_checked_at'], T2)
        self.assertEqual(self.current()['last_change_at'], T1)
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)

    def test_consulta_individual_e_falha_preservam_metadados(self):
        self.publish([product()], T1)
        with patch('elo.storage.utc_now', return_value=T2):
            result = consultar_ean(self.cfg, EAN, self.store, self.client)
        self.assertFalse(result['alterado'])
        self.assertEqual(self.current()['last_checked_at'], T2)
        self.assertNotIn('last_checked_at', result['produto'])
        self.client.result = SourceError(404, 'Origem simulada respondeu HTTP 404')
        with patch('elo.storage.utc_now', return_value=T3):
            with self.assertRaises(SourceError):
                consultar_ean(self.cfg, EAN, self.store, self.client)
        self.assertEqual(self.current()['last_checked_at'], T2)
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)

    def test_lote_sucesso_e_falha(self):
        self.publish([product()], T1)
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'eans.txt'
            p.write_text(EAN + '\n' + EAN2 + '\n', encoding='utf-8')
            self.cfg.eans_file, self.cfg.max_eans = p, 10
            with patch.object(self.client, 'get_product', side_effect=[product(), SourceError(404, '404')]):
                with patch('elo.storage.utc_now', return_value=T2):
                    result = collect_once(self.cfg, self.store, self.client)
            self.assertEqual(result['status'], 'ERRO')
            self.assertEqual(self.current()['last_checked_at'], T1)
            self.assertEqual(self.store.status(71)['produtos_monitorados'], 1)
            with patch.object(self.client, 'get_product', side_effect=[product(), product(ean=EAN2)]):
                with patch('elo.storage.utc_now', return_value=T3):
                    result = collect_once(self.cfg, self.store, self.client)
            self.assertEqual(result['status'], 'OK')
            self.assertEqual(result['alteracoes'], 1)
            rows = self.store.current_products(71, '', 10)['produtos']
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(row['last_checked_at'] == T3 for row in rows))
            self.assertEqual(self.store.status(71)['ultima_versao'], 2)

    def test_rollback_preserva_ultima_consulta(self):
        self.publish([product()], T1)
        with self.assertRaises(KeyError):
            self.publish([product(), {'sem_ean': True}], T2)
        self.assertEqual(self.current()['last_checked_at'], T1)
        self.assertEqual(self.store.status(71)['ultima_versao'], 1)
