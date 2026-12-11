import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from app import main
from app.auth import service as auth_service
from app.config import Settings


AUTH_HEADERS = {"Authorization": "Bearer fixture-token"}


@pytest.fixture(autouse=True)
def warmup_fixture(monkeypatch):
    def verify_token(token):
        assert token == "fixture-token"
        return {"sub": "fixture-user"}

    monkeypatch.setattr(auth_service, "verify_firebase_token", verify_token)
    monkeypatch.setattr(auth_service, "sync_user", AsyncMock(return_value={"id": "fixture-user"}))
    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, lambda: None)
    monkeypatch.setattr(main.settings, "MODAL_LLM_URL", "https://modal.example/v1/")
    monkeypatch.setattr(main, "_last_modal_warmup", None)
    monkeypatch.setattr(main, "_modal_warmup_task", None)
    http_get = AsyncMock()
    monkeypatch.setattr(httpx.AsyncClient, "get", http_get)
    return http_get


def api_client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


@pytest.mark.asyncio
async def test_warmup_requires_firebase_auth(warmup_fixture):
    async with api_client() as client:
        response = await client.post("/api/warmup")

    assert response.status_code == 401
    assert main._modal_warmup_task is None
    warmup_fixture.assert_not_called()


@pytest.mark.asyncio
async def test_warmup_returns_before_http_finishes_and_debounces(monkeypatch, warmup_fixture):
    release = asyncio.Event()

    async def wait_for_modal(url):
        await release.wait()
        return httpx.Response(200, request=httpx.Request("GET", url))

    monkeypatch.setattr(main, "monotonic", lambda: 1000.0)
    warmup_fixture.side_effect = wait_for_modal
    async with api_client() as client:
        try:
            response = await asyncio.wait_for(client.post("/api/warmup", headers=AUTH_HEADERS), timeout=2)
            assert response.status_code == 202 and not response.content
            task = main._modal_warmup_task
            assert task is not None and not task.done()
        finally:
            release.set()
            if main._modal_warmup_task is not None:
                await main._modal_warmup_task

        monkeypatch.setattr(main, "monotonic", lambda: 1239.0)
        assert (await client.post("/api/warmup", headers=AUTH_HEADERS)).status_code == 202
        assert main._modal_warmup_task is task
        warmup_fixture.assert_awaited_once_with("https://modal.example/health")

        monkeypatch.setattr(main, "monotonic", lambda: 1240.0)
        assert (await client.post("/api/warmup", headers=AUTH_HEADERS)).status_code == 202
        assert main._modal_warmup_task is not task
        await main._modal_warmup_task
        assert warmup_fixture.await_count == 2


@pytest.mark.asyncio
async def test_warmup_is_a_noop_without_a_modal_url(monkeypatch, warmup_fixture):
    monkeypatch.setattr(main.settings, "MODAL_LLM_URL", "")
    async with api_client() as client:
        response = await client.post("/api/warmup", headers=AUTH_HEADERS)

    assert response.status_code == 202
    assert main._modal_warmup_task is None
    warmup_fixture.assert_not_called()


@pytest.mark.asyncio
async def test_warmup_swallows_http_errors(warmup_fixture, caplog):
    url = "https://modal.example/health"
    warmup_fixture.return_value = httpx.Response(503, request=httpx.Request("GET", url))

    async with api_client() as client:
        assert (await client.post("/api/warmup", headers=AUTH_HEADERS)).status_code == 202
        await main._modal_warmup_task

    assert "Modal warm-up returned HTTP 503" in caplog.text
    warmup_fixture.assert_awaited_once_with(url)


@pytest.mark.parametrize("env_var", ["MODAL_LLM_BASE_URL", "MODAL_LLM_URL"])
def test_modal_base_url_environment_names(monkeypatch, env_var):
    for name in ("MODAL_LLM_BASE_URL", "MODAL_LLM_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(env_var, "https://modal.example/v1")

    assert Settings(_env_file=None).MODAL_LLM_URL == "https://modal.example/v1"
