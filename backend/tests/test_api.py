from fastapi.testclient import TestClient

from backend.app.main import app


def test_health() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert "vina" in payload["tools"]


def test_pipeline_request_validation() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/pipeline",
            json={"gene_symbol": "EGFR; rm -rf"},
        )
    assert response.status_code == 422


def test_cancel_unknown_job() -> None:
    with TestClient(app) as client:
        response = client.post("/api/jobs/not-found/cancel")
    assert response.status_code == 404


def test_delete_unknown_job() -> None:
    with TestClient(app) as client:
        response = client.delete("/api/jobs/not-found")
    assert response.status_code == 404
