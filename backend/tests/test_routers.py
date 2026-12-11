"""Tests for API routers.

Phase 10.1 — test_routers.py
Tests health check, file validation (413, 415), and basic routing.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


class TestHealthCheck:
    """Tests for GET /health endpoint."""

    def test_health_returns_ok(self):
        """Health check should return 200 with status, version, and model reachability."""
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["version"] == "1.0"
        assert "model_reachable" in data
        assert "model" in data

    def test_api_health_checks_model_reachability(self, monkeypatch):
        """GET /api/health should report model_reachable=True when Groq responds."""
        async def _ok_check():
            return True

        monkeypatch.setattr("app.main.check_model_reachable", _ok_check)
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data["model_reachable"] is True


class TestAnalyseEndpoint:
    """Tests for POST /api/v1/analyse."""

    def test_unsupported_mime_returns_415(self):
        """Uploading a non-PDF/DOCX file should return 415."""
        response = client.post(
            "/api/v1/analyse",
            files={"file": ("test.jpg", b"fake image data", "image/jpeg")},
        )
        assert response.status_code == 415

    def test_oversized_file_returns_413(self):
        """Uploading a file over 10 MB should return 413."""
        # Create a file just over 10 MB with valid PDF header
        large_content = b"%PDF" + b"\x00" * (11 * 1024 * 1024)
        response = client.post(
            "/api/v1/analyse",
            files={"file": ("test.pdf", large_content, "application/pdf")},
        )
        assert response.status_code == 413

    def test_octet_stream_pdf_accepted_for_sse(self):
        """Generic octet-stream MIME with .pdf extension and %PDF header should pass validation."""
        response = client.post(
            "/api/v1/analyse",
            files={"file": ("nda.pdf", b"%PDF-1.4\ncorrupted", "application/octet-stream")},
        )
        assert response.status_code == 200
        assert "Could not open this PDF" in response.text

    def test_llm_error_emits_specific_sse_error(self, monkeypatch):
        """LLMServiceError during analysis should emit its message in the SSE error event."""
        from app.models.response import DocumentAnalysis
        from app.services.groq_client import LLMServiceError

        monkeypatch.setattr(
            "app.routers.analyse.extract_text",
            lambda _bytes, _ft: DocumentAnalysis(
                raw_text="Section 1. Confidentiality\nThe receiving party shall keep secrets.",
                char_count=66,
                page_count=1,
                file_type="pdf",
            ),
        )

        async def _fail_classify(_text):
            raise LLMServiceError("Our AI service is temporarily busy. Please wait a moment and try again.")

        monkeypatch.setattr("app.routers.analyse.classify_document", _fail_classify)

        response = client.post(
            "/api/v1/analyse",
            files={"file": ("nda.pdf", b"%PDF-1.4\nvalid", "application/pdf")},
        )
        assert response.status_code == 200
        assert "Our AI service is temporarily busy" in response.text

    def test_analyse_error_events_include_structured_error_codes(self, monkeypatch):
        """SSE error events should include specific machine-readable error codes."""
        from app.models.response import DocumentAnalysis
        from app.services.groq_client import LLMServiceError

        monkeypatch.setattr(
            "app.routers.analyse.extract_text",
            lambda _bytes, _ft: DocumentAnalysis(
                raw_text="Section 1. Confidentiality\nSecret info.",
                char_count=40,
                page_count=1,
                file_type="pdf",
            ),
        )

        async def _rate_limit(_text):
            raise LLMServiceError(
                "Our AI service is temporarily busy. Please wait a moment and try again.",
                code="rate_limited",
            )

        monkeypatch.setattr("app.routers.analyse.classify_document", _rate_limit)

        response = client.post(
            "/api/v1/analyse",
            files={"file": ("nda.pdf", b"%PDF-1.4\nvalid", "application/pdf")},
        )
        assert response.status_code == 200
        assert '"code": "rate_limited"' in response.text

    def test_backend_and_vercel_backend_in_sync(self):
        """backend/app and frontend/api/_backend/app Python sources must stay in sync."""
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[2]
        backend_dir = repo_root / "backend" / "app"
        vercel_dir = repo_root / "frontend" / "api" / "_backend" / "app"

        backend_files = {
            p.relative_to(backend_dir): p.read_text(encoding="utf-8")
            for p in backend_dir.rglob("*.py")
        }
        vercel_files = {
            p.relative_to(vercel_dir): p.read_text(encoding="utf-8")
            for p in vercel_dir.rglob("*.py")
        }

        assert set(backend_files) == set(vercel_files)
        diffs = [
            str(rel) for rel in backend_files if backend_files[rel] != vercel_files[rel]
        ]
        assert diffs == [], f"Out-of-sync files: {diffs}"

    def test_upload_and_analyse_writes_no_files_to_disk(self, monkeypatch):
        """Uploading and analysing a document must not write any files to disk."""
        from pathlib import Path

        from app.models.response import DocumentAnalysis, DocumentTypeResult

        cache_dir = Path(__file__).resolve().parents[1] / "app" / "cache"
        before_files = set(cache_dir.rglob("*")) if cache_dir.exists() else set()

        monkeypatch.setattr(
            "app.routers.analyse.extract_text",
            lambda _bytes, _ft: DocumentAnalysis(
                raw_text="Section 1. Confidentiality\nConfidential info stays private.",
                char_count=58,
                page_count=1,
                file_type="pdf",
            ),
        )

        async def _mock_classify(_text):
            return DocumentTypeResult(
                document_type="NDA",
                confidence=0.95,
                first_2000_chars="Section 1. Confidentiality",
            )

        async def _mock_stream(_prompt):
            import json

            yield json.dumps([
                {
                    "clause_id": "clause_1",
                    "clause_title": "Confidentiality",
                    "clause_type": "confidentiality",
                    "original_text": "Confidential info stays private.",
                    "explanation": "Keep it secret.",
                    "is_non_standard": False,
                    "grounding_statement": "Section 1",
                }
            ])

        monkeypatch.setattr("app.routers.analyse.classify_document", _mock_classify)
        monkeypatch.setattr("app.routers.analyse.stream_breakdown", _mock_stream)

        response = client.post(
            "/api/v1/analyse",
            files={"file": ("nda.pdf", b"%PDF-1.4\nvalid", "application/pdf")},
        )
        assert response.status_code == 200
        assert "event: done" in response.text
        assert not cache_dir.exists(), f"Cache directory should not exist: {cache_dir}"
        after_files = set(cache_dir.rglob("*")) if cache_dir.exists() else set()
        assert after_files - before_files == set()


class TestQAEndpoint:
    """Tests for POST /api/v1/qa."""

    def test_question_too_long_returns_422(self):
        """Question exceeding 500 characters should be rejected."""
        response = client.post(
            "/api/v1/qa",
            json={
                "question": "x" * 501,
                "clause_text": "Some clause text",
                "clause_title": "Test Clause",
                "document_type": "Rental Agreement",
            },
        )
        assert response.status_code == 422

    def test_valid_qa_request_accepted(self):
        """A valid QA request should not return 422 (validation pass)."""
        # Note: This will fail at the Groq API level without a valid key,
        # but it should pass Pydantic validation (not 422)
        response = client.post(
            "/api/v1/qa",
            json={
                "question": "What does this clause mean?",
                "clause_text": "The tenant shall pay rent on the first of each month.",
                "clause_title": "Payment Terms",
                "document_type": "Rental Agreement",
            },
        )
        # Should not be a validation error
        assert response.status_code != 422

    def test_qa_oversized_clause_text_returns_422(self):
        """clause_text exceeding max_length should be rejected with 422."""
        response = client.post(
            "/api/v1/qa",
            json={
                "question": "What does this mean?",
                "clause_text": "x" * 20001,
                "clause_title": "Test Clause",
                "document_type": "NDA",
            },
        )
        assert response.status_code == 422

    def test_qa_oversized_clause_title_returns_422(self):
        """clause_title exceeding max_length should be rejected with 422."""
        response = client.post(
            "/api/v1/qa",
            json={
                "question": "What does this mean?",
                "clause_text": "Some clause text.",
                "clause_title": "t" * 301,
                "document_type": "NDA",
            },
        )
        assert response.status_code == 422

    def test_qa_oversized_document_type_returns_422(self):
        """document_type exceeding max_length should be rejected with 422."""
        response = client.post(
            "/api/v1/qa",
            json={
                "question": "What does this mean?",
                "clause_text": "Some clause text.",
                "clause_title": "Test Clause",
                "document_type": "d" * 201,
            },
        )
        assert response.status_code == 422


class TestReportEndpoint:
    """Tests for POST /api/v1/report."""

    def test_generate_report_ok(self):
        """Generating a report with a valid payload should return 200 with PDF content."""
        response = client.post(
            "/api/v1/report",
            json={
                "document_type": "Rental Agreement",
                "clauses": [
                    {
                        "clause_id": "clause_1",
                        "clause_title": "Rent Payment",
                        "clause_type": "payment",
                        "original_text": "Tenant shall pay monthly rent of $2000.",
                        "explanation": "You must pay $2000 per month as rent.",
                        "is_non_standard": False,
                        "grounding_statement": "Found in Section 3."
                    }
                ]
            }
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"] == "attachment; filename=clearsign-report.pdf"
        # PDF files start with %PDF header
        assert response.content.startswith(b"%PDF")

    def test_report_oversized_document_type_returns_422(self):
        """ReportRequest document_type exceeding max_length should return 422."""
        response = client.post(
            "/api/v1/report",
            json={
                "document_type": "d" * 201,
                "clauses": [],
            },
        )
        assert response.status_code == 422

    def test_report_too_many_clauses_returns_422(self):
        """ReportRequest with more than 200 clauses should return 422."""
        clause = {
            "clause_id": "clause_1",
            "clause_title": "Title",
            "clause_type": "standard",
            "original_text": "Text.",
            "explanation": "Expl.",
            "is_non_standard": False,
        }
        response = client.post(
            "/api/v1/report",
            json={
                "document_type": "NDA",
                "clauses": [clause] * 201,
            },
        )
        assert response.status_code == 422

    def test_report_oversized_clause_field_returns_422(self):
        """ReportRequest clause with oversized original_text should return 422."""
        response = client.post(
            "/api/v1/report",
            json={
                "document_type": "NDA",
                "clauses": [
                    {
                        "clause_id": "clause_1",
                        "clause_title": "Title",
                        "clause_type": "standard",
                        "original_text": "x" * 20001,
                        "explanation": "Expl.",
                        "is_non_standard": False,
                    }
                ],
            },
        )
        assert response.status_code == 422


class TestSharedAnalysisEndpoint:
    """Tests ensuring GET /api/v1/analysis/{text_hash} is removed."""

    def test_get_analysis_route_removed(self):
        """Requesting any analysis hash should return 404 (privacy: no server storage)."""
        response = client.get("/api/v1/analysis/nonexistenthash123")
        assert response.status_code == 404


class TestRateLimiter:
    """Tests for IP-based rate limiting and bounded memory store."""

    def test_rate_limiter_isolates_clients_by_x_forwarded_for(self):
        """Rate limit buckets should use the host-appended X-Forwarded-For client IP."""
        from app.main import RATE_LIMIT_REQUESTS, _rate_limit_store

        _rate_limit_store.clear()
        try:
            for _ in range(RATE_LIMIT_REQUESTS):
                res = client.get("/api/v1/nonexistent", headers={"X-Forwarded-For": "203.0.113.10"})
                assert res.status_code != 429

            blocked = client.get("/api/v1/nonexistent", headers={"X-Forwarded-For": "203.0.113.10"})
            assert blocked.status_code == 429

            other_client = client.get(
                "/api/v1/nonexistent",
                headers={"X-Forwarded-For": "1.1.1.1, 203.0.113.20"},
            )
            assert other_client.status_code != 429
        finally:
            _rate_limit_store.clear()

    def test_rate_limiter_evicts_expired_and_excess_keys(self, monkeypatch):
        """In-memory rate limit store must evict expired and excess LRU keys."""
        import time

        from app.main import MAX_RATE_LIMIT_KEYS, _rate_limit_store

        _rate_limit_store.clear()
        try:
            old_ts = time.time() - 3600
            for i in range(MAX_RATE_LIMIT_KEYS + 50):
                _rate_limit_store[f"198.51.100.{i}"] = [old_ts]

            res = client.get("/api/v1/nonexistent", headers={"X-Forwarded-For": "203.0.113.99"})
            assert res.status_code != 429
            assert len(_rate_limit_store) <= MAX_RATE_LIMIT_KEYS
        finally:
            _rate_limit_store.clear()


class TestCorsAndSecurityHeaders:
    """Tests for production CORS fail-closed behavior and HTTP security headers."""

    def test_production_requires_allowed_origins(self, monkeypatch):
        """get_allowed_origins must fail closed in production when ALLOWED_ORIGINS is unset."""
        from app.main import get_allowed_origins

        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
        with pytest.raises(RuntimeError, match="ALLOWED_ORIGINS"):
            get_allowed_origins()

    def test_security_headers_present_on_responses(self):
        """API responses must include nosniff, frame protection, CSP, Referrer-Policy, and HSTS."""
        response = client.get("/health")
        assert response.status_code == 200
        headers = {k.lower(): v for k, v in response.headers.items()}
        assert headers.get("x-content-type-options") == "nosniff"
        assert headers.get("x-frame-options") == "DENY"
        assert "frame-ancestors 'none'" in headers.get("content-security-policy", "")
        assert headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert "max-age=" in headers.get("strict-transport-security", "")


class TestDependencyHygiene:
    """Tests for pinned backend dependencies and supported CI runtime versions."""

    def test_backend_requirements_pinned_and_ci_node_supported(self):
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[2]
        reqs = (repo_root / "backend" / "requirements.txt").read_text(encoding="utf-8").splitlines()
        unpinned = [
            line.strip()
            for line in reqs
            if line.strip() and not line.strip().startswith("#") and "==" not in line
        ]
        assert unpinned == [], f"Unpinned dependencies in backend/requirements.txt: {unpinned}"

        deploy_yml = (repo_root / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
        assert 'node-version: "20"' not in deploy_yml


