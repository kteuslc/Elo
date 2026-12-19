"""Banco PostgreSQL isolado por teste, sem tocar no banco real do Elo."""
import os
import secrets
import unittest
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo, conninfo_to_dict


def isolated_database(testcase: unittest.TestCase) -> str:
    base = os.environ.get('ELO_TEST_DATABASE_URL')
    if not base:
        raise unittest.SkipTest(
            'Exige PostgreSQL de teste. Use: docker compose --profile test run --rm --build testes'
        )
    # Nunca usar uma URL de producao: requer marcadores explicitos no banco e usuario.
    info = conninfo_to_dict(base)
    if info.get('dbname') != 'elo_test' or info.get('user') != 'elo_test':
        raise RuntimeError('ELO_TEST_DATABASE_URL deve apontar para elo_test com usuario elo_test')
    schema = 'test_' + secrets.token_hex(10)
    with psycopg.connect(base, autocommit=True) as con:
        con.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))

    def cleanup():
        with psycopg.connect(base, autocommit=True) as con:
            con.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema)))

    testcase.addCleanup(cleanup)
    return make_conninfo(base, options='-c search_path=' + schema)
