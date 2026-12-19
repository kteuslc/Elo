"""Atualidade opt-in, sem consulta remota ou escrita de estado."""
from datetime import datetime, timedelta
from unittest.mock import Mock, patch
import unittest

from elo.data_age import data_age, products_age_view
from elo.storage import Store
from elo.client import SourceError
from test_api_contract import HTTPMixin, EAN
from test_controlled_cache import CacheMixin, normal, INSTANT, PATH, OPT
from _pg import isolated_database

NOW = datetime.fromisoformat(INSTANT)
REPORT = '/produtos?limite_atualidade_segundos=60'


class TestDataAge(unittest.TestCase):
    def test_limite_exclusivo(self):
        for age, expected in [(0, 'RECENTE'), (59.999, 'RECENTE'), (60, 'DESATUALIZADO')]:
            with self.subTest(age=age):
                p = {'last_checked_at': (NOW-timedelta(seconds=age)).isoformat()}
                a = data_age(p, now=NOW, limit=60)
                self.assertEqual(a['situacao'], expected)
                self.assertEqual(a['idade_segundos'], int(age))

    def test_horarios_desconhecidos_e_futuros(self):
        for value in [None, '', 'x', '2032-12-01T18:00:00', (NOW+timedelta(seconds=1)).isoformat()]:
            with self.subTest(value=value):
                a = data_age({'last_checked_at': value}, now=NOW, limit=60)
                self.assertEqual(a['situacao'], 'INDETERMINADO')
                self.assertIsNone(a['idade_segundos'])
        self.assertEqual(data_age({}, now=NOW, limit=60)['motivo'], 'HORARIO_AUSENTE_OU_INVALIDO')
        self.assertEqual(a['motivo'], 'HORARIO_FUTURO')

    def test_virada_comercial_e_fuso(self):
        now = datetime.fromisoformat('2032-12-02T03:00:00+00:00')
        p = {'last_checked_at': '2032-12-01T23:59:59-03:00'}
        a = data_age(p, now=now, limit=60)
        self.assertEqual((a['situacao'], a['motivo'], a['idade_segundos']),
                         ('DESATUALIZADO', 'DIA_COMERCIAL_DIFERENTE', 1))
        p['last_checked_at'] = '2032-12-02T00:00:00-03:00'
        self.assertEqual(data_age(p, now=now, limit=60)['situacao'], 'RECENTE')

    def test_projecao_nao_muda_dados_nem_certifica_preco(self):
        p = dict(normal(), last_checked_at=INSTANT, ativo=False)
        response = {'produtos': [p], 'tem_mais': True, 'proximo_ean': EAN}
        view = products_age_view(response, now=NOW, limit=60)
        self.assertNotIn('atualidade', p)
        self.assertEqual(view['produtos'][0]['atualidade']['situacao'], 'RECENTE')
        self.assertIs(view['produtos'][0]['ativo'], False)
        self.assertEqual(view['proximo_ean'], EAN)
        self.assertEqual(view['tem_mais'], True)
        self.assertEqual(products_age_view({'produtos': []}, now=NOW, limit=60), {'produtos': []})

    def test_limites_e_referencia_invalidos(self):
        for limit in [0, -1, 86401, True, '60', 1.5]:
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                data_age({}, now=NOW, limit=limit)
        with self.assertRaises(ValueError):
            data_age({}, now=NOW.replace(tzinfo=None), limit=60)


class TestDataAgeHTTP(HTTPMixin, unittest.TestCase):
    def setUp(self):
        self.store = Mock(spec=Store)
        self.consult = Mock()
        self.item = dict(normal(), last_checked_at=INSTANT, last_change_at=INSTANT)
        self.store.current_products.return_value = {'produtos': [self.item], 'tem_mais': False}
        clock = Mock(wraps=datetime)
        clock.now.return_value = NOW
        p = patch('elo.server.datetime', clock)
        p.start()
        self.addCleanup(p.stop)
        with patch('elo.server.Store', return_value=self.store):
            self.start_server('mock', self.consult)

    def test_opt_in_e_contrato_legado(self):
        code, old = self.get('/produtos')
        self.assertEqual(code, 200)
        code, new = self.get(REPORT)
        self.assertEqual(code, 200)
        age = new['produtos'][0].pop('atualidade')
        self.assertEqual(age, {'situacao': 'RECENTE', 'motivo': 'DENTRO_DO_LIMITE',
                               'idade_segundos': 0, 'limite_segundos': 60, 'referencia_em': INSTANT})
        self.assertEqual(old, new)
        self.assertNotIn('atualidade', self.item)
        self.consult.assert_not_called()
        self.store.publish.assert_not_called()
        self.store.fail.assert_not_called()

    def test_validacao_e_autorizacao(self):
        for value in ['', '0', '86401', '-1', '1.2', 'x', '1&limite_atualidade_segundos=2']:
            self.assert_error('/produtos?limite_atualidade_segundos='+value, 422, 'PARAMETROS_INVALIDOS')
        self.assert_error(REPORT, 401, 'NAO_AUTORIZADO', key=None)
        self.store.current_products.assert_not_called()
        self.consult.assert_not_called()

    def test_paginacao_e_referencia_comum(self):
        self.store.current_products.return_value['produtos'].append(
            dict(self.item, ean='0000000000106', last_checked_at=None))
        code, body = self.get(REPORT+'&limite=2&apos_ean=0001')
        self.assertEqual(code, 200)
        self.store.current_products.assert_called_once_with(71, '0001', 2)
        a, b = [p['atualidade'] for p in body['produtos']]
        self.assertEqual(a['referencia_em'], b['referencia_em'])
        self.assertEqual(b['situacao'], 'INDETERMINADO')


class TestDataAgePostgres(CacheMixin, unittest.TestCase):
    def test_passagem_tempo_sem_escrita_e_falha_sem_fallback(self):
        db = isolated_database(self)
        store = Store(db)
        self.start_cache(store, db)
        self.assert_source()
        before = store.status(71)
        initial = store.current_products(71, '', 100)
        self.assertEqual(self.get(REPORT)[1]['produtos'][0]['atualidade']['situacao'], 'RECENTE')
        self.clock.now.return_value = NOW + timedelta(seconds=60)
        self.timer.return_value = 160.0
        self.assertEqual(self.get(REPORT)[1]['produtos'][0]['atualidade']['situacao'], 'DESATUALIZADO')
        self.assertEqual(store.current_products(71, '', 100), initial)
        self.assertEqual(store.status(71), before)
        self.source.result = SourceError(503, 'simulado')
        self.assert_error(OPT, 503, 'ORIGEM_INDISPONIVEL', origem=503)
        self.assertEqual(store.current_products(71, '', 100), initial)
        self.assertEqual(store.status(71)['ultima_versao'], before['ultima_versao'])
        self.assertNotIn('atualidade', self.get('/historico')[1]['alteracoes'][0]['dados'])
