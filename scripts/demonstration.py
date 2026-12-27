"""Démonstration guidée du CRM, à lancer devant un public (environ 5 minutes).

    python scripts/demonstration.py          # attend la touche Entrée entre les étapes
    python scripts/demonstration.py --auto   # enchaîne sans attendre, pour vérifier que tout marche

Ouvrir d'abord http://localhost:8090 à côté du terminal.
"""

import sys
import time

from outils import Sonde, attendre, gagner, http, kubectl, notifications, nouveau_client, nouvelle_vente

AUTO = "--auto" in sys.argv
marque = time.strftime("%H%M%S")


def etape(titre, *a_dire):
    print(f"\n\033[1;36m=== {titre} ===\033[0m")
    for phrase in a_dire:
        print(f"  {phrase}")
    if not AUTO:
        input("  \033[2m[Entrée pour lancer]\033[0m ")


def montrer(texte):
    print(f"  \033[32m→\033[0m {texte}")


def commande(*args):
    print(f"  \033[33m$ kubectl {' '.join(args)}\033[0m")
    kubectl(*args)


def arreter(service):
    commande("scale", f"deploy/{service}", "--replicas=0")
    attendre(lambda: not kubectl("get", "pods", "-l", f"app={service}", "-o", "name"))
    montrer(f"{service} est arrêté")


def demarrer(service):
    commande("scale", f"deploy/{service}", "--replicas=2")
    kubectl("rollout", "status", f"deploy/{service}", "--timeout=120s")


def demonstration():
    etape("1. Le parcours normal",
          "Un client est créé, puis une vente avance jusqu'à « Gagnée ».",
          "La notification arrive par événement : le service ventes ne connaît pas le service notifications.")
    client = nouveau_client(f"Client démo {marque}")
    gagner(nouvelle_vente(client, f"Contrat A {marque}", 12000))
    attendre(lambda: notifications(f"Contrat A {marque}"), 20)
    montrer(notifications(f"Contrat A {marque}")[0]["message"])
    montrer("Actualiser la page : la vente est dans « Gagnée »")

    vente = nouvelle_vente(client, f"Contrat B {marque}", 8000)
    etape("2. Lien asynchrone : le service notifications tombe",
          "Question à poser : la vente sera-t-elle perdue ?")
    arreter("notifications-service")
    r = gagner(vente)
    montrer(f"Vente gagnée quand même : code {r.code} en {r.ms:.0f} ms")
    montrer("L'événement attend dans Redis")
    demarrer("notifications-service")
    attendre(lambda: notifications(f"Contrat B {marque}"), 60)
    montrer("Service revenu, notification reçue : " + notifications(f"Contrat B {marque}")[0]["message"])

    etape("3. Lien synchrone : le service clients tombe",
          "Pour créer une opportunité, ventes doit d'abord vérifier le client : il a besoin de la réponse.")
    arreter("clients-service")
    nouvelle = {"client_id": client, "titre": f"Contrat C {marque}", "montant": 5000}
    r = http("POST", "opportunites", nouvelle)
    montrer(f"Création refusée : code {r.code}, « {r.json['detail']} »")
    montrer(f"Consulter les ventes reste possible : code {http('GET', 'opportunites').code}")
    demarrer("clients-service")
    attendre(lambda: http("POST", "opportunites", nouvelle).code == 201, 60, 1)
    montrer("Service revenu : la même création réussit")

    etape("4. Un pod est tué, avec 2 réplicas",
          "10 requêtes par seconde simulent des utilisateurs pendant la panne.")
    sonde = Sonde("statistiques")
    sonde.start()
    time.sleep(2)
    pod = kubectl("get", "pods", "-l", "app=ventes-service", "--field-selector=status.phase=Running", "-o", "name").splitlines()[0]
    commande("delete", pod, "--grace-period=0", "--force")
    time.sleep(8)
    sonde.arreter()
    montrer(f"{len(sonde.releves)} requêtes envoyées, {sonde.echecs} en échec")
    montrer("Kubernetes a recréé le pod tout seul :")
    print("\n".join("      " + l for l in kubectl("get", "pods", "-l", "app=ventes-service").splitlines()))

    etape("5. Superviser",
          "Grafana, http://localhost:8091 : les pannes de cette démonstration sont visibles sur les courbes.",
          "Jaeger, http://localhost:8093 : chercher « ventes-service » pour voir un appel traverser les deux sidecars.")
    montrer("Fin de la démonstration")


if __name__ == "__main__":
    try:
        demonstration()
    finally:
        # Même interrompue (Ctrl+C), la démonstration laisse le CRM en état de marche.
        for service in ("clients-service", "notifications-service"):
            if kubectl("get", "deploy", service, "-o", "jsonpath={.spec.replicas}") == "0":
                kubectl("scale", f"deploy/{service}", "--replicas=2")
