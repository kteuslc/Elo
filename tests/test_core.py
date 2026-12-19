import io
import tempfile
import unittest
import urllib.error
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from elo.collector import collect_once, load_eans
from elo.storage import Store
from elo.validation import validate_product, ValidationError
from elo.client import SourceClient, SourceError
from _pg import isolated_database

EAN = '0000000000101'

def payload(price=9.35, active=True, ean=EAN, store=71):
    return {
        'ean':ean, 'descricao':'Modulo de ensaio azul',
        'loja':store, 'ativo':active,'preco':price if active else None,
        'promocao':{'ativa':True,'preco_de':11.75,'preco_por':price,
                    'inicio':'2032-11-06','fim':'2032-11-22'} if active else None,
        'pack_virtual':{'ativo':True,'inicio':'2032-11-06','fim':'2032-11-22',
                        'faixas':[{'quantidade_minima':4,'quantidade_maxima':999999,
                                   'preco_unitario':7.25,'preco_total_minimo':29.00}]} if active else None
    }

class FakeClient:
    def __init__(self,responses):
        self.responses=responses
    def verify_shop(self):
        pass
    def get_product(self,ean):
        result = self.responses[ean]
        if isinstance(result,Exception):
            raise result
        return result

class TestCore(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)
        self.eans=self.root/'eans.txt'
        self.eans.write_text(EAN+'\n',encoding='utf-8')
        self.cfg=SimpleNamespace(database=isolated_database(self),eans_file=self.eans,
                                 max_eans=100,shop_id=71)
        self.store=Store(self.cfg.database)

    def test_payload_promocao_e_pack(self):
        p=validate_product(payload(),71,EAN)
        self.assertEqual(p['preco'],'9.35')
        self.assertEqual(p['promocao']['preco_por'],'9.35')
        self.assertEqual(p['pack_virtual']['faixas'][0]['preco_total_minimo'],'29.00')

    def test_ean_preserva_zeros(self):
        product=payload(ean='0001234')
        self.assertEqual(validate_product(product,71,'0001234')['ean'],'0001234')

    def test_loja_errada_rejeitada(self):
        with self.assertRaises(ValidationError):
            validate_product(payload(store=2),71,EAN)

    def test_pack_sobreposto_rejeitado(self):
        p=payload()
        p['pack_virtual']['faixas'].append({'quantidade_minima':3,'quantidade_maxima':10,
                                             'preco_unitario':2,'preco_total_minimo':6})
        with self.assertRaises(ValidationError):
            validate_product(p,71,EAN)

    def test_primeira_coleta_e_idempotencia(self):
        first=collect_once(self.cfg,self.store,FakeClient({EAN:payload()}))
        self.assertEqual((first['status'],first['alteracoes']),('OK',1))
        second=collect_once(self.cfg,self.store,FakeClient({EAN:payload()}))
        self.assertEqual(second['alteracoes'],0)
        self.assertEqual(self.store.status(71)['ultima_versao'],1)

    def test_alteracao_preco_gera_versao(self):
        collect_once(self.cfg,self.store,FakeClient({EAN:payload()}))
        update=collect_once(self.cfg,self.store,FakeClient({EAN:payload(8.65)}))
        self.assertEqual(update['alteracoes'],1)
        self.assertEqual(self.store.status(71)['ultima_versao'],2)

    def test_404_nao_desativa(self):
        collect_once(self.cfg,self.store,FakeClient({EAN:payload()}))
        response=collect_once(self.cfg,self.store,
            FakeClient({EAN:SourceError(404,'Origem simulada respondeu HTTP 404')}))
        self.assertEqual(response['status'],'ERRO')
        self.assertEqual(self.store.status(71)['ultima_versao'],1)
        current=self.store.current_products(71,'',100)['produtos'][0]
        self.assertTrue(current['ativo'])

    def test_rejeita_lote_inteiro_quando_segundo_falha(self):
        ean2='0000000000102'
        self.eans.write_text(EAN+'\n'+ean2+'\n',encoding='utf-8')
        result=collect_once(self.cfg,self.store,FakeClient({EAN:payload(),ean2:SourceError(503,'HTTP 503')}))
        self.assertEqual(result['status'],'ERRO')
        self.assertEqual(self.store.status(71)['ultima_versao'],0)

    def test_inativo_explicito(self):
        collect_once(self.cfg,self.store,FakeClient({EAN:payload()}))
        response=collect_once(self.cfg,self.store,FakeClient({EAN:payload(active=False)}))
        self.assertEqual(response['alteracoes'],1)
        self.assertFalse(self.store.current_products(71,'',100)['produtos'][0]['ativo'])

    def test_lista_duplicada_rejeitada(self):
        self.eans.write_text(EAN+'\n'+EAN+'\n',encoding='utf-8')
        with self.assertRaises(ValueError):
            load_eans(self.eans,100)

    def test_snapshot_historico(self):
        collect_once(self.cfg,self.store,FakeClient({EAN:payload()}))
        collect_once(self.cfg,self.store,FakeClient({EAN:payload(8.65)}))
        s=self.store.snapshot(71,'',1,100)
        self.assertEqual(s['produtos'][0]['preco'],'9.35')

