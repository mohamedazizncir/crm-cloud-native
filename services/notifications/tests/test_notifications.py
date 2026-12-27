EVT = {"id": "evt-1", "type": "opportunite.gagnee", "time": "2026-12-27T10:00:00+00:00",
       "data": {"titre": "Audit cloud", "client_nom": "Alice", "montant": 12500.5}}


def test_evenement_devient_notification(client):
    assert client.post("/evenements/crm", json=EVT).json() == {"status": "SUCCESS"}
    n, = client.get("/api/v1/notifications").json()
    assert n["message"] == "Vente gagnée : Audit cloud, Alice, 12 500,50 TND"
    assert n["delai_ms"] > 0


def test_doublon_ignore(client):
    for _ in range(3):
        assert client.post("/evenements/crm", json=EVT).status_code == 200
    assert client.get("/api/v1/notifications").headers["X-Total-Count"] == "1"
    assert 'resultat="doublon",type="opportunite.gagnee"} 2.0' in client.get("/metrics").text


def test_message_invalide_non_acquitte(client):
    """Une réponse 500 fait relivrer le message, puis Dapr l'envoie dans la file des échecs."""
    assert client.post("/evenements/crm", json=EVT | {"data": {}}).status_code == 500
    assert client.get("/api/v1/notifications").json() == []


def test_file_des_echecs(client):
    client.post("/evenements/echecs", json=EVT | {"data": {}})
    e, = client.get("/api/v1/messages-en-echec").json()
    assert e["contenu"]["id"] == "evt-1"


def test_evenement_ancien_n_empeche_pas_la_consultation(client):
    """Un délai de plus de 24 jours dépasse un entier 32 bits."""
    client.post("/evenements/crm", json=EVT | {"time": "2020-01-01T00:00:00Z"})
    assert client.get("/api/v1/notifications").status_code == 200
