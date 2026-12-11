"""Test file for verifying multi-upload consistency on the backend."""

import json
import os

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "cache")


def test_consecutive_uploads_determinism():
    """Verify that uploading the same PDF multiple times yields identical clause counts and writes no cache."""
    pdf_path = "tests/test_contract.pdf"

    def do_upload():
        with open(pdf_path, "rb") as f:
            response = client.post(
                "/api/v1/analyse",
                files={"file": ("test_contract.pdf", f, "application/pdf")}
            )
        assert response.status_code == 200

        events = []
        current_event = None

        for line in response.text.split("\n"):
            line = line.strip()
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and current_event:
                data_str = line.split(":", 1)[1].strip()
                events.append((current_event, json.loads(data_str)))
                current_event = None

        clauses = [data for event, data in events if event == "clause"]
        progress_events = [data for event, data in events if event == "progress"]
        done_event = next((data for event, data in events if event == "done"), {})

        total_clauses = done_event.get("total_clauses", len(clauses))
        need_review_count = sum(1 for c in clauses if c.get("risk") == "flag" or c.get("is_non_standard") is True)
        clause_titles = [c.get("clause_title") for c in clauses]

        return {
            "total_clauses": total_clauses,
            "clause_count": len(clauses),
            "need_review_count": need_review_count,
            "clause_titles": clause_titles,
            "document_type": progress_events[0].get("document_type") if progress_events else None,
        }

    run1 = do_upload()
    assert not os.path.exists(CACHE_DIR), "No cache directory should be written to disk"

    run2 = do_upload()
    assert run1["total_clauses"] == run2["total_clauses"], "Clause counts differ!"
    assert run1["clause_count"] == run2["clause_count"] > 0
    assert not os.path.exists(CACHE_DIR), "No cache directory should be written to disk"
