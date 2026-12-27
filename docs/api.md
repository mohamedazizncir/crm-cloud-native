# API

[← Retour au README](../README.md)

Adresse de base : `http://localhost:8090/api/v1`, authentification HTTP Basic.
Contrats OpenAPI : `/api/clients/openapi.json`, `/api/ventes/openapi.json`, `/api/notifications/openapi.json`.

| Méthode et chemin | Service | Effet | Réponses |
|---|---|---|---|
| `GET /clients?recherche=&page=0&size=20` | clients | liste paginée, total dans `X-Total-Count` | 200 |
| `POST /clients` | clients | crée, publie `client.cree` | 201, 409 (e-mail déjà utilisé), 422 |
| `GET /clients/{id}` | clients | lit | 200, 404 |
| `PUT /clients/{id}` | clients | modifie | 200, 404, 409, 422 |
| `DELETE /clients/{id}` | clients | archive sans effacer | 204, 404 |
| `GET /opportunites?statut=&client_id=` | ventes | liste paginée | 200 |
| `POST /opportunites` | ventes | crée après vérification du client | 201, 422, **503** si le service clients est indisponible |
| `GET /opportunites/{id}` | ventes | lit | 200, 404 |
| `POST /opportunites/{id}/avancement` | ventes | change d'étape, publie `opportunite.gagnee` ou `opportunite.perdue` | 200, 404, 409 (étape interdite) |
| `GET /statistiques` | ventes | nombre et montant par étape | 200 |
| `GET /notifications` | notifications | historique, avec le délai de réception | 200 |
| `GET /messages-en-echec` | notifications | messages mis de côté | 200 |

Étapes : `NOUVELLE → QUALIFIEE → PROPOSITION → GAGNEE`. `PERDUE` est possible depuis toute étape non finale.

```bash
A="-u commercial:commercial-demo -H Content-Type:application/json"; U=http://localhost:8090/api/v1
curl $A -X POST $U/clients -d '{"nom":"Sonia Trabelsi","entreprise":"Atlas","email":"sonia@exemple.tn"}'
curl $A -X POST $U/opportunites -d '{"client_id":"ID_DU_CLIENT","titre":"Audit","montant":5000}'
curl $A -X POST $U/opportunites/ID/avancement -d '{"statut":"QUALIFIEE"}'
```

Les erreurs suivent le format Problem Details (RFC 9457) et contiennent l'identifiant de trace à chercher dans Jaeger :

```json
{"type": "about:blank", "title": "Service indisponible", "status": 503,
 "detail": "Le service clients ne répond pas. Réessayez dans un instant.",
 "instance": "/api/v1/opportunites", "trace": "082bff8718b76bafce0b8a6977eff5f2"}
```
