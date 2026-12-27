<div class="garde">

# Déploiement et administration d'un CRM cloud native

Microservices, Docker, Kubernetes et Dapr

<br>

**Mohamed Aziz Ncir**

Décembre 2026

<br>

Code source : <https://github.com/mohamedazizncir/crm-cloud-native>

</div>

## 1. Résumé

Ce projet déploie un petit CRM (gestion de la relation client) composé de microservices sur Kubernetes, puis l'administre comme un service réel : mises à jour, réplicas, sauvegardes, sécurité, supervision et pannes. L'accent est mis sur la **communication entre microservices**, assurée par Dapr.

Trois résultats, mesurés sur une machine locale :

- **Un lien synchrone propage la panne, un lien asynchrone l'absorbe.** Service clients arrêté : aucune opportunité ne peut être créée. Service notifications arrêté : toutes les ventes sont enregistrées, et les notifications arrivent 4,6 s après son redémarrage.
- **Un second réplica supprime l'interruption visible.** Après la mort brutale d'un pod, le service est coupé 1,7 s en moyenne avec un réplica. Avec deux réplicas, aucune des 413 requêtes n'échoue.
- **Une mise à jour « sans interruption » peut cacher des erreurs.** Le remplacement du service clients faisait échouer 345 appels internes sur 413. Après correction de l'arrêt des sidecars : 1 sur 618.

### Correspondance avec la demande

| Point demandé | Réponse | Section |
|---|---|---|
| CRM cloud native en microservices | trois services, une base par service, un front | 2 et 3 |
| Communication entre microservices avec Dapr | appels synchrones, événements asynchrones, comparaison mesurée | 4 |
| Démarrer et arrêter, nouvelles versions, réplicas | procédures et mesures | 5 |
| Capacité de la machine | quota, limite atteinte volontairement | 5.4 |
| Maintenance, exploitation, planification, sécurité, supervision | sauvegardes, alertes, règles réseau, tableaux de bord | 6 |
| MTTF, MTBF, MTTR | définitions et mesure sur des pannes provoquées | 7 |
| Fonctionnement du CRM et ses problèmes | parcours métier, problèmes rencontrés | 2 et 8 |

## 2. Fonctionnement du CRM

Un commercial enregistre des **clients**, ouvre des **opportunités** de vente et les fait avancer jusqu'à la vente. Chaque événement important crée une **notification**.

```mermaid
flowchart LR
    N[Nouvelle] --> Q[Qualifiée] --> P[Proposition] --> G[Gagnée]
    N & Q & P --> X[Perdue]
```

Le service ventes refuse de sauter une étape ou de modifier une vente terminée. Un client supprimé est seulement archivé, pour que ses anciennes ventes restent lisibles.

![Application CRM : opportunités par étape, clients et notifications](images/crm.png)

## 3. Architecture

```mermaid
flowchart LR
    U([Navigateur]) --> F["front (nginx)<br/>mot de passe, relais"]
    F --> V["ventes-service<br/>+ sidecar Dapr"]
    F --> C["clients-service<br/>+ sidecar Dapr"]
    F --> N["notifications-service<br/>+ sidecar Dapr"]
    V == "synchrone" ==> C
    V -. "événements" .-> R[("Redis<br/>broker")]
    C -. "événements" .-> R
    R -. "événements" .-> N
```

Chaque service a aussi sa propre base PostgreSQL :

| Service | Responsabilité | Base |
|---|---|---|
| clients-service | référentiel des clients | `clients_db` |
| ventes-service | opportunités, étapes, statistiques | `ventes_db` |
| notifications-service | historique des notifications | `notifications_db` |
| front | pages web, mot de passe, relais vers les API | aucune |

| Choix | Raison |
|---|---|
| Trois petits services en Python (FastAPI) | assez pour montrer les deux types de liens, et légers : environ 50 Mo de mémoire chacun |
| Une base et un utilisateur par service | un service ne peut pas lire les données d'un autre, il doit passer par son API |
| k3s, avec k3d | un vrai Kubernetes, qui tient dans Docker sur un ordinateur portable |
| Redis comme broker | léger ; le remplacer par RabbitMQ ou Kafka se fait dans un fichier Dapr, sans toucher au code |
| Un seul Dockerfile pour les trois services | couches partagées, images de 54 Mo compressées |

Les trois bases partagent un seul serveur PostgreSQL pour économiser la machine. C'est la principale simplification du projet (voir la section 9).

## 4. Communication entre microservices avec Dapr

### 4.1 Le principe du sidecar

