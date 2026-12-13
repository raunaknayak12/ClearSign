"""Tests for serverless startup resilience and configurable upload size messages."""

import importlib
import io
import sys

import pytest
from fastapi import HTTPException, UploadFile


def test_main_imports_without_dotenv(monkeypatch):
    """app.main must import cleanly even if python-dotenv is absent."""
    import app.main as main_mod

    monkeypatch.setitem(sys.modules, "dotenv", None)
    reloaded = importlib.reload(main_mod)
    assert reloaded.load_dotenv is None
    assert reloaded.app.title == "ClearSign API"


def test_main_imports_with_dotenv_and_loads_safely(monkeypatch):
    """Reloading app.main with dotenv present restores load_dotenv cleanly."""
    import app.main as main_mod

    reloaded = importlib.reload(main_mod)
    assert reloaded.load_dotenv is not None


@pytest.mark.asyncio
async def test_validate_upload_reports_configured_max_size(monkeypatch):
    """413 error detail reflects MAX_FILE_SIZE_MB instead of a hardcoded 10 MB."""
    import app.middleware.file_validation as fv

    monkeypatch.setenv("MAX_FILE_SIZE_MB", "4")
    reloaded = importlib.reload(fv)

    oversized = io.BytesIO(b"%PDF" + b"0" * (4 * 1024 * 1024 + 1))
    upload = UploadFile(filename="large.pdf", file=oversized)

    with pytest.raises(HTTPException) as exc_info:
        await reloaded.validate_upload(upload)

    assert exc_info.value.status_code == 413
    assert "4 MB" in exc_info.value.detail
