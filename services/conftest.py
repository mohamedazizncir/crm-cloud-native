"""Tests sur un vrai PostgreSQL (voir scripts/tester.sh). Le sidecar Dapr est remplacé par un faux."""

import os
import sys
from pathlib import Path

RACINE = Path(__file__).parent
SERVICE = Path.cwd().name
sys.path[:0] = [str(RACINE / "commun"), str(RACINE / SERVICE)]

os.environ.setdefault("PGHOST", "127.0.0.1")
os.environ.setdefault("PGPORT", "55432")
os.environ.setdefault("PGUSER", "postgres")
os.environ.setdefault("PGPASSWORD", "test")
os.environ["PGDATABASE"] = f"test_{SERVICE}"

import httpx  # noqa: E402
import psycopg  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class FauxDapr:
    """Enregistre les appels et répond ce que le test demande."""

    def __init__(self):
        self.publications, self.appels = [], []
        self.publier = lambda requete: httpx.Response(204)
        self.invoquer = lambda requete: httpx.Response(404)

    def __call__(self, requete: httpx.Request) -> httpx.Response:
        if "/publish/" in requete.url.path:
            reponse = self.publier(requete)
            if reponse.is_success:
                self.publications.append(requete)
            return reponse
        self.appels.append(requete)
        return self.invoquer(requete)


@pytest.fixture
def dapr(monkeypatch):
    from crm_commun import evenements

    faux = FauxDapr()
    monkeypatch.setattr(evenements, "dapr", httpx.Client(base_url="http://dapr", transport=httpx.MockTransport(faux)))
    return faux


@pytest.fixture(scope="session")
def application():
    with psycopg.connect("dbname=postgres", autocommit=True) as cnx:
        cnx.execute(f"DROP DATABASE IF EXISTS test_{SERVICE} WITH (FORCE)")
        cnx.execute(f"CREATE DATABASE test_{SERVICE}")
    # Neutralise la tâche de fond avant le démarrage : les tests publient eux-mêmes.
    from crm_commun import evenements
    evenements.INTERVALLE_S = 3600
    import app
    with TestClient(app.app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def client(application, dapr):
    """Le service démarré une fois, avec des tables vides pour chaque test."""
    from crm_commun.base import pool
    with pool.connection() as cnx:
        tables = cnx.execute("SELECT string_agg(tablename, ', ') AS t FROM pg_tables WHERE schemaname = 'public'").fetchone()["t"]
        cnx.execute(f"TRUNCATE {tables}")
    return application
