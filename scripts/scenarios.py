"""Vérifie le CRM déployé, y compris quand un service ou le broker est arrêté.

    python scripts/scenarios.py
"""

import json
import time
import uuid

from outils import (attendre, creation_possible, gagner, http, kubectl, notifications, nouveau_client, nouvelle_vente,
                    python_dans, replicas)

resultats = []


def verifier(libelle, obtenu, attendu=True):
    ok = obtenu == attendu
    resultats.append(ok)
    print(f"  [{'OK' if ok else 'ÉCHEC'}] {libelle}" + ("" if ok else f" : obtenu {obtenu!r}, attendu {attendu!r}"))


def publier(evenement) -> None:
    """Publie un événement directement par le sidecar du service ventes."""
    python_dans("ventes-service", f"""
import httpx, json
e = json.loads({json.dumps(json.dumps(evenement))})
httpx.post("http://localhost:3500/v1.0/publish/crm-pubsub/" + e["type"], json=e,
           headers={{"Content-Type": "application/cloudevents+json"}}).raise_for_status()""")


marque = uuid.uuid4().hex[:6]

print("\n1. Parcours normal : client, opportunité, vente gagnée, notification")
client = nouveau_client(f"Client {marque}")
vente = nouvelle_vente(client, f"Contrat {marque}", 12500.5)
r = gagner(vente)
verifier("vente gagnée", (r.code, r.json["statut"]), (200, "GAGNEE"))
# Deux services émetteurs : leurs événements peuvent arriver dans n'importe quel ordre.
attendre(lambda: notifications(f"Contrat {marque}") and notifications(f"Client {marque} ("), 20)
verifier("notification reçue", len(notifications(f"Contrat {marque}")), 1)
verifier("nouveau client notifié", len(notifications(f"Client {marque} (")), 1)

print("\n2. Règles et sécurité de l'API")
verifier("sans mot de passe : 401", http("GET", "clients", acces=None).code, 401)
verifier("client inconnu : 422", http("POST", "opportunites", {"client_id": str(uuid.uuid4()), "titre": "x", "montant": 1}).code, 422)
verifier("statut final définitif : 409", http("POST", f"opportunites/{vente}/avancement", {"statut": "PERDUE"}).code, 409)
verifier("montant négatif : 422", http("POST", "opportunites", {"client_id": client, "titre": "x", "montant": -1}).code, 422)

print("\n3. Sécurité entre services")
verifier("notifications ne peut pas appeler clients par Dapr : 403", python_dans("notifications-service", f"""
import httpx
print(httpx.get("http://localhost:3500/v1.0/invoke/clients-service/method/api/v1/clients/{client}", timeout=20).status_code)"""), "403")
verifier("appel direct sans Dapr bloqué par le réseau", python_dans("ventes-service", """
import httpx
try:
    print(httpx.get("http://clients-service/api/v1/clients", timeout=3).status_code)
except httpx.HTTPError:
    print("bloqué")"""), "bloqué")

print("\n4. Messages reçus plusieurs fois ou illisibles")
evenement = {"specversion": "1.0", "id": f"doublon-{marque}", "source": "test", "type": "opportunite.perdue",
             "time": "2026-01-01T00:00:00Z", "datacontenttype": "application/json",
             "data": {"titre": f"Doublon {marque}", "client_nom": "Test"}}
for _ in range(3):
    publier(evenement)
publier(evenement | {"id": f"illisible-{marque}", "data": {}})
attendre(lambda: any(e["contenu"].get("id") == f"illisible-{marque}" for e in http("GET", "messages-en-echec").json), 60)
attendre(lambda: notifications(f"Doublon {marque}"), 20)
time.sleep(1)  # laisse arriver un éventuel doublon
verifier("message illisible mis de côté après les nouveaux essais", True)
verifier("événement publié 3 fois : une seule notification", len(notifications(f"Doublon {marque}")), 1)

print("\n5. Lien synchrone : service clients arrêté")
replicas("deploy/clients-service", 0)
r = http("POST", "opportunites", {"client_id": client, "titre": "Pendant la panne", "montant": 1})
verifier("créer une opportunité est impossible : 503", r.code, 503)
verifier("le client sait quand réessayer (Retry-After)", r.entetes.get("Retry-After"), "10")
verifier("consulter les opportunités reste possible : 200", http("GET", "opportunites").code, 200)
kubectl("scale", "deploy/clients-service", "--replicas=2")

print("\n6. Lien asynchrone : service notifications arrêté")
attendre(lambda: creation_possible(client), 90)
verifier("le service clients revenu, la création fonctionne de nouveau", True)
ventes = [nouvelle_vente(client, f"Async {marque} {i}") for i in range(3)]
replicas("deploy/notifications-service", 0)
verifier("les ventes sont enregistrées quand même", [gagner(v).code for v in ventes], [200] * 3)
replicas("deploy/notifications-service", 2)
attendre(lambda: len(notifications(f"Async {marque}")) == 3, 60)
verifier("au retour, les 3 notifications arrivent", True)

print("\n7. Broker Redis arrêté : l'outbox garde les événements")
vente = nouvelle_vente(client, f"Outbox {marque}")
replicas("statefulset/redis", 0)
verifier("la vente est enregistrée : 200", gagner(vente).code, 200)
time.sleep(2)
verifier("la notification n'est pas encore arrivée", notifications(f"Outbox {marque}"), [])
replicas("statefulset/redis", 1)
attendre(lambda: notifications(f"Outbox {marque}"), 90)
verifier("Redis revenu, la notification arrive une seule fois", len(notifications(f"Outbox {marque}")), 1)

print(f"\nRésultat : {sum(resultats)} vérifications réussies, {resultats.count(False)} échec(s)")
raise SystemExit(not all(resultats))
