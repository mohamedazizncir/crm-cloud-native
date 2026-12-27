"""Fonctions partagées par scenarios.py et mesures.py. Bibliothèque standard uniquement."""

import base64
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

for _ligne in (RACINE / ".env").read_text(encoding="utf-8").splitlines():
    if "=" in _ligne and not _ligne.startswith("#"):
        os.environ.setdefault(*_ligne.strip().split("=", 1))

URL = os.getenv("URL", "http://127.0.0.1:8090")
ACCES = "Basic " + base64.b64encode(f"{os.environ['CRM_UTILISATEUR']}:{os.environ['CRM_MOT_DE_PASSE']}".encode()).decode()


class Reponse:
    def __init__(self, code, corps, ms, entetes=None):
        self.code, self.ms, self.entetes = code, ms, entetes or {}
        try:
            self.json = json.loads(corps)
        except ValueError:
            self.json = None


def http(methode, chemin, corps=None, delai=20, acces=ACCES) -> Reponse:
    """Code 0 : pas de réponse (connexion refusée ou délai dépassé)."""
    requete = urllib.request.Request(URL + "/api/v1/" + chemin, method=methode,
                                     data=None if corps is None else json.dumps(corps).encode(),
                                     headers={"Content-Type": "application/json", **({"Authorization": acces} if acces else {})})
    debut = time.perf_counter()
    try:
        with urllib.request.urlopen(requete, timeout=delai) as r:
            code, texte, entetes = r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        code, texte, entetes = e.code, e.read(), e.headers
    except OSError:
        code, texte, entetes = 0, b"", None
    return Reponse(code, texte, (time.perf_counter() - debut) * 1000, entetes)


def kubectl(*args, entree=None, verifier=True) -> str:
    r = subprocess.run(["kubectl", "--context", "k3d-crm", "-n", "crm", *args], input=entree,
                       capture_output=True, text=True, encoding="utf-8")
    if verifier and r.returncode:
        raise RuntimeError(f"kubectl {' '.join(args)} : {r.stderr.strip()}")
    return r.stdout.strip() if r.returncode == 0 else r.stderr.strip()


def python_dans(deploiement, code) -> str:
    """Exécute du Python dans un pod du service, à côté de son sidecar Dapr."""
    return kubectl("exec", "-i", f"deploy/{deploiement}", "-c", "app", "--", "python", "-", entree=code)


def attendre(condition, delai=90, pas=0.25):
    """Attend que condition() soit vraie. Renvoie la durée en secondes."""
    debut = time.monotonic()
    while not condition():
        if time.monotonic() - debut > delai:
            raise TimeoutError("Condition non atteinte à temps")
        time.sleep(pas)
    return time.monotonic() - debut


def replicas(objet, nombre):
    """Règle le nombre de réplicas et attend que l'état réel corresponde."""
    kubectl("scale", objet, f"--replicas={nombre}")
    if nombre:
        kubectl("rollout", "status", objet, "--timeout=120s")
    else:
        app = objet.split("/")[1]
        attendre(lambda: not kubectl("get", "pods", "-l", f"app={app}", "-o", "name"))


def nouveau_client(nom="Client de test") -> str:
    r = http("POST", "clients", {"nom": nom, "entreprise": "Démo", "email": f"{uuid.uuid4().hex[:12]}@demo.tn"})
    assert r.code == 201, (r.code, r.json)
    return r.json["id"]


def nouvelle_vente(client_id, titre, montant=1000) -> str:
    """Crée une opportunité et l'amène à l'étape PROPOSITION."""
    r = http("POST", "opportunites", {"client_id": client_id, "titre": titre, "montant": montant})
    assert r.code == 201, (r.code, r.json)
    for s in ("QUALIFIEE", "PROPOSITION"):
        assert http("POST", f"opportunites/{r.json['id']}/avancement", {"statut": s}).code == 200
    return r.json["id"]


def gagner(vente) -> Reponse:
    return http("POST", f"opportunites/{vente}/avancement", {"statut": "GAGNEE"})


def creation_possible(client_id) -> bool:
    """Vrai si 6 créations de suite réussissent.

    Chaque réplica du service ventes a son propre disjoncteur : une seule réussite ne dit rien des autres.
    """
    return all(http("POST", "opportunites", {"client_id": client_id, "titre": "Vérification", "montant": 1}).code == 201
               for _ in range(6))


def notifications(texte) -> list:
    r = http("GET", "notifications?size=100")
    if r.code == 500:
        raise RuntimeError(f"Le service notifications a répondu 500 : {r.json}")
    return [n for n in r.json if texte in n["message"]] if r.code == 200 else []


class Sonde(threading.Thread):
    """Interroge une URL 10 fois par seconde et note chaque réponse, comme un utilisateur permanent."""

    def __init__(self, chemin, corps=None):
        super().__init__(daemon=True)
        self.requete = ("GET", chemin) if corps is None else ("POST", chemin, corps)
        self.releves, self._fin = [], threading.Event()

    def _mesurer(self):
        t = time.monotonic()
        self.releves.append((t, http(*self.requete, delai=1).code in (200, 201)))

    def run(self):
        while not self._fin.wait(0.1):
            # Un fil par requête : une requête lente ne retarde pas les suivantes.
            threading.Thread(target=self._mesurer, daemon=True).start()

    def arreter(self):
        self._fin.set()
        time.sleep(1.2)
        self.releves.sort()
        return self

    @property
    def echecs(self):
        return sum(not ok for _, ok in self.releves)

    def interruption(self, debut, fin) -> float:
        """Durée totale d'indisponibilité : chaque coupure va du premier échec au premier succès suivant."""
        total, depuis = 0.0, None
        for t, ok in self.releves:
            if not debut <= t <= fin:
                continue
            if not ok and depuis is None:
                depuis = t
            elif ok and depuis is not None:
                total, depuis = total + t - depuis, None
        return total + (fin - depuis if depuis is not None else 0)
