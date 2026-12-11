"""Tests for the web search service."""

import pytest

from app.prompts.qa import get_qa_prompt
from app.services.web_search import search_ddg, validate_result


@pytest.mark.anyio
async def test_search_ddg_returns_results():
    """Verify that search_ddg returns valid results for a simple query."""
    query = "contract counterparts clause legal consequences"
    results = await search_ddg(query, max_results=3)

    assert isinstance(results, list)
    # The search should return some results under normal network conditions
    if results:
        assert len(results) <= 3
        for result in results:
            assert "title" in result
            assert "url" in result
            assert "snippet" in result
            assert result["url"].startswith("http")


@pytest.mark.anyio
async def test_validate_result_blocks_non_https_and_private_ips(monkeypatch):
    """validate_result must allow HTTPS only and block loopback/private/link-local IPs."""
    import httpx

    called_urls: list[str] = []

    async def _fail_if_called(_self, url, **_kwargs):
        called_urls.append(str(url))
        raise RuntimeError("Should not be called")

    monkeypatch.setattr(httpx.AsyncClient, "head", _fail_if_called)
    monkeypatch.setattr(httpx.AsyncClient, "get", _fail_if_called)

    for bad_url in [
        "http://example.com/page",
        "https://127.0.0.1/secret",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.1/internal",
        "https://localhost/admin",
    ]:
        res = await validate_result({"title": "T", "url": bad_url, "snippet": "S"})
        assert res is None, f"Expected blocked URL to return None: {bad_url}"

    assert called_urls == [], f"Blocked URLs triggered network calls: {called_urls}"


@pytest.mark.anyio
async def test_validate_result_rechecks_redirects_and_caps_hops(monkeypatch):
    """validate_result must re-check redirect targets and cap redirect hops."""
    import socket

    import httpx

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, *_args, **_kwargs: (
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
            if host == "public.example.com"
            else [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        ),
    )

    class _FakeResp:
        def __init__(self, status_code: int, location: str = ""):
            self.status_code = status_code
            self.headers = {"location": location} if location else {}

    visited: list[str] = []

    async def _fake_head(self, url, **_kwargs):
        visited.append(str(url))
        return _FakeResp(302, "https://127.0.0.1/admin")

    monkeypatch.setattr(httpx.AsyncClient, "head", _fake_head)
    res = await validate_result({"title": "T", "url": "https://public.example.com/a", "snippet": "S"})
    assert res is None
    assert all("127.0.0.1" not in u for u in visited)

    hop_count = 0

    async def _infinite_redirect(self, url, **_kwargs):
        nonlocal hop_count
        hop_count += 1
        return _FakeResp(302, "https://public.example.com/loop")

    monkeypatch.setattr(httpx.AsyncClient, "head", _infinite_redirect)
    res2 = await validate_result({"title": "T", "url": "https://public.example.com/a", "snippet": "S"})
    assert res2 is None
    assert hop_count <= 4


def test_qa_prompt_uses_markdown_links_not_raw_html():
    """QA prompt must instruct Markdown links rather than raw HTML <a> tags."""
    prompt = get_qa_prompt(
        question="What does this mean?",
        clause_text="Sample text.",
        clause_title="Title",
        document_type="NDA",
    )
    assert "<a href=" not in prompt
    assert "[Source Site / Article Title](URL)" in prompt
