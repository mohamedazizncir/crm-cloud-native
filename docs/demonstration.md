# Démonstration

[← Retour au README](../README.md)

[**Voir la vidéo**](demonstration.mp4) (1 min 18, sans son), enregistrée sur le vrai cluster. Les attentes sont accélérées 8 fois et signalées à l'écran.

[![Extrait de la vidéo](images/demonstration.jpg)](demonstration.mp4)

## En direct

Avant de commencer :

```bash
k3d cluster start crm             # si le cluster est arrêté
python scripts/demonstration.py --auto   # répétition complète, environ 1 minute
```

Pendant la présentation, ouvrir <http://localhost:8090> à côté du terminal, puis :

```bash
python scripts/demonstration.py   # attend Entrée entre les étapes
```

| Étape | Ce qu'il faut montrer | Phrase clé |
|---|---|---|
| 1. Parcours normal | la vente passe à « Gagnée », la notification apparaît | « Ventes ne connaît pas notifications, il publie un événement. » |
| 2. Notifications arrêté | la vente est acceptée, la notification arrive au redémarrage | « Le lien asynchrone absorbe la panne. » |
| 3. Clients arrêté | la création est refusée (503), la consultation marche | « Le lien synchrone propage la panne, car la réponse est indispensable. » |
| 4. Pod tué | le nombre de requêtes en échec | « Le second réplica rend la réparation invisible. » |
| 5. Supervision | les courbes de Grafana, une trace dans Jaeger | « On voit la panne et on retrouve l'appel en cause. » |

Une interruption (Ctrl+C) redémarre les services arrêtés. Les clients et ventes créés restent dans le CRM.

## Questions probables

| Question | Réponse courte |
|---|---|
| Pourquoi Dapr ? | découverte, chiffrement, nouveaux essais et traces sans code dans les services ; en échange, un sidecar de 30 à 60 Mo par pod |
| Et si Redis tombe ? | l'événement reste dans la base du service (outbox) et part au retour de Redis |
| Et si un message arrive deux fois ? | son identifiant est déjà connu, il est ignoré |
| Pourquoi ne pas tout faire en asynchrone ? | pour créer une vente, il faut savoir tout de suite si le client existe |
| Que manque-t-il pour la production ? | plusieurs nœuds, une base répliquée, HTTPS, de vrais comptes, des sauvegardes externes |
