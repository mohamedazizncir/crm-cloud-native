import json

import httpx
import pytest
from crm_commun.base import pool
from crm_commun.evenements import publier_lot

ID = "11111111-1111-1111-1111-111111111111"
SAISIE = {"client_id": ID, "titre": "Audit cloud", "montant": 12000}


@pytest.fixture(autouse=True)
def client_connu(dapr):
    dapr.invoquer = lambda r: httpx.Response(200, json={"id": ID, "nom": "Alice", "actif": True})


def creer(client):
    r = client.post("/api/v1/opportunites", json=SAISIE)
    assert r.status_code == 201
    return r.headers["Location"]


def avancer(client, url, *statuts):
    for s in statuts:
        r = client.post(url + "/avancement", json={"statut": s})
    return r


def test_creation_verifie_le_client_par_dapr(client, dapr):
    r = client.get(creer(client)).json()
    assert (r["client_nom"], r["montant"], r["statut"]) == ("Alice", 12000, "NOUVELLE")
    assert dapr.appels[0].url.path == f"/v1.0/invoke/clients-service/method/api/v1/clients/{ID}"


def panne(_):
    raise httpx.ConnectError("sidecar injoignable")


@pytest.mark.parametrize("reponse, attendu", [
    (lambda r: httpx.Response(404), 422),
    (lambda r: httpx.Response(200, json={"nom": "Alice", "actif": False}), 422),
    (lambda r: httpx.Response(500), 503),
    (panne, 503),
])
def test_client_refuse_ou_indisponible(client, dapr, reponse, attendu):
    dapr.invoquer = reponse
    r = client.post("/api/v1/opportunites", json=SAISIE)
    assert r.status_code == attendu
    assert (r.headers.get("Retry-After") == "10") == (attendu == 503)
    assert client.get("/api/v1/opportunites").json() == []


def test_montant_invalide(client):
    assert client.post("/api/v1/opportunites", json=SAISIE | {"montant": 0}).status_code == 422


def test_parcours_gagne_publie_un_evenement(client, dapr):
    r = avancer(client, creer(client), "QUALIFIEE", "PROPOSITION", "GAGNEE")
    assert r.json()["statut"] == "GAGNEE"
    assert publier_lot() == 1
    evenement = json.loads(dapr.publications[0].content)
    assert evenement["type"] == "opportunite.gagnee"
    assert evenement["data"]["montant"] == 12000


def test_etape_sautee_refusee(client):
    assert avancer(client, creer(client), "GAGNEE").status_code == 409


def test_statut_final_definitif(client):
    assert avancer(client, creer(client), "PERDUE", "QUALIFIEE").status_code == 409


def test_broker_en_panne_l_evenement_attend(client, dapr):
    url = creer(client)
    dapr.publier = lambda r: httpx.Response(500)
    assert avancer(client, url, "PERDUE").status_code == 200
    with pytest.raises(httpx.HTTPStatusError):
        publier_lot()
    with pool.connection() as cnx:
        assert cnx.execute("SELECT count(*) AS n FROM outbox WHERE publie_le IS NULL").fetchone()["n"] == 1
    dapr.publier = lambda r: httpx.Response(204)
    assert publier_lot() == 1
    assert len(dapr.publications) == 1


def test_filtre_et_statistiques(client):
    creer(client)
    avancer(client, creer(client), "QUALIFIEE")
    assert len(client.get("/api/v1/opportunites?statut=QUALIFIEE").json()) == 1
    s = client.get("/api/v1/statistiques").json()
    assert s["NOUVELLE"] == {"nombre": 1, "montant": 12000}
    assert s["GAGNEE"]["nombre"] == 0