Dapr place un petit programme, le **sidecar**, à côté de chaque service, dans le même pod. Le service ne parle qu'à son sidecar, sur `localhost`. Les sidecars se chargent de trouver l'autre service, de chiffrer l'échange, de réessayer et de tracer.

```mermaid
flowchart LR
    subgraph p1[Pod ventes]
        V[ventes] -->|HTTP local| D1[sidecar]
    end
    subgraph p2[Pod clients]
        D2[sidecar] -->|HTTP local| C[clients]
    end
    D1 ==>|"gRPC chiffré (mTLS)"| D2
```

Ce confort a un prix : chaque sidecar occupe de 30 à 60 Mo de mémoire, presque autant que le service lui-même.

### 4.2 Lien synchrone : vérifier un client

Pour créer une opportunité, le service ventes doit savoir si le client existe. Il **attend** la réponse.

```mermaid
sequenceDiagram
    participant U as Commercial
    participant V as ventes
    participant C as clients
    U->>V: créer une opportunité
    V->>C: lire le client (par Dapr)
    C-->>V: client trouvé
    V-->>U: 201 créée
```

Trois protections sont réglées dans `k8s/dapr/resilience.yaml` :

| Protection | Réglage | Utilité |
|---|---|---|
| Délai maximal | 2 s | ne pas attendre un service bloqué |
| Nouveaux essais | 2, à 200 ms d'intervalle | passer une erreur brève |
| Disjoncteur | ouvert 10 s après 5 échecs de suite | échouer tout de suite et laisser le service se rétablir |

### 4.3 Lien asynchrone : annoncer une vente

Quand une vente est gagnée, le service ventes publie un événement et **n'attend personne**. Il ne sait même pas qui le recevra.

```mermaid
sequenceDiagram
    participant U as Commercial
    participant V as ventes
    participant B as base ventes
    participant R as Redis
    participant N as notifications
    U->>V: vente gagnée
    V->>B: vente + événement (une transaction)
    V-->>U: 200 enregistrée
    V->>R: publier l'événement
    R->>N: livrer
    N-->>R: reçu
```

Deux règles rendent ce lien fiable :

- **Outbox.** L'événement est écrit dans la base en même temps que la vente, puis publié. Si Redis est en panne, il attend dans la base. Sans cela, une panne entre les deux écritures perdrait la notification.
- **Idempotence.** Un message peut arriver deux fois. Chaque événement a un identifiant, et le service notifications ignore ceux qu'il a déjà traités.

Un message illisible est réessayé, puis mis de côté dans une file des échecs, pour ne pas bloquer les suivants.

### 4.4 Comparaison mesurée

| Situation | Lien synchrone (créer une opportunité) | Lien asynchrone (gagner une vente) |
|---|---|---|
| Tout fonctionne | 19 ms | 14 ms, notification reçue après 116 ms |
| Service appelé **arrêté** | **échec 503**, en 424 ms puis 13 ms disjoncteur ouvert | **succès**, 16 ms ; notifications rattrapées 4,6 s après le redémarrage |
| Service appelé **lent** (5 s par réponse) | **échec 503**, jusqu'à 6,4 s, puis 19 ms disjoncteur ouvert | sans effet sur l'utilisateur |

Temps médians vus par l'utilisateur, 16 à 20 requêtes par cas. Le dernier cas asynchrone n'a pas été mesuré : il découle du fait que l'émetteur n'attend pas.

La trace ci-dessous suit une création d'opportunité à travers les deux sidecars. L'événement d'une vente gagnée garde lui aussi la même trace, de la publication à la réception.

