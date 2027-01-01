from fastapi.testclient import TestClient
from iris.api import app

client = TestClient(app)


def test_root_serves_mobile_spa_shell():
    response = client.get("/")
    assert response.status_code == 200
    assert "IRIS — Control Center" in response.text
    assert 'data-view="overview"' in response.text
    assert 'data-view="tasks"' in response.text
    assert "POST /v1/tasks" in response.text
    assert "Adapter:" in response.text
    assert "Integration readiness" in response.text
    assert "Configuration:" in response.text
    assert "serviceWorker.register('/sw.js')" in response.text


def test_pwa_manifest_is_served():
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response.json()["name"] == "IRIS Control Center"
    assert response.json()["display"] == "standalone"


def test_service_worker_is_served_with_root_scope():
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert "Service-Worker-Allowed" in response.headers
    assert "caches.match('/')" in response.text


def test_pwa_icon_is_served():
    response = client.get("/icon.svg")
    assert response.status_code == 200
    assert "<svg" in response.text


def test_pwa_raster_icons_are_served():
    for path in ("/icon-192.png", "/icon-512.png"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/png")
