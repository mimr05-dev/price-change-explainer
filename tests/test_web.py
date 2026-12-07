import pytest


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("USE_SAMPLE_DATA", "1")
    monkeypatch.setenv("LLM_PROVIDER", "stub")
    from pce.web import app
    app.config["TESTING"] = True
    return app.test_client()


def test_health(client):
    r = client.get("/api/health", base_url="http://127.0.0.1:8765")
    assert r.status_code == 200 and r.get_json()["reproduction_ok"] is True


def test_rejects_other_hosts(client):
    assert client.get("/api/health", base_url="http://evil.example").status_code == 403


def test_product_page_and_answer(client):
    r = client.get("/product/200001", base_url="http://127.0.0.1:8765")
    assert r.status_code == 200 and b"RICE COOKER" in r.data
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    a = client.post("/api/explain/200001", base_url="http://127.0.0.1:8765", headers={"X-Requested-With": "pce"})
    assert a.status_code == 200 and b"Reasons by theme" in a.data


def test_post_without_token_is_refused(client):
    assert client.post("/reload", base_url="http://127.0.0.1:8765").status_code == 403


def test_settings_never_returns_key(client, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fake-abcdefghijklmnopqrstuvwxyz1234")
    r = client.get("/settings", base_url="http://127.0.0.1:8765")
    assert b"abcdefghijklmnop" not in r.data and b"1234" in r.data
