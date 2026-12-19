"""Casos sinteticos de evolucao de packs."""
import copy
import unittest
from types import SimpleNamespace
from elo.validation import validate_product, ValidationError, canonical_json

DISCO = '0000000000104'
PLACA = '0000000000105'


def raw_disco():
    return {'ean': DISCO, 'descricao': 'Disco de ensaio violeta',
            'loja': 71, 'ativo': True, 'preco': 7.35, 'promocao': None,
            'pack_virtual': {'ativo': True, 'inicio': '2032-12-01', 'fim': '2032-12-31',
                             'faixas': [{'quantidade_minima': 12, 'quantidade_maxima': 999999,
                                         'preco_unitario': 6.15, 'preco_total_minimo': 73.80}]}}


def raw_placa():
    return {'ean': PLACA, 'descricao': 'Placa de ensaio verde',
            'loja': 71, 'ativo': True, 'preco': 15.75, 'promocao': None,
            'pack_virtual': {'ativo': True, 'inicio': '2032-11-06', 'fim': '2032-12-06',
                             'faixas': [{'quantidade_minima': 2, 'quantidade_maxima': 999999,
                                         'preco_unitario': 12.25, 'preco_total_minimo': 24.50}]}}


def normalize(raw):
    return validate_product(raw, 71, raw['ean'])


def tier(raw):
    return raw['pack_virtual']['faixas'][0]


class TestPackContract(unittest.TestCase):
    def test_disco_sintetico(self):
        p = normalize(raw_disco())
        self.assertEqual(p['preco'], '7.35')
        self.assertEqual(tier(p), {'quantidade_minima': 12, 'quantidade_maxima': 999999,
                                  'preco_unitario': '6.15', 'preco_total_minimo': '73.80'})
        self.assertEqual(p['pack_virtual']['fim'], '2032-12-31')

    def test_placa_sintetico(self):
        p = normalize(raw_placa())
        self.assertEqual(tier(p)['preco_unitario'], '12.25')
        self.assertEqual(tier(p)['preco_total_minimo'], '24.50')
        self.assertIsNone(p['promocao'])

    def test_total_divergente_um_centavo(self):
        for total in ('73.79', '73.81'):
            with self.subTest(total=total):
                p = raw_disco()
                tier(p)['preco_total_minimo'] = total
                with self.assertRaisesRegex(ValidationError, 'Total minimo do pack diverge'):
                    normalize(p)

    def test_aritmetica_exata_sem_float(self):
        p = raw_disco()
        tier(p).update(quantidade_minima=3, preco_unitario='0.10', preco_total_minimo='0.30')
        self.assertEqual(tier(normalize(p))['preco_total_minimo'], '0.30')

    def test_faixas_multiplas_ordenadas_idempotentes(self):
        p = raw_disco()
        tier(p)['quantidade_maxima'] = 23
        p['pack_virtual']['faixas'].insert(0, {'quantidade_minima':24, 'quantidade_maxima':999999,
                                              'preco_unitario':'5.45', 'preco_total_minimo':'130.80'})
        first = normalize(p)
        self.assertEqual([t['quantidade_minima'] for t in first['pack_virtual']['faixas']], [12,24])
        p['pack_virtual']['faixas'].reverse()
        self.assertEqual(canonical_json(first), canonical_json(normalize(p)))

    def test_faixa_sobreposta_rejeitada(self):
        p = raw_disco()
        p['pack_virtual']['faixas'].append({'quantidade_minima':24,'quantidade_maxima':25,
                                             'preco_unitario':'5.45','preco_total_minimo':'130.80'})
        with self.assertRaisesRegex(ValidationError, 'sobrepostas'):
            normalize(p)

    def test_pack_nulo_e_inativo_preservados(self):
        p = raw_disco()
        p['pack_virtual']['ativo'] = False
        self.assertFalse(normalize(p)['pack_virtual']['ativo'])
        p['pack_virtual'] = None
        self.assertIsNone(normalize(p)['pack_virtual'])

    def test_vigencia_preservada_sem_reinterpretar_relogio(self):
        p = raw_placa()
        p['pack_virtual'].update(inicio='2020-01-01', fim='2020-01-31')
        result = normalize(p)['pack_virtual']
        self.assertTrue(result['ativo'])
        self.assertEqual(result['fim'], '2020-01-31')
        # A vigencia efetiva e uma etapa posterior, nao muda o historico original.


class SourceFixture:
    def __init__(self, raw):
        self.raw = raw
    def verify_shop(self):
        pass
    def get_product(self, ean):
        if isinstance(self.raw, Exception):
            raise self.raw
        return copy.deepcopy(self.raw)


class TestPackPostgres(unittest.TestCase):
    def setUp(self):
        from _pg import isolated_database
        from elo.storage import Store
        from elo.query_service import consultar_ean
        self.cfg = SimpleNamespace(database=isolated_database(self), shop_id=71)
        self.store = Store(self.cfg.database)
        self.consultar_ean = consultar_ean

    def consult(self, raw):
        return self.consultar_ean(self.cfg, DISCO, store=self.store, client=SourceFixture(raw))

    def current(self):
        return self.store.current_products(71,'',100)['produtos'][0]

    def test_pack_repetido_alterado_e_removido(self):
        raw = raw_disco()
        self.assertTrue(self.consult(raw)['alterado'])
        self.assertFalse(self.consult(raw)['alterado'])
        tier(raw).update(preco_unitario='5.45', preco_total_minimo='65.40')
        self.assertTrue(self.consult(raw)['alterado'])
        raw['pack_virtual'] = None
        self.assertTrue(self.consult(raw)['alterado'])
        self.assertFalse(self.consult(raw)['alterado'])
        events = self.store.changes(71,0,100)['alteracoes']
        self.assertEqual(len(events),3)
        self.assertEqual(tier(events[0]['dados'])['preco_unitario'],'6.15')
        self.assertEqual(tier(events[1]['dados'])['preco_unitario'],'5.45')
        self.assertIsNone(events[2]['dados']['pack_virtual'])
        self.assertIsNone(self.current()['pack_virtual'])

    def test_pack_inconsistente_preserva_estado(self):
        self.consult(raw_disco())
        before = self.current()
        bad = raw_disco()
        tier(bad)['preco_total_minimo'] = '73.81'
        with self.assertRaises(ValidationError):
            self.consult(bad)
        self.assertEqual(self.current(), before)
        status = self.store.status(71)
        self.assertEqual(status['ultima_versao'],1)
        self.assertEqual(status['ultima_execucao']['status'],'ERRO')
        self.assertEqual(status['ultima_execucao']['changed'],0)

    def test_409_preserva_pack_e_horarios(self):
        from elo.client import SourceError
        self.consult(raw_disco())
        before = self.current()
        with self.assertRaises(SourceError):
            self.consult(SourceError(409, 'Origem simulada respondeu HTTP 409'))
        self.assertEqual(self.current(), before)
        self.assertEqual(self.store.status(71)['ultima_versao'],1)
