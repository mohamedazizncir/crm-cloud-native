"""Publication fiable d'événements : patron « transactional outbox ».

L'événement est enregistré dans la même transaction que la donnée métier. Une tâche de fond le
publie ensuite par le sidecar Dapr. Si le broker est en panne, l'événement attend dans la base.
"""

import os
import threading
import uuid

import httpx
from prometheus_client import Counter, Gauge
from psycopg.types.json import Jsonb

from .base import pool
from .journal import log, trace_id, traceparent

DAPR = f"http://localhost:{os.getenv('DAPR_HTTP_PORT', '3500')}"
PUBSUB = "crm-pubsub"
INTERVALLE_S = 0.5

PUBLIES = Counter("crm_evenements_publies_total", "Événements remis au broker", ["sujet"])
EN_ATTENTE = Gauge("crm_outbox_en_attente", "Événements enregistrés mais pas encore publiés")

dapr = httpx.Client(base_url=DAPR, timeout=10)


def enregistrer(cnx, sujet: str, donnees: dict) -> str:
    """À appeler dans la transaction métier."""
    identifiant = str(uuid.uuid4())
    cnx.execute(
        "INSERT INTO outbox (id, sujet, donnees, traceparent) VALUES (%s, %s, %s, %s)",
        (identifiant, sujet, Jsonb(donnees), traceparent.get() or None),
    )
    return identifiant


def publier_lot(taille: int = 20) -> int:
    """Publie les événements en attente. SKIP LOCKED : deux réplicas ne prennent pas les mêmes lignes."""
    with pool.connection() as cnx:
        lignes = cnx.execute(
            "SELECT * FROM outbox WHERE publie_le IS NULL ORDER BY cree_le LIMIT %s FOR UPDATE SKIP LOCKED",
            (taille,),
        ).fetchall()
        for ligne in lignes:
            traceparent.set(ligne["traceparent"] or "")
            entetes = {"Content-Type": "application/cloudevents+json"}
            if ligne["traceparent"]:
                entetes["traceparent"] = ligne["traceparent"]
            # L'identifiant de l'outbox devient celui du CloudEvent : le consommateur détecte les doublons.
            evenement = {
                "specversion": "1.0",
                "id": str(ligne["id"]),
                "type": ligne["sujet"],
                "source": os.getenv("SERVICE_NOM", "local"),
                "time": ligne["cree_le"].isoformat(),
                "datacontenttype": "application/json",
                "data": ligne["donnees"],
            }
            dapr.post(f"/v1.0/publish/{PUBSUB}/{ligne['sujet']}", json=evenement, headers=entetes).raise_for_status()
            cnx.execute("UPDATE outbox SET publie_le = now() WHERE id = %s", (ligne["id"],))
            PUBLIES.labels(ligne["sujet"]).inc()
            log.info("Événement %s publié (%s)", ligne["sujet"], ligne["id"])
        EN_ATTENTE.set(cnx.execute("SELECT count(*) AS n FROM outbox WHERE publie_le IS NULL").fetchone()["n"])
    return len(lignes)


class Publieur(threading.Thread):
    def __init__(self):
        super().__init__(name="outbox", daemon=True)
        self._fin = threading.Event()

    def run(self) -> None:
        attente = INTERVALLE_S
        while not self._fin.wait(attente):
            try:
                publier_lot()
                attente = INTERVALLE_S
            except Exception as e:
                # Nouvel essai de plus en plus espacé, sans perdre l'événement.
                attente = min(attente * 2, 10)
                log.warning("Publication impossible, nouvel essai dans %.0f s : %s", attente, e)

    def arreter(self) -> None:
        self._fin.set()
        self.join(timeout=5)


__all__ = ["enregistrer", "publier_lot", "Publieur", "dapr", "trace_id"]
