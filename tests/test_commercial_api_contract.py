"""Resultados esperados para o catalogo sintetico."""
import copy
from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from elo.client import SourceError
from elo.query_service import consultar_ean
from elo.storage import Store
from test_api_contract import HTTPMixin
from test_pack_contract import DISCO, SourceFixture, raw_disco
from _pg import isolated_database

EXAMPLES = json.loads((Path(__file__).parent / 'fixtures' / 'catalogo_sintetico.json').read_text(encoding='utf-8'))
INSTANT = '2032-12-01T09:20:00+00:00'
REF = date(2032, 12, 1)


class TestSyntheticContract(HTTPMixin, unittest.TestCase):
    def setUp(self):
        self.cfg = SimpleNamespace(shop_id=71, database='mock')
        self.store = Mock(spec=Store)
        self.store.publish.return_value = 1
        self.source = SourceFixture(raw_disco())
        self.consult = Mock(side_effect=lambda ean: consultar_ean(
            self.cfg, ean, store=self.store, client=self.source))
        with patch('elo.server.Store', return_value=self.store):
            self.start_server('mock', self.consult)

    def test_exemplo_consulta_disco(self):
        with patch('elo.query_service.utc_now', return_value=INSTANT), \
             patch('elo.server.commercial_date', return_value=REF):
            self.assertEqual(self.get('/consulta?ean='+DISCO), (200, EXAMPLES['consulta_disco']))
        self.store.publish.assert_called_once_with(71, [EXAMPLES['historico_disco']['alteracoes'][0]['dados']], INSTANT)

    def test_exemplo_sem_pack(self):
        expected = EXAMPLES['produto_sem_pack']
        self.source.raw = {k: v for k, v in expected.items() if k != 'pack_vigencia'}
        with patch('elo.server.commercial_date', return_value=REF):
            status, response = self.get('/consulta?ean='+expected['ean'])
        self.assertEqual(status, 200)
        self.assertEqual(response['produto'], expected)

    def test_exemplo_409_sem_preco_alternativo(self):
        self.source.raw = SourceError(409, 'Condição comercial não homologada ou ambígua')
        self.assertEqual(self.get('/consulta?ean='+DISCO), (409, EXAMPLES['erro_409']))
        self.store.publish.assert_not_called()
        self.store.current_products.assert_not_called()
        self.store.fail.assert_called_once()


class TestSyntheticContractPostgres(HTTPMixin, unittest.TestCase):
    def test_exemplos_consulta_lista_historico_e_expiracao(self):
        db = isolated_database(self)
        cfg = SimpleNamespace(shop_id=71, database=db)
        store = Store(db)
        source = SourceFixture(raw_disco())
        self.start_server(db, lambda ean: consultar_ean(cfg, ean, store=store, client=source))
        with patch('elo.query_service.utc_now', return_value=INSTANT), \
             patch('elo.storage.utc_now', return_value=INSTANT), \
             patch('elo.server.commercial_date', return_value=REF):
            self.assertEqual(self.get('/consulta?ean='+DISCO), (200, EXAMPLES['consulta_disco']))
            self.assertEqual(self.get('/produtos'), (200, EXAMPLES['produtos_disco']))
            self.assertEqual(self.get('/historico'), (200, EXAMPLES['historico_disco']))
        later = copy.deepcopy(EXAMPLES['produtos_disco'])
        later['produtos'][0]['pack_vigencia'].update(situacao='EXPIRADO', data_referencia='2033-01-01')
        with patch('elo.server.commercial_date', return_value=date(2033, 1, 1)):
            self.assertEqual(self.get('/produtos'), (200, later))
            self.assertEqual(self.get('/historico'), (200, EXAMPLES['historico_disco']))
        self.assertEqual(store.status(71)['ultima_versao'], 1)
