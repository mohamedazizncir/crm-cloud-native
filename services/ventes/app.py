"""Service ventes : les opportunités commerciales et leur avancement."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from fastapi import Query, Response
from pydantic import BaseModel, Field, StringConstraints

from crm_commun import evenements
from crm_commun.application import creer
from crm_commun.base import pool
from crm_commun.erreurs import Erreur, conflit, introuvable
from crm_commun.journal import log, traceparent

SCHEMA = """
CREATE TABLE IF NOT EXISTS opportunites (
    id         uuid PRIMARY KEY,
    client_id  uuid NOT NULL,
    client_nom text NOT NULL,
    titre      text NOT NULL,
    montant    numeric(12, 2) NOT NULL CHECK (montant > 0),
    statut     text NOT NULL DEFAULT 'NOUVELLE',
    cree_le    timestamptz NOT NULL DEFAULT now(),
    modifie_le timestamptz NOT NULL DEFAULT now()
);
"""
COLONNES = "id, client_id, client_nom, titre, montant::float8 AS montant, statut, cree_le, modifie_le"


class Statut(StrEnum):
    NOUVELLE = "NOUVELLE"
    QUALIFIEE = "QUALIFIEE"
    PROPOSITION = "PROPOSITION"
    GAGNEE = "GAGNEE"
    PERDUE = "PERDUE"


SUIVANTS = {
    Statut.NOUVELLE: {Statut.QUALIFIEE, Statut.PERDUE},
    Statut.QUALIFIEE: {Statut.PROPOSITION, Statut.PERDUE},
    Statut.PROPOSITION: {Statut.GAGNEE, Statut.PERDUE},
    Statut.GAGNEE: set(),
    Statut.PERDUE: set(),
}

app = creer("Service ventes", SCHEMA)


class OpportuniteSaisie(BaseModel):
    client_id: UUID
    titre: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    montant: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class Avancement(BaseModel):
    statut: Statut


def lire_client(client_id: UUID) -> dict:
    """Lien SYNCHRONE : on attend la réponse du service clients, appelé par le sidecar Dapr.

    Dapr gère la découverte, le chiffrement, le délai maximal, les nouveaux essais et le disjoncteur
    (voir k8s/dapr/resilience.yaml). Il ne reste ici qu'à traduire le résultat.
    """
    indisponible = Erreur(503, "Service indisponible", "Le service clients ne répond pas. Réessayez dans un instant.",
                          {"Retry-After": "10"})
    try:
        reponse = evenements.dapr.get(f"/v1.0/invoke/clients-service/method/api/v1/clients/{client_id}",
                                      headers={"traceparent": traceparent.get()})
    except httpx.HTTPError as e:
        log.warning("Appel du service clients impossible : %s", e)
        raise indisponible
    if reponse.status_code == 404:
        raise Erreur(422, "Client inconnu", "Le client indiqué n'existe pas.")
    if reponse.status_code != 200:
        log.warning("Le service clients a répondu %s : %s", reponse.status_code, reponse.text[:200])
        raise indisponible
    return reponse.json()


@app.get("/api/v1/opportunites")
def lister(reponse: Response, statut: Statut | None = None, client_id: UUID | None = None,
           page: int = Query(0, ge=0), size: int = Query(20, ge=1, le=100)):
    filtre = "(%s::text IS NULL OR statut = %s) AND (%s::uuid IS NULL OR client_id = %s)"
    valeurs = (statut, statut, client_id, client_id)
    with pool.connection() as cnx:
        total = cnx.execute(f"SELECT count(*) AS n FROM opportunites WHERE {filtre}", valeurs).fetchone()["n"]
        lignes = cnx.execute(f"SELECT {COLONNES} FROM opportunites WHERE {filtre} ORDER BY cree_le DESC, id LIMIT %s OFFSET %s",
                             (*valeurs, size, page * size)).fetchall()
    reponse.headers["X-Total-Count"] = str(total)
    return lignes


@app.post("/api/v1/opportunites", status_code=201)
def creer_opportunite(saisie: OpportuniteSaisie, reponse: Response):
    # L'appel réseau se fait avant d'ouvrir la transaction, pour ne pas bloquer une connexion.
    client = lire_client(saisie.client_id)
    if not client["actif"]:
        raise Erreur(422, "Client archivé", "Ce client est archivé.")
    with pool.connection() as cnx:
        ligne = cnx.execute(
            f"INSERT INTO opportunites (id, client_id, client_nom, titre, montant) VALUES (%s, %s, %s, %s, %s) RETURNING {COLONNES}",
            (uuid4(), saisie.client_id, client["nom"], saisie.titre, saisie.montant)).fetchone()
    reponse.headers["Location"] = f"/api/v1/opportunites/{ligne['id']}"
    return ligne


@app.get("/api/v1/opportunites/{id}")
def lire(id: UUID):
    with pool.connection() as cnx:
        ligne = cnx.execute(f"SELECT {COLONNES} FROM opportunites WHERE id = %s", (id,)).fetchone()
    if not ligne:
        raise introuvable("Opportunité")
    return ligne


@app.post("/api/v1/opportunites/{id}/avancement")
def avancer(id: UUID, demande: Avancement):
    """Lien ASYNCHRONE : la vente est enregistrée tout de suite, la notification suivra."""
    with pool.connection() as cnx:
        actuelle = cnx.execute("SELECT statut FROM opportunites WHERE id = %s FOR UPDATE", (id,)).fetchone()
        if not actuelle:
            raise introuvable("Opportunité")
        if demande.statut not in SUIVANTS[Statut(actuelle["statut"])]:
            raise conflit(f"Passage de {actuelle['statut']} à {demande.statut} impossible.")
        ligne = cnx.execute(f"UPDATE opportunites SET statut = %s, modifie_le = now() WHERE id = %s RETURNING {COLONNES}",
                            (demande.statut, id)).fetchone()
        if demande.statut in (Statut.GAGNEE, Statut.PERDUE):
            evenements.enregistrer(cnx, f"opportunite.{demande.statut.lower()}", {
                "opportunite_id": str(id), "client_nom": ligne["client_nom"],
                "titre": ligne["titre"], "montant": ligne["montant"]})
    return ligne


@app.get("/api/v1/statistiques")
def statistiques():
    with pool.connection() as cnx:
        lignes = cnx.execute("SELECT statut, count(*) AS nombre, sum(montant)::float8 AS montant "
                             "FROM opportunites GROUP BY statut").fetchall()
    par_statut = {s: {"nombre": 0, "montant": 0.0} for s in Statut}
    for l in lignes:
        par_statut[l["statut"]] = {"nombre": l["nombre"], "montant": l["montant"]}
    return par_statut
