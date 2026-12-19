"""Vigencia projetada na API: fronteiras, fuso e preservacao do historico."""
import copy
from datetime import date, datetime
import unittest
from unittest.mock import Mock, patch
from elo.pack_validity import commercial_date, pack_validity, with_pack_validity
from test_pack_contract import raw_disco, raw_placa, normalize, DISCO
from test_api_contract import HTTPMixin
from elo.storage import Store
from _pg import isolated_database


def day(value):
    return date.fromisoformat(value)


class TestPackValidity(unittest.TestCase):
    def test_limites_inclusivos_disco(self):
        p = normalize(raw_disco())
        for value, expected in [('2032-11-30', 'FUTURO'), ('2032-12-01', 'VIGENTE'),
                                ('2032-12-31', 'VIGENTE'), ('2033-01-01', 'EXPIRADO')]:
            with self.subTest(value=value):
                self.assertEqual(pack_validity(p, day(value))['situacao'], expected)

    def test_limites_placa(self):
        p = normalize(raw_placa())
        for value, expected in [('2032-11-05','FUTURO'), ('2032-11-06','VIGENTE'),
                                ('2032-12-06','VIGENTE'), ('2032-12-07','EXPIRADO')]:
            self.assertEqual(pack_validity(p, day(value))['situacao'], expected)

    def test_fuso_loja_na_virada_utc(self):
        for instant, expected in [('2032-12-07T02:59:59+00:00','2032-12-06'),
                                  ('2032-12-07T03:00:00+00:00','2032-12-07')]:
            self.assertEqual(commercial_date(datetime.fromisoformat(instant)), day(expected))
        with self.assertRaises(ValueError):
            commercial_date(datetime(2032,12,7))

    def test_inativo_produto_ou_pack(self):
        for field in ['produto', 'pack']:
            p = normalize(raw_disco())
            (p if field == 'produto' else p['pack_virtual'])['ativo'] = False
            self.assertEqual(pack_validity(p, day('2032-12-10'))['situacao'], 'INATIVO')

    def test_sem_pack(self):
        p = normalize(raw_disco())
        p['pack_virtual'] = None
        self.assertIsNone(pack_validity(p, day('2032-12-10')))

    def test_datas_ausentes_conservador(self):
        for field in ['inicio','fim']:
            p = normalize(raw_disco())
            p['pack_virtual'][field] = None
            self.assertEqual(pack_validity(p, day('2032-12-10'))['situacao'], 'INDETERMINADO')
        p['pack_virtual']['inicio'] = None
        self.assertEqual(pack_validity(p, day('2032-12-10'))['situacao'], 'INDETERMINADO')
        p['pack_virtual']['fim'] = '2032-12-09'
        self.assertEqual(pack_validity(p, day('2032-12-10'))['situacao'], 'EXPIRADO')
        p['pack_virtual'].update(inicio='2032-12-11',fim=None)
        self.assertEqual(pack_validity(p, day('2032-12-10'))['situacao'], 'FUTURO')

    def test_projecao_nao_muda_produto(self):
        p = normalize(raw_disco())
        before = copy.deepcopy(p)
        projected = with_pack_validity(p, day('2033-01-01'))
        self.assertEqual(p, before)
        self.assertEqual(projected['pack_virtual'], before['pack_virtual'])
        self.assertEqual(projected['pack_vigencia'], {'situacao':'EXPIRADO',
            'data_referencia':'2033-01-01','fuso_horario':'America/Sao_Paulo'})


class TestPackValidityHTTP(HTTPMixin, unittest.TestCase):
    def setUp(self):
        self.product = normalize(raw_disco())
        self.store = Mock(spec=Store)
        self.consult = Mock(return_value={'status':'OK','produto':self.product,'alterado':False})
        self.store.current_products.return_value = {'produtos':[self.product], 'tem_mais':False}
        self.store.changes.return_value = {'alteracoes':[{'dados':self.product}]}
        with patch('elo.server.Store',return_value=self.store):
            self.start_server('mock', self.consult)

    def test_consulta_e_produtos_mesma_projecao(self):
        with patch('elo.server.commercial_date',return_value=day('2032-12-01')):
            status, result = self.get('/consulta?ean='+DISCO)
            self.assertEqual(status,200)
            self.assertFalse(result['alterado'])
            status, listing = self.get('/produtos')
            self.assertEqual(status,200)
            self.assertEqual(result['produto'],listing['produtos'][0])
            self.assertEqual(result['produto']['pack_vigencia']['situacao'],'VIGENTE')
            self.assertNotIn('pack_vigencia',self.product)

    def test_historico_sem_projecao_e_passagem_tempo(self):
        with patch('elo.server.commercial_date',return_value=day('2033-01-01')):
            self.assertEqual(self.get('/produtos')[1]['produtos'][0]['pack_vigencia']['situacao'],'EXPIRADO')
            self.assertNotIn('pack_vigencia', self.get('/historico')[1]['alteracoes'][0]['dados'])
        self.assertFalse(self.store.publish.called)
        self.consult.assert_not_called()


class TestPackValidityPostgres(HTTPMixin, unittest.TestCase):
    def test_virada_sem_escrita_ou_historico_artificial(self):
        db = isolated_database(self)
        store = Store(db)
        store.publish(71,[normalize(raw_placa())],'2032-12-01T00:00:00+00:00')
        self.start_server(db, Mock())
        before = store.current_products(71,'',100)
        history = store.changes(71,0,100)
        status = store.status(71)
        for ref, expected in [('2032-12-06','VIGENTE'),('2032-12-07','EXPIRADO')]:
            with patch('elo.server.commercial_date',return_value=day(ref)):
                code, body = self.get('/produtos')
                self.assertEqual(code,200)
                self.assertEqual(body['produtos'][0]['pack_vigencia']['situacao'],expected)
                self.assertEqual(self.get('/historico')[1],history)
        self.assertEqual(store.current_products(71,'',100),before)
        self.assertEqual(store.status(71),status)
