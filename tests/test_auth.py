from tests.conftest import login


def test_admin_login_and_logout(client):
    user = login(client)
    assert user["role"] == "admin"
    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "admin@example.com"
    assert "password" not in me.json()
    assert client.post("/auth/logout").status_code == 200
    assert client.get("/auth/me").status_code == 401


def test_writer_cannot_create_users(client):
    login(client)
    created = client.post("/auth/register", json={
        "full_name": "Writer One",
        "email": "writer@example.com",
        "password": "secret1",
    })
    assert created.status_code == 200
    client.post("/auth/logout")
    login(client, "writer@example.com", "secret1")
    denied = client.post("/auth/register", json={
        "full_name": "Other",
        "email": "other@example.com",
        "password": "secret1",
    })
    assert denied.status_code == 403


def test_duplicate_and_bad_login(client):
    login(client)
    body = {"full_name": "Writer One", "email": "writer@example.com", "password": "secret1"}
    assert client.post("/auth/register", json=body).status_code == 200
    assert client.post("/auth/register", json=body).status_code == 400
    client.post("/auth/logout")
    wrong = client.post("/auth/login", json={"email": "writer@example.com", "password": "nope"})
    assert wrong.status_code == 401
    client.post("/auth/login", json={"email": "admin@example.com", "password": "admin123"})
    users = client.get("/auth/users").json()
    user_id = [item["id"] for item in users if item["email"] == "writer@example.com"][0]
    assert client.put("/auth/users/" + user_id + "/active", json={"is_active": False}).status_code == 200
    client.post("/auth/logout")
    blocked = client.post("/auth/login", json={"email": "writer@example.com", "password": "secret1"})
    assert blocked.status_code == 403
