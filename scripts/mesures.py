"""Mesure le comportement du CRM en exploitation. Les résultats sont écrits dans docs/mesures/.

    python scripts/mesures.py echanges      # liens synchrones et asynchrones, normal, lent, en panne
    python scripts/mesures.py pannes        # MTTF, MTBF, MTTR avec 1 puis 2 réplicas
    python scripts/mesures.py mise-a-jour   # nouvelle version, version défectueuse, retour arrière
    python scripts/mesures.py charge        # réplicas automatiques et capacité de la machine
"""

import json
import statistics
import subprocess
import sys
import threading
import time

from outils import (RACINE, Sonde, attendre, creation_possible, gagner, http, kubectl, notifications, nouveau_client,
                    nouvelle_vente, replicas)


def enregistrer(nom, donnees):
    fichier = RACINE / "docs" / "mesures" / f"{nom}.json"
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text(json.dumps(donnees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(donnees, ensure_ascii=False, indent=2))


def resume(durees):
    return {"mediane_ms": round(statistics.median(durees)), "max_ms": round(max(durees)), "n": len(durees)}


def echanges():
    """Même panne, deux types de liens : que voit l'utilisateur ?"""
    client = nouveau_client("Client mesures")
    creer = lambda: http("POST", "opportunites", {"client_id": client, "titre": "Mesure", "montant": 1})
    sortie = {}

    def synchrone(nom, n):
        r = [creer() for _ in range(n)]
        sortie[nom] = {"codes": sorted({x.code for x in r}), **resume([x.ms for x in r]),
                       "details_ms": [round(x.ms) for x in r]}

    def asynchrone(nom, ventes):
        r = [gagner(v) for v in ventes]
        sortie[nom] = {"codes": sorted({x.code for x in r}), **resume([x.ms for x in r])}

    lot = lambda nom, n: [nouvelle_vente(client, f"{nom} {time.time():.0f} {i}") for i in range(n)]
    creation_possible(client)
    ventes_normal, ventes_panne = lot("Normal", 20), lot("Panne", 20)

    synchrone("synchrone_normal", 20)
    asynchrone("asynchrone_normal", ventes_normal)
    time.sleep(2)
    delais = [n["delai_ms"] for n in notifications("Normal ")][:20]
    sortie["delai_de_notification_normal"] = resume(delais)

    replicas("deploy/notifications-service", 0)
    asynchrone("asynchrone_consommateur_arrete", ventes_panne)
    kubectl("scale", "deploy/notifications-service", "--replicas=2")
    prefixe = "Panne "
    attendu = {f"{http('GET', f'opportunites/{v}').json['titre']}," for v in ventes_panne}
    sortie["rattrapage_apres_redemarrage_s"] = round(attendre(
        lambda: sum(any(t in n["message"] for t in attendu) for n in notifications(prefixe)) == len(attendu), 60), 1)

    replicas("deploy/clients-service", 0)
    synchrone("synchrone_fournisseur_arrete", 16)
    kubectl("scale", "deploy/clients-service", "--replicas=2")
    attendre(lambda: creation_possible(client), 60)  # les disjoncteurs sont refermés
    kubectl("set", "env", "deploy/clients-service", "LATENCE_MS=5000")
    kubectl("rollout", "status", "deploy/clients-service", "--timeout=120s")
    time.sleep(15)  # les anciens pods, rapides, sont partis
    synchrone("synchrone_fournisseur_lent_5s", 16)
    kubectl("set", "env", "deploy/clients-service", "LATENCE_MS-")
    kubectl("rollout", "status", "deploy/clients-service", "--timeout=120s")
    attendre(lambda: creation_possible(client), 60)
    enregistrer("echanges", sortie)


def pannes(nombre=5, repos=5):
    """Tue brutalement un pod du service ventes, plusieurs fois, sous des requêtes permanentes."""
    sortie = {"pannes_par_essai": nombre, "requetes_par_seconde": 10}
    for n in (1, 2):
        replicas("deploy/ventes-service", n)
        time.sleep(6)
        sonde = Sonde("statistiques")
        sonde.start()
        debut, coupures, retablissements = time.monotonic(), [], []
        time.sleep(repos)
        for _ in range(nombre):
            pod = kubectl("get", "pods", "-l", "app=ventes-service", "--field-selector=status.phase=Running", "-o", "name").splitlines()[0]
            t = time.monotonic()
            kubectl("delete", pod, "--grace-period=0", "--force")
            attendre(lambda: kubectl("get", "deploy", "ventes-service", "-o", "jsonpath={.status.readyReplicas}") != str(n), 5)
            attendre(lambda: kubectl("get", "deploy", "ventes-service", "-o", "jsonpath={.status.readyReplicas}") == str(n), 60)
            retablissements.append(time.monotonic() - t)
            time.sleep(repos)
            coupures.append((t, time.monotonic()))
        total = time.monotonic() - debut
        sonde.arreter()
        durees = [sonde.interruption(a, b) for a, b in coupures]
        mttr = sum(durees) / nombre
        mtbf = total / nombre
        sortie[f"{n}_replica"] = {
            "duree_essai_s": round(total, 1),
            "requetes": len(sonde.releves), "requetes_en_echec": sonde.echecs,
            "interruptions_s": [round(d, 2) for d in durees],
            "MTTR_s": round(mttr, 2), "MTTF_s": round(mtbf - mttr, 2), "MTBF_s": round(mtbf, 2),
            "disponibilite_pendant_essai": round((mtbf - mttr) / mtbf, 4),
            "retour_a_tous_les_replicas_s": round(statistics.mean(retablissements), 1),
        }
    enregistrer("pannes", sortie)


def _version():
    return http("GET", "opportunites?size=1").entetes.get("X-Version")


def mise_a_jour():
    """Le dépôt ne contient qu'une version : l'image 1.1.0 est la même, avec un autre numéro."""
    image = "crm/ventes-service:1.1.0"
    subprocess.run(["docker", "build", "-q", "--build-arg", "SERVICE=ventes", "--build-arg", "VERSION=1.1.0",
                    "-t", image, str(RACINE / "services")], check=True, capture_output=True)
    subprocess.run(["k3d", "image", "import", "-c", "crm", image], check=True, capture_output=True)
    sortie = {}

    def etape(nom, action, sonde=None):
        sonde = sonde or Sonde("statistiques")
        sonde.start()
        time.sleep(1)
        t = time.monotonic()
        action()
        duree = time.monotonic() - t
        time.sleep(15)  # couvre l'arrêt des anciens pods
        sonde.arreter()
        sortie[nom] = {"duree_s": round(duree, 1), "requetes": len(sonde.releves), "requetes_en_echec": sonde.echecs,
                       "version_servie": _version()}

    def changer(img):
        kubectl("set", "image", "deploy/ventes-service", f"app={img}")

    def suivre():
        kubectl("rollout", "status", "deploy/ventes-service", "--timeout=120s")

    def defectueuse():
        changer("crm/ventes-service:9.9.9")  # image inexistante
        time.sleep(15)

    sortie["version_initiale"] = _version()
    etape("passage_a_1.1.0", lambda: (changer(image), suivre()))
    etape("version_defectueuse", defectueuse)
    sortie["version_defectueuse"]["pods"] = kubectl("get", "pods", "-l", "app=ventes-service", "--no-headers").splitlines()
    etape("retour_arriere", lambda: (kubectl("rollout", "undo", "deploy/ventes-service"), suivre()))
    changer("crm/ventes-service:1.0.0")
    suivre()

    # Cas plus exigeant : on remplace les pods du service clients pendant que ventes l'appelle.
    client = nouveau_client("Client mise à jour")
    attendre(lambda: creation_possible(client), 60)
    etape("remplacement_du_service_appele", lambda: (
        kubectl("rollout", "restart", "deploy/clients-service"),
        kubectl("rollout", "status", "deploy/clients-service", "--timeout=120s")),
        Sonde("opportunites", {"client_id": client, "titre": "Pendant la mise à jour", "montant": 1}))
    enregistrer("mise-a-jour", sortie)


def charge(duree=60, fils=12):
    """Charge le service clients, observe l'ajout de réplicas, puis cherche la limite de la machine."""
    lire = lambda chemin: kubectl("get", "deploy", "clients-service", "-o", f"jsonpath={{{chemin}}}") or "0"
    attendre(lambda: lire(".status.readyReplicas") == "2", 120, 2)
    fin, codes, historique = time.monotonic() + duree, [], []

    def client():
        while time.monotonic() < fin:
            codes.append(http("GET", "clients?size=100", delai=5).code)

    debut = time.monotonic()
    travailleurs = [threading.Thread(target=client) for _ in range(fils)]
    for f in travailleurs:
        f.start()
    while time.monotonic() < fin:
        etat = (int(lire(".spec.replicas")), int(lire(".status.readyReplicas")))
        if not historique or historique[-1][1:] != etat:
            historique.append((round(time.monotonic() - debut), *etat))
        time.sleep(1)
    for f in travailleurs:
        f.join()
    sortie = {"duree_s": duree, "requetes": len(codes), "requetes_par_seconde": round(len(codes) / duree),
              "codes": {str(c): codes.count(c) for c in sorted(set(codes))},
              "replicas": [{"t_s": t, "demandes": d, "prets": p} for t, d, p in historique]}

    # Capacité : on demande 30 réplicas du service ventes, le quota limite ce qui est créé.
    kubectl("scale", "deploy/ventes-service", "--replicas=30")
    attendre(lambda: "exceeded quota" in kubectl("get", "deploy", "ventes-service", "-o", "jsonpath={.status.conditions[*].message}"), 30)
    sortie["capacite"] = {
        "demandes": 30,
        "crees": int(kubectl("get", "deploy", "ventes-service", "-o", "jsonpath={.status.replicas}")),
        "quota": json.loads(kubectl("get", "resourcequota", "capacite-crm", "-o", "jsonpath={.status}")),
        "refus": [m for m in kubectl("get", "deploy", "ventes-service", "-o",
                                     "jsonpath={range .status.conditions[*]}{.message}{'\\n'}{end}").splitlines() if "quota" in m][0]}
    sortie["capacite"]["service_disponible_pendant_ce_temps"] = http("GET", "statistiques").code == 200
    replicas("deploy/ventes-service", 2)
    enregistrer("charge", sortie)


if __name__ == "__main__":
    actions = {"echanges": echanges, "pannes": pannes, "mise-a-jour": mise_a_jour, "charge": charge}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        raise SystemExit(__doc__)
    actions[sys.argv[1]]()
