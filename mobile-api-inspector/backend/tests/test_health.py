from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import SessionPayload, app


client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get('/health')
    assert response.status_code == 200
    payload = response.json()
    assert payload['status'] == 'ok'


def test_api_health_endpoint() -> None:
    response = client.get('/api/v1/health')
    assert response.status_code == 200
    assert response.json()['status'] == 'ok'


def test_session_platform_configuration_supports_android_ios_and_both() -> None:
    assert SessionPayload(name="Android run").platform == "android"
    for platform in ("android", "ios", "both"):
        assert SessionPayload(name="Mobile run", platform=platform).platform == platform
    try:
        SessionPayload(name="Unknown run", platform="windows")
    except ValidationError:
        pass
    else:
        raise AssertionError("Unsupported platform must be rejected")