![Trace Jaeger d'un appel synchrone entre ventes et clients](images/trace.png)

### 4.5 Problèmes propres à chaque lien

| Lien | Problème | Traitement dans le projet |
|---|---|---|
| Synchrone | la panne de l'un bloque l'autre | erreur 503 claire avec `Retry-After`, consultation toujours possible |
| Synchrone | la lenteur se propage | délai maximal et disjoncteur |
| Synchrone | les réplicas n'ont pas le même état | chaque sidecar a son propre disjoncteur : juste après une panne, une requête passe et la suivante échoue, pendant 10 s au plus |
| Asynchrone | l'information arrive avec retard | délai affiché dans l'application |
| Asynchrone | ordre non garanti entre deux services émetteurs | chaque notification est autonome, aucune ne dépend d'une autre |
| Asynchrone | messages en double | identifiant unique et idempotence |
| Asynchrone | messages illisibles | nouveaux essais, puis file des échecs et alerte |
| Asynchrone | copie qui vieillit : le nom du client est recopié dans l'opportunité | accepté ici : l'opportunité garde le nom connu à sa création |

**Règle retenue :** synchrone quand la réponse est indispensable pour continuer, asynchrone pour tout le reste.

## 5. Déploiement et exploitation sur Kubernetes

### 5.1 Démarrer et arrêter

`kubectl scale` règle le nombre de réplicas : 0 arrête un service, 2 le redémarre. Kubernetes attend que la **sonde de disponibilité** réponde avant d'envoyer du trafic. Une seconde sonde, plus simple, redémarre un service bloqué. Elle ne teste pas la base : redémarrer le service ne réparerait pas une base en panne.

### 5.2 Déployer une nouvelle version

La mise à jour est progressive : un nouveau pod doit être prêt avant l'arrêt d'un ancien. Chaque étape a été faite avec 10 requêtes par seconde.

| Étape | Durée | Requêtes | En échec |
|---|---|---|---|
| Passage du service ventes de 1.0.0 à 1.1.0 | 6,1 s | 201 | 0 |
| Version défectueuse (image introuvable) | bloquée, observée 15 s | 280 | 0 |
| Retour arrière | 0,3 s | 147 | 0 |
| Remplacement du service clients, **pendant que ventes l'appelle** | 5,8 s | 199 | 1 |

Avec la version défectueuse, le nouveau pod ne démarre jamais et les anciens continuent de servir. Le retour arrière est donc immédiat : il suffit de retirer ce pod.

La dernière ligne est la plus exigeante. La requête perdue montre qu'une mise à jour très peu visible n'est pas une garantie absolue : l'application appelante doit pouvoir réessayer.

### 5.3 Gérer les réplicas

Le service clients s'adapte seul entre 2 et 5 réplicas, avec un objectif de 70 % du processeur réservé. Sous 268 requêtes par seconde pendant une minute, Kubernetes a demandé 5 réplicas après 28 s, prêts à 34 s. Requêtes en échec : 0 sur 16 082.

![Tableau de bord Grafana après les essais](images/grafana.png)

### 5.4 Capacité de la machine

Docker dispose ici de 12 processeurs logiques et 11,5 Gio de mémoire, partagés avec d'autres projets. Un **quota** réserve au CRM 3 processeurs, 3 Gio de mémoire garantie et 6 Gio au maximum.

| | Un pod de service (avec sidecar) | Quota | Nombre de pods possible |
|---|---|---|---|
| Processeur réservé | 0,15 | 3 | 20 |
| Mémoire réservée | 128 Mio | 3 Gio | 24 |
| **Mémoire maximale** | **320 Mio** | **6 Gio** | **19** |

La mémoire maximale est donc la première limite, avant même de compter PostgreSQL, Redis et le front. Vérification : sur 30 réplicas du service ventes demandés, Kubernetes en a créé 10, a refusé les autres (« exceeded quota ») et le CRM est resté disponible. Sans quota, un service en trop grand nombre pourrait priver de mémoire le reste de la machine.

## 6. Administration

### 6.1 Maintenance et planification

- **Sauvegarde** des trois bases chaque nuit à 2 h, vérifiée puis conservée 7 jours. La restauration a été testée : un client supprimé après la sauvegarde a bien été retrouvé, en 26 s, service arrêté pendant ce temps.
- **Calendrier** des tâches régulières (mises à jour, essai de restauration, revue des alertes) dans le guide d'exploitation.
- **Garde-fou** : pendant une maintenance planifiée, Kubernetes garde toujours un réplica de chaque service.

### 6.2 Sécurité

| Niveau | Mesure |
|---|---|
| Entrée | un seul point d'accès, mot de passe, limite de débit |
| Réseau | trafic entrant refusé par défaut, chaque flux utile ouvert séparément |
| Entre services | échanges chiffrés, et seul ventes peut lire un client |
| Conteneurs | sans administrateur, sans privilèges, fichiers en lecture seule |
| Données | un compte de base par service, mots de passe hors de Git |

Les scénarios automatiques vérifient deux refus : un appel non autorisé par Dapr (403) et un appel direct qui contourne Dapr (bloqué par le réseau).

### 6.3 Supervision

| Outil | Question |
|---|---|
| Prometheus | combien de requêtes, d'erreurs, de réplicas ? sept alertes |
| Grafana | le CRM va-t-il bien, d'un coup d'œil ? |
| Jaeger | par où est passée cette requête, et où a-t-elle ralenti ? |
| Logs JSON | que s'est-il passé exactement ? même identifiant que la trace |

## 7. Fiabilité : MTTF, MTBF et MTTR

Le « M » signifie *Mean* : ce sont des **moyennes**, pas des minimums.

| Indicateur | Sens | Calcul |
|---|---|---|
| **MTTF**, *Mean Time To Failure* | durée moyenne de bon fonctionnement avant une panne | temps en service / nombre de pannes |
| **MTTR**, *Mean Time To Repair* | durée moyenne de rétablissement | temps en panne / nombre de pannes |
| **MTBF**, *Mean Time Between Failures* | durée moyenne entre deux pannes | MTTF + MTTR |
| **Disponibilité** | part du temps en service | MTTF / MTBF |

**Essai.** Un pod du service ventes est tué brutalement 5 fois, avec 10 requêtes par seconde.

| | 1 réplica | 2 réplicas |
|---|---|---|
| Requêtes en échec | 80 sur 414 | 0 sur 413 |
| MTTR vu par l'utilisateur | **1,7 s** | **0,0 s** |
| MTTF pendant l'essai | 7,4 s | aucune panne visible |
| MTBF pendant l'essai | 9,1 s | aucune panne visible |
| Disponibilité pendant l'essai | 81,0 % | 100,0 % |
| Retour à tous les réplicas | 2,9 s | 3,0 s |

**Lecture.** Le MTTR est une vraie mesure de la réparation automatique. Le MTTF et le MTBF, eux, dépendent du rythme choisi pour l'essai : ils montrent le calcul, pas la fiabilité réelle, qui demanderait des semaines d'observation.

Le second réplica ne raccourcit pas la réparation, qui prend autant de temps dans les deux cas. Il la rend **invisible**. Cinq essais ne garantissent pas qu'aucune requête n'échouera jamais : une requête en cours sur le pod tué peut être perdue.

## 8. Problèmes rencontrés et solutions

| Problème | Cause | Solution |
|---|---|---|
| 345 appels internes en échec sur 413 pendant le remplacement du service clients | le sidecar s'arrêtait aussitôt, alors que le DNS donnait encore son adresse | arrêt retardé de 15 s (`block-shutdown-duration` et `preStop`) : 1 échec sur 618, en trois essais |
| La sauvegarde de nuit échouait toujours | la règle réseau met quelques secondes à s'appliquer à un nouveau pod, et la tâche abandonnait avant | la tâche attend que la base réponde ; sauvegarde ajoutée aux vérifications automatiques |
| Liste des notifications en erreur 500 | un seul événement ancien faisait déborder le calcul du délai (entier 32 bits) | entier 64 bits et test dédié |
| Pods refusés à la création | les sidecars gardaient des capacités Linux interdites par la règle de sécurité | sidecars durcis, règle conservée |
| Pods en échec au premier démarrage | le sidecar s'arrête si Redis n'est pas prêt | aucun changement : Kubernetes redémarre jusqu'au succès |

Le premier problème est le plus instructif. Vu du front, la mise à jour semblait parfaite. Il n'apparaissait qu'en mesurant un appel **entre** services. Le deuxième rappelle qu'une sauvegarde jamais essayée n'est pas une sauvegarde.

## 9. Limites et suites

| Limite | Suite possible |
|---|---|
| Un seul nœud : si la machine s'arrête, tout s'arrête | cluster à plusieurs nœuds |
| PostgreSQL et Redis n'ont qu'une instance | base répliquée ou service géré |
| Sauvegardes sur le même disque que les données | copie vers un stockage externe |
| Un seul compte utilisateur, en HTTP | HTTPS et OpenID Connect, par exemple Keycloak |
| Alertes visibles mais pas envoyées | Alertmanager, avec e-mail ou messagerie |
| Mesures sur une seule machine, quelques essais par cas | essais plus longs et répétés |

## 10. Reproduire

```bash
git clone https://github.com/mohamedazizncir/crm-cloud-native.git
cd crm-cloud-native && cp .env.example .env
bash scripts/creer-cluster.sh && bash scripts/deployer.sh
python scripts/scenarios.py            # 20 vérifications, pannes comprises
python scripts/mesures.py pannes       # ou echanges, mise-a-jour, charge
```

Les prérequis sont dans `docs/installation.md`, les résultats bruts dans `docs/mesures/`. À chaque envoi de code, GitHub Actions lance les 22 tests, recrée un cluster complet et rejoue les 20 vérifications, puis une sauvegarde.