class TestClient(unittest.TestCase):
    def test_401_renova_apenas_uma_vez(self):
        calls={'auth':0,'product':0}
        def transport(path, method, headers, request_payload):
            if path == 'session':
                calls['auth'] += 1
                return {'ticket':f't-{calls["auth"]}','ttl':3600}
            if path.startswith('item/71/'):
                calls['product'] += 1
                if calls['product']==1:
                    raise urllib.error.HTTPError('https://example.invalid',401,'Unauthorized',{},io.BytesIO())
                return payload()
            raise AssertionError(path)
        cfg=SimpleNamespace(shop_id=71)
        client=SourceClient(cfg,transport=transport)
        self.assertEqual(client.get_product(EAN)['ean'],EAN)
        self.assertEqual(calls['auth'],2)

if __name__=='__main__':
    unittest.main()

class TestDiagnosticHTTP(unittest.TestCase):
    def test_http_somente_local_e_chave(self):
        import json
        import threading
        from urllib.request import urlopen, Request
        from urllib.error import HTTPError
        from elo.server import create_server
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cfg = SimpleNamespace(database=isolated_database(self),
                              shop_id=71,api_key='t'*48,
                              listen_host='127.0.0.1',listen_port=0)
        srv = create_server(cfg)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base=f'http://127.0.0.1:{srv.server_address[1]}'
        self.assertEqual(json.load(urlopen(base+'/health'))['status'],'running')
        with self.assertRaises(HTTPError) as forbidden:
            urlopen(base+'/status')
        self.addCleanup(forbidden.exception.close)
        self.assertEqual(forbidden.exception.code,401)
        req=Request(base+'/status',headers={'Authorization':'Bearer '+'t'*48})
        self.assertEqual(json.load(urlopen(req))['loja'],71)

class TestQuality(unittest.TestCase):
    def test_preco_negativo_rejeitado(self):
        with self.assertRaises(ValidationError):
            validate_product(payload(price=-1),71,EAN)

    def test_ativo_sem_preco_rejeitado(self):
        product=payload()
        product['preco']=None
        with self.assertRaises(ValidationError):
            validate_product(product,71,EAN)

    def test_resposta_com_ean_divergente_rejeitada(self):
        with self.assertRaises(ValidationError):
            validate_product(payload(ean='1234567'),71,EAN)

    def test_pack_valor_invalidado_rejeitado(self):
        product=payload()
        product['pack_virtual']['faixas'][0]['preco_total_minimo']=-3
        with self.assertRaises(ValidationError):
            validate_product(product,71,EAN)
