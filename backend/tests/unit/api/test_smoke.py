from fastapi.testclient import TestClient

from chabagan.entrypoints.api.app import create_app


def test_healthz_is_ok() -> None:
    assert TestClient(create_app()).get("/healthz").json() == {"status": "ok"}
