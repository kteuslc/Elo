"""API local do Projeto Elo para consulta simulada.

Exposicao somente no localhost do host Docker, com chave nas rotas de dados.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from hmac import compare_digest
from .consultation_gate import ConsultationGate, ConsultationBusy
from time import perf_counter, monotonic
from datetime import datetime, timezone
from uuid import uuid4
from . import __version__
from .client import SourceClient, SourceError
from .query_service import consultar_ean
from .freshness import can_reuse, MAX_AGE_SECONDS
from .data_age import products_age_view, MAX_REPORT_AGE_SECONDS
from .pack_validity import commercial_date, consultation_view, products_view
from .storage import Store
from .validation import ValidationError, validate_ean
import json
import logging
import psycopg

log = logging.getLogger('elo')


def single_param(qs, name, default):
    """Rejeita parametros repetidos em vez de escolher um valor silenciosamente."""
    values = qs.get(name, [default])
    if len(values) != 1:
        raise ValueError('parametro repetido')
    return values[0]


def integer_param(qs, name, default, minimum, maximum):
    value = single_param(qs, name, default)
    if not value.isascii() or not value.isdecimal():
        raise ValueError('parametro numerico invalido')
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError('parametro fora da faixa')
    return number


def create_server(cfg, consult_fn=None):
    store = Store(cfg.database)
    # Uma unica instancia reutiliza o token e evita autenticacoes simultaneas.
    gate = ConsultationGate()
    client = None
    last_receipt = None

    def consult(ean, max_age_seconds=0):
        nonlocal client, last_receipt
        validate_ean(ean)
        with gate.slot():
            if consult_fn is not None:
                return consult_fn(ean)
            # Apenas a ultima consulta desta instancia pode ser reutilizada.
            # Sem cache quando o agendamento esta ativo.
            enabled = not getattr(cfg, 'schedule_enabled', False)
            previous, last_receipt = last_receipt, None
            if (enabled and max_age_seconds and previous is not None
                    and previous[0] == ean
                    and 0 <= monotonic() - previous[2] < max_age_seconds):
                candidate = store.cache_candidate(cfg.shop_id, ean, previous[1])
                if (can_reuse(candidate, now=datetime.now(timezone.utc), invalidated=False,
                              max_age_seconds=max_age_seconds)
                        and 0 <= monotonic() - previous[2] < max_age_seconds):
                    checked = candidate['last_checked_at']
                    product = {k: v for k, v in candidate.items() if k != 'last_checked_at'}
                    last_receipt = previous
                    return {'status': 'OK', 'loja': cfg.shop_id,
                            'consultado_em': checked, 'alterado': False,
                            'produto': product, 'origem': 'Elo', 'reutilizado': True}
            if client is None:
                client = SourceClient(cfg)
            receipt = {}
            started = monotonic()
            response = consultar_ean(cfg, ean, store=store, client=client, receipt=receipt)
            if enabled and 'run_id' in receipt:
                last_receipt = (ean, receipt['run_id'], started)
            return response

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # Nao registrar URL completa, parametros, token nem respostas.
            pass

        def send_json(self, code, data):
            body = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            self.http_status = code
            self.duration_ms = round((perf_counter() - self.started) * 1000, 3)
            self.send_response(code)
            self.send_header('X-Request-ID', self.request_id)
            self.send_header('X-Response-Time-Ms', f'{self.duration_ms:.3f}')
            self.send_header('X-Elo-Version', __version__)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def send_api_error(self, http_status, codigo, mensagem, status_origem=None):
            self.error_code = codigo
            self.source_status = status_origem
            # Mantem o campo legado erro e acrescenta os campos do contrato comum.
            return self.send_json(http_status, {
                'status': 'ERRO',
                'codigo': codigo,
                'mensagem': mensagem,
                'erro': mensagem,
                'status_origem': status_origem,
            })

        def do_GET(self):
            self.request_id = uuid4().hex
            self.started = perf_counter()
            self.route = 'desconhecida'
            self.http_status = None
            self.duration_ms = None
            self.error_code = None
            self.source_status = None
            try:
                return self.handle_get()
            except (BrokenPipeError, ConnectionResetError):
                # Cliente desconectou: nao tentar enviar outra resposta.
                self.error_code = 'CLIENTE_DESCONECTADO'
            finally:
                event = {'evento': 'http_request', 'request_id': self.request_id,
                         'metodo': 'GET', 'rota': self.route,
                         'http_status': self.http_status,
                         'duracao_ms': self.duration_ms if self.duration_ms is not None else
                         round((perf_counter() - self.started) * 1000, 3),
                         'codigo': self.error_code, 'status_origem': self.source_status,
                         'versao': __version__}
                # Somente valores controlados; nunca URL, EAN, corpo ou credenciais.
                level = (logging.ERROR if self.http_status is None or self.http_status >= 500
                         else logging.WARNING if self.http_status >= 400 or self.error_code
                         else logging.DEBUG if self.route == '/health' else logging.INFO)
                log.log(level, json.dumps(event, ensure_ascii=False, separators=(',', ':')))

        def handle_get(self):
            try:
                path = urlsplit(self.path)
            except ValueError:
                return self.send_api_error(422, 'PARAMETROS_INVALIDOS',
                                           'parametros de consulta invalidos')
            if path.path in ('/health', '/ready', '/consulta', '/status', '/produtos', '/historico'):
                self.route = path.path
            if path.path == '/health':
                return self.send_json(200, {'servico': 'elo', 'status': 'running'})
            if path.path == '/ready':
                try:
                    store.check_ready()
                except (psycopg.Error, OSError):
                    return self.send_api_error(503, 'BANCO_INDISPONIVEL',
                                               'Banco de dados temporariamente indisponivel')
                return self.send_json(200, {'servico': 'elo', 'status': 'ready',
                                            'versao': __version__, 'postgresql': 'OK'})
            supplied = self.headers.get('Authorization', '')
            expected = 'Bearer ' + cfg.api_key
            # compare_digest em str rejeita caracteres nao ASCII com TypeError.
            if not compare_digest(supplied.encode('utf-8'), expected.encode('utf-8')):
                return self.send_api_error(401, 'NAO_AUTORIZADO', 'nao autorizado')
            qs = parse_qs(path.query, keep_blank_values=True)
            try:
                if path.path == '/consulta':
                    eans = qs.get('ean', [])
                    if len(eans) != 1 or not eans[0]:
                        return self.send_api_error(422, 'EAN_OBRIGATORIO',
                                                   'informe exatamente um EAN')
                    max_age = integer_param(qs, 'idade_maxima_segundos', '0', 0, MAX_AGE_SECONDS)
                    response = consult(eans[0], max_age)
                    return self.send_json(200, consultation_view(response, commercial_date()))
                if path.path == '/status':
                    return self.send_json(200, store.status(cfg.shop_id))
                if path.path == '/produtos':
                    limit = integer_param(qs, 'limite', '100', 1, 500)
                    after = single_param(qs, 'apos_ean', '')
                    if after:
                        # Cursor textual tem o mesmo formato dos EANs armazenados.
                        try:
                            validate_ean(after)
                        except ValidationError as exc:
                            raise ValueError('cursor EAN invalido') from exc
                    report_limit = None
                    if 'limite_atualidade_segundos' in qs:
                        report_limit = integer_param(qs, 'limite_atualidade_segundos', '',
                                                     1, MAX_REPORT_AGE_SECONDS)
                    response = store.current_products(cfg.shop_id, after, limit)
                    if report_limit is not None:
                        now = datetime.now(timezone.utc)
                        view = products_view(response, commercial_date(now))
                        return self.send_json(200, products_age_view(view, now=now, limit=report_limit))
                    return self.send_json(200, products_view(response, commercial_date()))
                if path.path == '/historico':
                    limit = integer_param(qs, 'limite', '100', 1, 500)
                    cursor = integer_param(qs, 'cursor', '0', 0, 2**63 - 1)
                    return self.send_json(200, store.changes(cfg.shop_id, cursor, limit))
            except ConsultationBusy:
                return self.send_api_error(503, 'CONSULTA_OCUPADA',
                                           'Limite de consultas simultaneas atingido; tente novamente')
            except ValidationError:
                return self.send_api_error(422, 'DADOS_INVALIDOS', 'EAN ou dados de entrada invalidos')
            except SourceError as exc:
                if exc.status == 409:
                    return self.send_api_error(409, 'CONDICAO_COMERCIAL_AMBIGUA',
                                               'Condição comercial não homologada ou ambígua', 409)
                if exc.status == 404:
                    status, codigo = 404, 'ORIGEM_NAO_ENCONTRADO'
                elif exc.status in (429, 503):
                    status, codigo = 503, 'ORIGEM_INDISPONIVEL'
                else:
                    status, codigo = 502, 'FALHA_ORIGEM'
                return self.send_api_error(status, codigo, str(exc), exc.status)
            except (ValueError, OverflowError):
                return self.send_api_error(422, 'PARAMETROS_INVALIDOS', 'parametros de consulta invalidos')
            except psycopg.OperationalError:
                return self.send_api_error(503, 'BANCO_INDISPONIVEL',
                                           'Banco de dados temporariamente indisponivel')
            except (BrokenPipeError, ConnectionResetError):
                raise
            except (psycopg.Error, OSError):
                return self.send_api_error(500, 'FALHA_PERSISTENCIA', 'Falha local de persistencia')
            return self.send_api_error(404, 'ROTA_NAO_ENCONTRADA', 'rota nao encontrada')

    return ThreadingHTTPServer((cfg.listen_host, cfg.listen_port), Handler)
