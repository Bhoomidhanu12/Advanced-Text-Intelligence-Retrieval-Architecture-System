from fastapi.testclient import TestClient


def test_health(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "version" in body
    assert body["hardware_profile"] in {"cpu", "low_vram", "t4_class", "gpu_24gb_optional"}
