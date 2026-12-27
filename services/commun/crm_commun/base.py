"""Accès à PostgreSQL : un pool de connexions par service, SQL explicite."""

import os
import time

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA_OUTBOX = """
CREATE TABLE IF NOT EXISTS outbox (
    id          uuid PRIMARY KEY,
    sujet       text NOT NULL,
    donnees     jsonb NOT NULL,
    traceparent text,
    cree_le     timestamptz NOT NULL DEFAULT now(),
    publie_le   timestamptz
);
CREATE INDEX IF NOT EXISTS outbox_a_publier ON outbox (cree_le) WHERE publie_le IS NULL;
"""

pool = ConnectionPool(
    # Les paramètres PGHOST, PGUSER, PGPASSWORD et PGDATABASE sont lus par libpq.
    conninfo="",
    min_size=1,
    max_size=int(os.getenv("DB_POOL_MAX", "5")),
    timeout=5,
    kwargs={"row_factory": dict_row, "connect_timeout": 3},
    # Écarte une connexion morte, par exemple après un redémarrage de PostgreSQL.
    check=ConnectionPool.check_connection,
    open=False,
)


def initialiser(schema: str, essais: int = 30) -> None:
    """Crée le schéma. Le verrou évite que deux réplicas le créent en même temps."""
    for essai in range(essais):
        try:
            with psycopg.connect("", connect_timeout=3) as cnx:
                cnx.execute("SELECT pg_advisory_xact_lock(4242)")
                cnx.execute(schema)
            break
        except psycopg.OperationalError:
            if essai == essais - 1:
                raise
            time.sleep(1)
    pool.open()


def disponible() -> bool:
    try:
        with pool.connection(timeout=2) as cnx:
            cnx.execute("SELECT 1")
        return True
    except Exception:
        return False
