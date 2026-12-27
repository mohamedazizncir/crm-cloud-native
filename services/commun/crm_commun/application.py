"""Construction d'un service : cycle de vie, sondes, métriques, traces et erreurs."""

import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from . import base, erreurs, evenements, journal

VERSION = os.getenv("VERSION", "dev")
TECHNIQUES = {"/sante/vivant", "/sante/pret", "/metrics"}

REQUETES = Counter("crm_http_requetes_total", "Requêtes HTTP", ["methode", "route", "statut"])
DUREE = Histogram("crm_http_duree_secondes", "Durée des requêtes HTTP", ["methode", "route"],
                  buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10))


def creer(titre: str, schema: str, publie: bool = True) -> FastAPI:
    @asynccontextmanager
    async def cycle(_: FastAPI):
        journal.configurer()
        await run_in_threadpool(base.initialiser, schema + (base.SCHEMA_OUTBOX if publie else ""))
        publieur = evenements.Publieur() if publie else None
        if publieur:
            publieur.start()
        journal.log.info("%s %s démarré", titre, VERSION)
        yield
        if publieur:
            await run_in_threadpool(publieur.arreter)
        base.pool.close()
        journal.log.info("%s arrêté proprement", titre)

    app = FastAPI(title=titre, version=VERSION, lifespan=cycle,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    erreurs.installer(app)

    @app.middleware("http")
    async def observer(requete: Request, suite):
        if requete.url.path in TECHNIQUES:
            return await suite(requete)
        journal.reprendre_trace(requete.headers.get("traceparent"))
        debut, statut = time.perf_counter(), 500
        try:
            reponse = await suite(requete)
            statut = reponse.status_code
            reponse.headers["X-Trace-Id"] = journal.trace_id()
            reponse.headers["X-Version"] = VERSION
            return reponse
        finally:
            duree = time.perf_counter() - debut
            route = getattr(requete.scope.get("route"), "path", "inconnue")
            REQUETES.labels(requete.method, route, statut).inc()
            DUREE.labels(requete.method, route).observe(duree)
            journal.log.info("%s %s -> %s (%.0f ms)", requete.method, requete.url.path, statut, duree * 1000)

    @app.get("/sante/vivant", include_in_schema=False)
    async def vivant():
        """Le processus répond. Ne teste pas la base : redémarrer le service ne la réparerait pas."""
        return {"statut": "UP", "version": VERSION}

    @app.get("/sante/pret", include_in_schema=False)
    def pret(reponse: Response):
        """Le service peut traiter des requêtes : la base répond."""
        ok = base.disponible()
        reponse.status_code = 200 if ok else 503
        return {"statut": "UP" if ok else "DOWN", "version": VERSION}

    @app.get("/metrics", include_in_schema=False)
    def metriques():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
