# Installation

[← Retour au README](../README.md)

## 1. Prérequis

| Outil | Version testée | Rôle |
|---|---|---|
| Docker Desktop (ou Docker Engine) | 29 | construire les images, héberger le cluster |
| kubectl | fourni par Docker Desktop | piloter Kubernetes |
| [k3d](https://k3d.io) | 5.9 | créer un cluster k3s dans Docker |
| [Helm](https://helm.sh) | 4 | installer Dapr |
| Python | 3.13 ou plus | scénarios et mesures (bibliothèque standard seulement) |
| Bash | Git Bash sous Windows | scripts `.sh` |

Prévoir environ **6 Go de disque** et **4 Go de mémoire libres** pour Docker. Ports locaux utilisés : 6550 et 8090 à 8093.

Sous Windows :

```powershell
winget install k3d.k3d Helm.Helm
```

Ouvrir ensuite un nouveau terminal, pour que `k3d` et `helm` soient trouvés.

## 2. Déployer

```bash
git clone https://github.com/mohamedazizncir/crm-cloud-native.git
cd crm-cloud-native
cp .env.example .env
bash scripts/creer-cluster.sh    # cluster k3s et Dapr
bash scripts/deployer.sh         # images, secrets, CRM, supervision
python scripts/demo.py           # données d'exemple (facultatif)
```

Le premier lancement télécharge les images : comptez plusieurs minutes selon la connexion.
Les deux premiers scripts peuvent être relancés sans risque.

| Adresse | Contenu | Accès |
|---|---|---|
| <http://localhost:8090> | CRM | `commercial` / `commercial-demo` |
| <http://localhost:8091> | Grafana, tableau « CRM cloud native » | `admin` / `grafana-demo` |
| <http://localhost:8092> | Prometheus et ses alertes | libre |
| <http://localhost:8093> | Jaeger, traces des échanges | libre |

Ces adresses ne sont ouvertes que sur la machine locale. Les mots de passe se changent dans `.env`.

## 3. Vérifier

```bash
python scripts/scenarios.py      # 20 vérifications, pannes comprises, environ 1 minute
bash scripts/tester.sh           # 22 tests des services (pip install -r services/requirements-dev.txt)
```

## 4. Arrêter et supprimer

```bash
k3d cluster stop crm             # arrêt, données conservées
k3d cluster start crm            # reprise
bash scripts/supprimer.sh        # suppression du cluster et des données
```

## Dépannage

| Symptôme | Cause et solution |
|---|---|
| `k3d: command not found` | terminal ouvert avant l'installation : en ouvrir un autre |
| Un port est déjà utilisé | modifier la partie gauche des ports dans `scripts/creer-cluster.sh`, supprimer puis recréer le cluster |
| Pods en `CrashLoopBackOff` au premier démarrage | normal un court moment : le sidecar Dapr s'arrête tant que Redis n'est pas prêt |
| Pods bloqués en `ContainerCreating` | image en cours de téléchargement : `kubectl --context k3d-crm -n crm describe pod <nom>` |
| Pods `Evicted` ou disque plein | libérer de l'espace : Docker a besoin d'environ 6 Go |
| Réponse 503 pendant quelques secondes après une panne | un disjoncteur Dapr est encore ouvert : il se referme après 10 s |
