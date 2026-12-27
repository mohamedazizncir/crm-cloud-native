"""Erreurs au format Problem Details (RFC 9457)."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .journal import log, trace_id


class Erreur(Exception):
    def __init__(self, statut: int, titre: str, detail: str, entetes: dict | None = None):
        super().__init__(detail)
        self.statut, self.titre, self.detail, self.entetes = statut, titre, detail, entetes


def introuvable(quoi: str) -> Erreur:
    return Erreur(404, "Ressource introuvable", f"{quoi} introuvable.")


def conflit(detail: str) -> Erreur:
    return Erreur(409, "Conflit", detail)


def _reponse(requete: Request, statut: int, titre: str, detail: str, entetes=None, **plus) -> JSONResponse:
    corps = {"type": "about:blank", "title": titre, "status": statut, "detail": detail,
             "instance": requete.url.path, "trace": trace_id(), **plus}
    return JSONResponse(corps, statut, entetes, media_type="application/problem+json")


def installer(app: FastAPI) -> None:
    @app.exception_handler(Erreur)
    def _metier(requete: Request, e: Erreur):
        return _reponse(requete, e.statut, e.titre, e.detail, e.entetes)

    @app.exception_handler(HTTPException)
    def _http(requete: Request, e: HTTPException):
        return _reponse(requete, e.status_code, "Requête refusée", str(e.detail), e.headers)

    @app.exception_handler(RequestValidationError)
    def _validation(requete: Request, e: RequestValidationError):
        champs = [{"champ": ".".join(map(str, x["loc"][1:])), "message": x["msg"]} for x in e.errors()]
        return _reponse(requete, 422, "Données invalides", "Un ou plusieurs champs sont invalides.", champs=champs)

    @app.exception_handler(Exception)
    def _imprevu(requete: Request, e: Exception):
        log.error("Erreur imprévue sur %s", requete.url.path, exc_info=e)
        return _reponse(requete, 500, "Erreur interne", "Une erreur interne est survenue.")
