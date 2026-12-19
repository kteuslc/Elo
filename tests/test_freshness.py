from datetime import datetime, timedelta
import unittest
from elo.freshness import can_reuse


class TestFreshness(unittest.TestCase):
    def setUp(self):
        self.now = datetime.fromisoformat('2032-12-01T18:00:00+00:00')
        self.product = {'ativo': True, 'preco': '18.35', 'promocao': None,
                        'pack_virtual': None, 'last_checked_at': self.now.isoformat()}

    def check(self, ttl=15, invalidated=False):
        return can_reuse(self.product, now=self.now, invalidated=invalidated, max_age_seconds=ttl)

    def test_padrao_consulta_origem(self):
        self.assertFalse(can_reuse(self.product, now=self.now, invalidated=False))
        self.assertFalse(self.check(0))

    def test_limite_exclusivo(self):
        for age, expected in [(0, True), (14, True), (15, False), (16, False)]:
            with self.subTest(age=age):
                self.product['last_checked_at'] = (self.now - timedelta(seconds=age)).isoformat()
                self.assertEqual(self.check(), expected)

    def test_ttl_invalido(self):
        for ttl in [-1, 61, True, 1.5, '15']:
            with self.subTest(ttl=ttl), self.assertRaises(ValueError):
                self.check(ttl)
        self.assertTrue(self.check(60))

    def test_horarios_invalidos(self):
        for value in [None, '', 'invalido', '2032-12-01T18:00:00', (self.now + timedelta(seconds=1)).isoformat()]:
            with self.subTest(value=value):
                self.product['last_checked_at'] = value
                self.assertFalse(self.check())
        self.product.pop('last_checked_at')
        self.assertFalse(self.check())
        self.now = self.now.replace(tzinfo=None)
        with self.assertRaises(ValueError):
            self.check()

    def test_virada_comercial(self):
        self.now = datetime.fromisoformat('2032-12-02T03:00:00+00:00')
        self.product['last_checked_at'] = '2032-12-02T02:59:59+00:00'
        self.assertFalse(self.check())
        self.product['last_checked_at'] = '2032-12-02T00:00:00-03:00'
        self.assertTrue(self.check())

    def test_sem_produto_inativo_ou_sem_preco(self):
        for changes in [{'ativo': False}, {'preco': None}]:
            with self.subTest(changes=changes):
                original = self.product.copy()
                self.product.update(changes)
                self.assertFalse(self.check())
                self.product = original
        self.product = None
        self.assertFalse(self.check())

    def test_condicoes_comerciais_exigem_origem(self):
        for field in ['promocao', 'pack_virtual']:
            with self.subTest(field=field):
                self.product[field] = {'ativo': True}
                self.assertFalse(self.check())
                self.product.pop(field)
                self.assertFalse(self.check())
                self.product[field] = None

    def test_invalidacao_exige_origem(self):
        self.assertTrue(self.check())
        self.assertFalse(self.check(invalidated=True))
        self.assertFalse(self.check(invalidated=None))
