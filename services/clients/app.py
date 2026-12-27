"""Service clients : le référentiel des clients du CRM."""

import os
import time
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
from fastapi import Query, Response
from pydantic import BaseModel, StringConstraints

from crm_commun.application import creer
from crm_commun.base import pool
from crm_commun.erreurs import conflit, introuvable
from crm_commun.evenements import enregistrer

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    id         uuid PRIMARY KEY,
    nom        text NOT NULL,
    entreprise text NOT NULL,
    email      text NOT NULL UNIQUE,
    telephone  text,
    actif      boolean NOT NULL DEFAULT true,
    cree_le    timestamptz NOT NULL DEFAULT now()
);
"""
COLONNES = "id, nom, entreprise, email, telephone, actif, cree_le"

# Lenteur artificielle, pour démontrer la propagation d'un problème par un lien synchrone.
LATENCE_MS = int(os.getenv("LATENCE_MS", "0"))

app = creer("Service clients", SCHEMA)

Texte = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=200,
                                         pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Telephone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9 ]{6,20}$")]


class ClientSaisi(BaseModel):
    nom: Texte
    entreprise: Texte
    email: Email
    telephone: Telephone | None = None


@app.get("/api/v1/clients")
def lister(reponse: Response, recherche: str = "", page: int = Query(0, ge=0), size: int = Query(20, ge=1, le=100)):
    # % et _ sont des jokers de LIKE : on les neutralise pour chercher le texte exact.
    texte = recherche.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    filtre, valeurs = "actif AND (nom ILIKE %s OR entreprise ILIKE %s)", (f"%{texte}%",) * 2
    with pool.connection() as cnx:
        total = cnx.execute(f"SELECT count(*) AS n FROM clients WHERE {filtre}", valeurs).fetchone()["n"]
        lignes = cnx.execute(f"SELECT {COLONNES} FROM clients WHERE {filtre} ORDER BY cree_le DESC, id LIMIT %s OFFSET %s",
                             (*valeurs, size, page * size)).fetchall()
    reponse.headers["X-Total-Count"] = str(total)
    return lignes


@app.post("/api/v1/clients", status_code=201)
def creer_client(saisie: ClientSaisi, reponse: Response):
    try:
        with pool.connection() as cnx:
            client = cnx.execute(
                f"INSERT INTO clients (id, nom, entreprise, email, telephone) VALUES (%s, %s, %s, %s, %s) RETURNING {COLONNES}",
                (uuid4(), saisie.nom, saisie.entreprise, saisie.email, saisie.telephone)).fetchone()
            enregistrer(cnx, "client.cree", {"client_id": str(client["id"]), "nom": client["nom"],
                                             "entreprise": client["entreprise"]})
    except psycopg.errors.UniqueViolation:
        raise conflit("Un client utilise déjà cette adresse e-mail.")
    reponse.headers["Location"] = f"/api/v1/clients/{client['id']}"
    return client


@app.get("/api/v1/clients/{id}")
def lire(id: UUID):
    if LATENCE_MS:
        time.sleep(LATENCE_MS / 1000)
    with pool.connection() as cnx:
        client = cnx.execute(f"SELECT {COLONNES} FROM clients WHERE id = %s", (id,)).fetchone()
    if not client:
        raise introuvable("Client")
    return client


@app.put("/api/v1/clients/{id}")
def modifier(id: UUID, saisie: ClientSaisi):
    try:
        with pool.connection() as cnx:
            client = cnx.execute(
                f"UPDATE clients SET nom=%s, entreprise=%s, email=%s, telephone=%s WHERE id=%s AND actif RETURNING {COLONNES}",
                (saisie.nom, saisie.entreprise, saisie.email, saisie.telephone, id)).fetchone()
    except psycopg.errors.UniqueViolation:
        raise conflit("Un client utilise déjà cette adresse e-mail.")
    if not client:
        raise introuvable("Client")
    return client


@app.delete("/api/v1/clients/{id}", status_code=204)
def archiver(id: UUID):
    """Archive sans effacer : les opportunités passées gardent leur client."""
    with pool.connection() as cnx:
        if not cnx.execute("UPDATE clients SET actif = false WHERE id = %s RETURNING id", (id,)).fetchone():
            raise introuvable("Client")
