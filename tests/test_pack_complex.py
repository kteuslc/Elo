"""Faixas e promocoes do catalogo sintetico."""
import copy
from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from elo.validation import ValidationError
from elo.storage import Store
from elo.query_service import consultar_ean
from test_pack_contract import DISCO, raw_disco, normalize, SourceFixture
from test_api_contract import HTTPMixin
from _pg import isolated_database


def complex_payload():
    raw = raw_disco()
    raw['pack_virtual']['faixas'] = [
        {'quantidade_minima': 24, 'quantidade_maxima': 30,
         'preco_unitario': '5.45', 'preco_total_minimo': '130.80'},
        {'quantidade_minima': 12, 'quantidade_maxima': 18,
         'preco_unitario': '6.15', 'preco_total_minimo': '73.80'},
    ]
    raw['promocao'] = {'ativa': True, 'preco_de': '7.35', 'preco_por': '6.40',
                       'inicio': '2032-12-03', 'fim': '2032-12-10'}
    return raw


class TestComplexPack(unittest.TestCase):
    def test_lacuna_e_limite_finito_preservados(self):
        p = normalize(complex_payload())
        self.assertEqual([(t['quantidade_minima'], t['quantidade_maxima'])
                          for t in p['pack_virtual']['faixas']], [(12, 18), (24, 30)])
        self.assertEqual([t['preco_unitario'] for t in p['pack_virtual']['faixas']], ['6.15', '5.45'])

    def test_fronteira_compartilhada_rejeitada(self):
        raw = complex_payload()
        raw['pack_virtual']['faixas'][1]['quantidade_maxima'] = 24
        with self.assertRaisesRegex(ValidationError, 'sobrepostas'):
            normalize(raw)
        raw['pack_virtual']['faixas'][1]['quantidade_maxima'] = 23
        self.assertEqual(len(normalize(raw)['pack_virtual']['faixas']), 2)

    def test_quantidades_invalidas_rejeitadas(self):
        for lo, hi in [(0, 30), (24, 23), (True, 30), (24, True), (24, None), (24, '30'), (24.0, 30)]:
            with self.subTest(lo=lo, hi=hi):
                raw = complex_payload()
                raw['pack_virtual']['faixas'][0].update(quantidade_minima=lo, quantidade_maxima=hi)
                with self.assertRaisesRegex(ValidationError, 'Quantidade de pack invalida'):
                    normalize(raw)

    def test_limite_999999_preservado_literalmente(self):
        p = normalize(raw_disco())
        self.assertEqual(p['pack_virtual']['faixas'][0]['quantidade_maxima'], 999999)

    def test_promocao_e_pack_preservados_sem_precedencia(self):
        raw = complex_payload()
        before = copy.deepcopy(raw)
        p = normalize(raw)
        self.assertEqual(p['preco'], '7.35')
        self.assertEqual(p['promocao'], raw['promocao'])
        self.assertEqual(p['pack_virtual']['faixas'], list(reversed(raw['pack_virtual']['faixas'])))
        self.assertEqual(raw, before)


class TestComplexPackHTTP(HTTPMixin, unittest.TestCase):
    def test_consulta_e_lista_nao_combinam_descontos(self):
        p = normalize(complex_payload())
        store = Mock(spec=Store)
        store.current_products.return_value = {'produtos': [p]}
        consult = Mock(return_value={'status': 'OK', 'produto': p})
        with patch('elo.server.Store', return_value=store):
            self.start_server('mock', consult)
        with patch('elo.server.commercial_date', return_value=date(2032, 12, 5)):
            code, result = self.get('/consulta?ean=' + DISCO)
            self.assertEqual(code, 200)
            code, listing = self.get('/produtos')
            self.assertEqual(code, 200)
        expected = {**p, 'pack_vigencia': {'situacao': 'VIGENTE', 'data_referencia': '2032-12-05',
                                           'fuso_horario': 'America/Sao_Paulo'}}
        self.assertEqual(result['produto'], expected)
        self.assertEqual(listing['produtos'][0], expected)
        self.assertNotIn('pack_vigencia', p)


class TestComplexPackPostgres(unittest.TestCase):
    def test_ordem_limites_e_promocao_versionados_independentemente(self):
        cfg = SimpleNamespace(database=isolated_database(self), shop_id=71)
        store = Store(cfg.database)
        raw = complex_payload()
        def consult():
            return consultar_ean(cfg, DISCO, store=store, client=SourceFixture(raw))
        self.assertTrue(consult()['alterado'])
        raw['pack_virtual']['faixas'].reverse()
        self.assertFalse(consult()['alterado'])
        raw['pack_virtual']['faixas'][0]['quantidade_maxima'] = 19
        self.assertTrue(consult()['alterado'])
        raw['promocao'] = None
        self.assertTrue(consult()['alterado'])
        self.assertFalse(consult()['alterado'])
        events = store.changes(71, 0, 100)['alteracoes']
        self.assertEqual(len(events), 3)
        self.assertEqual([e['dados']['pack_virtual']['faixas'][0]['quantidade_maxima'] for e in events], [18, 19, 19])
        self.assertEqual(events[0]['dados']['promocao'], events[1]['dados']['promocao'])
        self.assertIsNone(events[2]['dados']['promocao'])
        self.assertEqual(store.status(71)['ultima_versao'], 3)
        current = store.current_products(71, '', 100)['produtos'][0]
        self.assertEqual(current['pack_virtual'], events[2]['dados']['pack_virtual'])
        self.assertNotIn('pack_vigencia', current)
