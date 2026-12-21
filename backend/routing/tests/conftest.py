import pytest

from routing.services import geocoding, weather


@pytest.fixture(autouse=True)
def _isolate_caches(monkeypatch):
    """Keep every test offline and independent of module-level caches."""
    monkeypatch.delenv("USE_DEMO_FIXTURES", raising=False)
    geocoding.clear_geocode_cache()
    weather.clear_weather_cache()
    yield
    geocoding.clear_geocode_cache()
    weather.clear_weather_cache()


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def fake_http_client(handler):
    """Build a stand-in for ``httpx.Client`` whose ``get`` calls ``handler(url, params)``."""

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get(self, url, params=None, headers=None):
            return handler(url, params)

    return _Client
