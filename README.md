# CRM cloud native : microservices, Docker, Kubernetes et Dapr

[![CI](https://github.com/mohamedazizncir/crm-cloud-native/actions/workflows/ci.yml/badge.svg)](https://github.com/mohamedazizncir/crm-cloud-native/actions/workflows/ci.yml)

Un petit CRM en trois microservices, déployé et administré sur Kubernetes. Les services communiquent par
[Dapr](https://dapr.io), avec un lien **synchrone** et des liens **asynchrones** dont le comportement en panne est mesuré.

**Auteur** : Mohamed Aziz Ncir

![Application CRM](docs/images/crm.png)

## Documentation

| Document | Contenu |
|---|---|
| [**Rapport**](docs/rapport.md) ([PDF](livrable/Rapport_CRM_Cloud_Native.pdf)) | architecture, communication, exploitation, fiabilité, problèmes rencontrés |
| [**Démonstration**](docs/demonstration.md) ([vidéo](docs/demonstration.mp4)) | les pannes en 1 min 18, et le déroulé pour une présentation en direct |
| [Installation](docs/installation.md) | prérequis, déploiement, vérification, dépannage |
| [Guide d'exploitation](docs/exploitation.md) | démarrer, mettre à jour, réplicas, sauvegardes, alertes, sécurité |
| [API](docs/api.md) | routes, codes HTTP, exemples |
| [Mesures](docs/mesures) | résultats bruts des essais |

## Architecture

```mermaid
flowchart LR
    U([Navigateur]) --> F[front]
    F --> C[clients-service] & V[ventes-service] & N[notifications-service]
    V == "synchrone, par Dapr" ==> C
    C & V -. "événements" .-> R[(Redis)] -. "événements" .-> N
    C --> D1[(clients_db)]
    V --> D2[(ventes_db)]
    N --> D3[(notifications_db)]
```

| Service | Rôle | Communication |
|---|---|---|
| clients-service | référentiel des clients | publie `client.cree` |
| ventes-service | opportunités et étapes de vente | appelle clients-service ; publie `opportunite.gagnee` et `opportunite.perdue` |
| notifications-service | historique des notifications | reçoit les événements |
| front | pages web, mot de passe, relais vers les API | |

## Lancer

Prérequis : Docker, kubectl, k3d, Helm, Python 3.13 et Bash (Git Bash sous Windows), avec 6 Go de disque libres.
Détails : [installation](docs/installation.md).

```bash
cp .env.example .env
bash scripts/creer-cluster.sh    # cluster k3s local et Dapr
bash scripts/deployer.sh         # images, CRM et supervision
python scripts/demo.py           # données d'exemple
```

| Adresse | Contenu | Accès |
|---|---|---|
| <http://localhost:8090> | CRM | `commercial` / `commercial-demo` |
| <http://localhost:8091> | Grafana | `admin` / `grafana-demo` |
| <http://localhost:8092> | Prometheus | libre |
| <http://localhost:8093> | Jaeger | libre |

## Vérifier et mesurer

```bash
bash scripts/tester.sh                 # 22 tests des services
python scripts/scenarios.py            # 20 vérifications sur le cluster, pannes comprises
python scripts/mesures.py echanges     # synchrone et asynchrone : normal, lent, en panne
python scripts/mesures.py pannes       # MTTF, MTBF, MTTR avec 1 et 2 réplicas
python scripts/mesures.py mise-a-jour  # nouvelle version, version défectueuse, retour arrière
python scripts/mesures.py charge       # réplicas automatiques et capacité de la machine
```

## Résultats principaux

| Essai | Résultat |
|---|---|
| Service clients arrêté (lien synchrone) | création d'opportunité refusée (503), consultation possible |
| Service notifications arrêté (lien asynchrone) | ventes enregistrées, notifications rattrapées en 4,6 s |
| Pod tué, 1 réplica | 1,7 s d'interruption en moyenne |
| Pod tué, 2 réplicas | aucun échec sur 413 requêtes |
| Remplacement d'un service appelé par un autre | 345 échecs sur 413 avant correction, 1 sur 618 après |

Méthode, limites et explications : [rapport](docs/rapport.md).

## Structure du dépôt

```
services/     trois services Python, socle technique commun, tests
front/        page web et configuration nginx
k8s/          base, dapr, services, supervision
scripts/      cluster, déploiement, scénarios, mesures, sauvegarde
docs/         documentation, captures, mesures
livrable/     rapport en PDF
```

## Limites connues

Cluster à un seul nœud, une seule instance de PostgreSQL et de Redis, un seul compte en HTTP, alertes non envoyées.
Ce sont des choix de démonstration, expliqués dans le [rapport](docs/rapport.md#9-limites-et-suites).
