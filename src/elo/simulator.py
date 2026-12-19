"""Contrato local do catálogo de demonstração. Cada transporte tem uma sessão isolada."""
from importlib.resources import files
import json
import secrets
import time
from urllib.error import HTTPError


class SimulatedTransport:
    SHOP = 1
    TTL = 120

    def __init__(self, credential, now=time.monotonic):
        self.credential = credential
        self.now = now
        self.ticket = None
        self.expires = 0
        self.catalog = json.loads(files('elo').joinpath('data/catalog.json').read_text(encoding='utf8'))

    def __call__(self, path, method, headers, payload):
        def reject(status):
            raise HTTPError(path, status, 'Simulação local', {}, None)

        if (method, path) == ('POST', 'session'):
            if payload != {'credential': self.credential}:
                reject(401)
            self.ticket = secrets.token_urlsafe(32)
            self.expires = self.now() + self.TTL
            return {'ticket': self.ticket, 'ttl': self.TTL}
        if not self.ticket or headers.get('Authorization') != 'Bearer ' + self.ticket or self.now() >= self.expires:
            reject(401)
        if method != 'GET':
            reject(405)
        if path == 'shops':
            return [self.SHOP]
        parts = path.split('/')
        if len(parts) != 3 or parts[0] != 'item':
            reject(404)
        _, shop, ean = parts
        if shop != str(self.SHOP):
            reject(403)
        item = self.catalog.get(ean)
        if item is None:
            reject(404)
        if item.get('conflict'):
            reject(409)
        if item.get('unavailable'):
            reject(503)
        if item.get('failures'):
            reject(item['failures'].pop(0))
        price = item['unit_price']
        return {'ean': ean, 'loja': self.SHOP, 'descricao': item['label'],
                'ativo': price is not None, 'preco': price}
