"""Cliente de leitura da origem de produtos."""
from secrets import token_urlsafe
from .simulator import SimulatedTransport
from urllib import error
import json
import time

class SourceError(RuntimeError):
    def __init__(self, status: int | None, reason: str):
        super().__init__(reason)
        self.status = status


class SourceClient:
    def __init__(self, config, transport=None, sleep=time.sleep, now=time.monotonic):
        self.cfg = config
        self._credential = token_urlsafe(32)
        self.transport = SimulatedTransport(self._credential, now=now) if transport is None else transport
        self.sleep = sleep
        self.now = now
        self._token = None
        self._expiry = 0
        self._shop_checked = False

    def _call(self, path, method='GET', payload=None, protected=True):
        renewed = False
        temporary_retries = 0
        while True:
            if protected:
                self._ensure_token()
            headers = {'Accept':'application/json'}
            if payload is not None:
                headers['Content-Type']='application/json'
            if protected:
                headers['Authorization']='Bearer ' + self._token
            try:
                return self.transport(path, method, headers, payload)
            except error.HTTPError as exc:
                status = exc.code
                exc.close()  # Fecha resposta de erro antes de repetir ou propagar.
                if status == 401 and protected and not renewed:
                    self._token = None
                    renewed = True
                    continue
                if status in (429,503) and temporary_retries < 2:
                    self.sleep(2 ** temporary_retries)
                    temporary_retries += 1
                    continue
                raise SourceError(status, f'Origem simulada respondeu HTTP {status}') from None
            except (error.URLError, TimeoutError, ConnectionError) as exc:
                raise SourceError(None, 'Falha de rede ao consultar origem simulada') from None
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
                raise SourceError(None, 'Resposta JSON invalida da origem simulada') from None

    def _ensure_token(self):
        if self._token and self.now() < self._expiry:
            return
        res = self._call('session', 'POST', {'credential': self._credential}, protected=False)
        if not isinstance(res, dict) or not isinstance(res.get('ticket'), str) or not res['ticket']:
            raise SourceError(None, 'Token de sessao invalido')
        ttl = res.get('ttl')
        if type(ttl) is not int or ttl < 1:
            raise SourceError(None, 'Expiracao de token invalida')
        self._token = res['ticket']
        self._expiry = self.now() + ttl

    def verify_shop(self):
        if self._shop_checked:
            return
        shops = self._call('shops')
        if not isinstance(shops, list) or self.cfg.shop_id not in shops:
            raise SourceError(403, 'Credencial nao autorizada para a loja configurada')
        self._shop_checked = True

    def get_product(self, ean):
        return self._call(f'item/{self.cfg.shop_id}/{ean}')
