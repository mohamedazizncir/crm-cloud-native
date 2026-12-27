"""Service notifications : consomme les événements du CRM et garde l'historique des notifications."""

from fastapi import Query, Request, Response
from prometheus_client import Counter
from psycopg.types.json import Jsonb

from crm_commun.application import creer
from crm_commun.base import pool
from crm_commun.journal import log

SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications (
    evenement_id text PRIMARY KEY,
    type         text NOT NULL,
    message      text NOT NULL,
    emis_le      timestamptz NOT NULL,
    recu_le      timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS messages_en_echec (
    id      bigserial PRIMARY KEY,
    contenu jsonb NOT NULL,
    recu_le timestamptz NOT NULL DEFAULT now()
);
"""
RECUS = Counter("crm_evenements_recus_total", "Événements reçus", ["type", "resultat"])

# Ce service ne publie rien : pas d'outbox.
app = creer("Service notifications", SCHEMA, publie=False)


def _montant(valeur: float) -> str:
    return f"{valeur:,.2f} TND".replace(",", " ").replace(".", ",")


MESSAGES = {
    "client.cree": lambda d: f"Nouveau client : {d['nom']} ({d['entreprise']})",
    "opportunite.gagnee": lambda d: f"Vente gagnée : {d['titre']}, {d['client_nom']}, {_montant(d['montant'])}",
    "opportunite.perdue": lambda d: f"Vente perdue : {d['titre']}, {d['client_nom']}",
}


@app.post("/evenements/crm", include_in_schema=False)
def recevoir(evenement: dict):
    """Appelé par le sidecar Dapr. Une réponse 2xx acquitte ; une erreur provoque une nouvelle livraison.

    La livraison est « au moins une fois » : la clé primaire rend le traitement idempotent.
    """
    type_ = evenement["type"]
    message = MESSAGES[type_](evenement["data"])
    with pool.connection() as cnx:
        nouvelle = cnx.execute(
            "INSERT INTO notifications (evenement_id, type, message, emis_le) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING RETURNING evenement_id",
            (evenement["id"], type_, message, evenement["time"])).fetchone()
    RECUS.labels(type_, "traite" if nouvelle else "doublon").inc()
    log.info("%s : %s", "Notification" if nouvelle else "Doublon ignoré", message)
    return {"status": "SUCCESS"}


@app.post("/evenements/echecs", include_in_schema=False)
async def recevoir_echec(requete: Request):
    """File des messages en échec (dead letter) : on garde le message pour l'analyser."""
    contenu = await requete.json()
    with pool.connection() as cnx:
        cnx.execute("INSERT INTO messages_en_echec (contenu) VALUES (%s)", (Jsonb(contenu),))
    RECUS.labels("inconnu", "echec").inc()
    log.error("Message mis de côté après plusieurs échecs : %s", contenu.get("id"))
    return {"status": "SUCCESS"}


@app.get("/api/v1/notifications")
def lister(reponse: Response, page: int = Query(0, ge=0), size: int = Query(20, ge=1, le=100)):
    with pool.connection() as cnx:
        total = cnx.execute("SELECT count(*) AS n FROM notifications").fetchone()["n"]
        lignes = cnx.execute(
            "SELECT *, round(extract(epoch FROM recu_le - emis_le) * 1000)::bigint AS delai_ms "
            "FROM notifications ORDER BY recu_le DESC, evenement_id LIMIT %s OFFSET %s", (size, page * size)).fetchall()
    reponse.headers["X-Total-Count"] = str(total)
    return lignes


@app.get("/api/v1/messages-en-echec")
def lister_echecs():
    with pool.connection() as cnx:
        return cnx.execute("SELECT * FROM messages_en_echec ORDER BY id DESC LIMIT 100").fetchall()
