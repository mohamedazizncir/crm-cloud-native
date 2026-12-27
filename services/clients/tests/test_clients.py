from crm_commun.base import pool
from crm_commun.evenements import publier_lot

ALICE = {"nom": "Alice Martin", "entreprise": "Atlas", "email": "Alice@Atlas.tn", "telephone": "+216 71 000 001"}


def test_creer_lire_modifier_archiver(client):
    r = client.post("/api/v1/clients", json=ALICE)
    assert r.status_code == 201
    url = r.headers["Location"]
    assert client.get(url).json()["email"] == "alice@atlas.tn"

    assert client.put(url, json=ALICE | {"nom": "Alice M."}).json()["nom"] == "Alice M."

    assert client.delete(url).status_code == 204
    assert client.get("/api/v1/clients").json() == []
    assert client.get(url).json()["actif"] is False


def test_email_unique(client):
    client.post("/api/v1/clients", json=ALICE)
    r = client.post("/api/v1/clients", json=ALICE)
    assert r.status_code == 409
    assert r.headers["content-type"] == "application/problem+json"
    # Le doublon refusé ne laisse aucun événement : même transaction.
    with pool.connection() as cnx:
        assert cnx.execute("SELECT count(*) AS n FROM outbox").fetchone()["n"] == 1


def test_validation(client):
    r = client.post("/api/v1/clients", json=ALICE | {"email": "pas-un-email", "nom": "  "})
    assert r.status_code == 422
    assert {c["champ"] for c in r.json()["champs"]} == {"email", "nom"}


def test_recherche_et_pagination(client):
    for i in range(3):
        client.post("/api/v1/clients", json=ALICE | {"nom": f"Client {i}", "email": f"c{i}@x.tn"})
    r = client.get("/api/v1/clients?size=2")
    assert len(r.json()) == 2 and r.headers["X-Total-Count"] == "3"
    assert [c["nom"] for c in client.get("/api/v1/clients?recherche=client 1").json()] == ["Client 1"]
    assert client.get("/api/v1/clients?recherche=%25").json() == []


def test_evenement_publie_une_seule_fois_avec_sa_trace(client, dapr):
    trace = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
    client.post("/api/v1/clients", json=ALICE, headers={"traceparent": trace})
    assert publier_lot() == 1
    assert publier_lot() == 0
    envoi, = dapr.publications
    assert envoi.url.path == "/v1.0/publish/crm-pubsub/client.cree"
    assert envoi.headers["traceparent"] == trace


def test_sondes_et_metriques(client):
    assert client.get("/sante/vivant").status_code == 200
    assert client.get("/sante/pret").status_code == 200
    client.get("/api/v1/clients/00000000-0000-0000-0000-000000000000")
    assert 'route="/api/v1/clients/{id}",statut="404"' in client.get("/metrics").text
