"""Ajoute des données d'exemple fictives par l'API.

    python scripts/demo.py
"""

import random
import uuid

from outils import http

random.seed(7)
CLIENTS = [("Sonia Trabelsi", "Atlas Logistique"), ("Karim Jaziri", "Carthage Énergie"), ("Leïla Mansour", "Médina Santé"),
           ("Nadia Ferjani", "Sahel Agro"), ("Omar Belhadj", "Jasmin Hôtels"), ("Inès Gharbi", "Olivier Textile")]
TITRES = ["Migration cloud", "Audit de sécurité", "Support annuel", "Formation Kubernetes", "Refonte du site", "Tableau de bord",
          "Application mobile", "Sauvegarde externalisée", "Intégration ERP", "Étude d'architecture", "Supervision", "Hébergement"]
PARCOURS = [[], ["QUALIFIEE"], ["QUALIFIEE", "PROPOSITION"], ["QUALIFIEE", "PROPOSITION", "GAGNEE"], ["QUALIFIEE", "PERDUE"]]


def creer(chemin, corps):
    r = http("POST", chemin, corps)
    if r.code not in (200, 201):
        raise SystemExit(f"{chemin} : {r.code} {r.json}")
    return r.json["id"]


ids = [creer("clients", {"nom": nom, "entreprise": e, "email": f"contact.{uuid.uuid4().hex[:6]}@exemple.tn"}) for nom, e in CLIENTS]
for i, titre in enumerate(TITRES):
    vente = creer("opportunites", {"client_id": ids[i % len(ids)], "titre": titre, "montant": random.randrange(20, 600) * 100})
    for statut in PARCOURS[i % len(PARCOURS)]:
        creer(f"opportunites/{vente}/avancement", {"statut": statut})
print(f"{len(CLIENTS)} clients et {len(TITRES)} opportunités ajoutés.")
