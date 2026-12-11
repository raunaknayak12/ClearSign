"""Request models for ClearSign API endpoints.

Per Backend Schema §2 — Pydantic v2 models for incoming API payloads.
"""

from pydantic import BaseModel, Field

from .response import ClauseCard


class QARequest(BaseModel):
    """Payload for POST /api/v1/qa — clause-level Q&A.

    The frontend sends the user's question along with the specific
    clause context so the AI can ground its answer in the document.
    """

    question: str = Field(
        ...,
        max_length=500,
        description="User's question about a specific clause (max 500 characters).",
    )
    clause_text: str = Field(
        ...,
        max_length=20000,
        description="The original text of the clause being questioned (max 20,000 characters).",
    )
    clause_title: str = Field(
        ...,
        max_length=300,
        description="Title of the clause being questioned (max 300 characters).",
    )
    document_type: str = Field(
        ...,
        max_length=200,
        description="Detected document type (e.g. 'Rental Agreement', 'NDA'; max 200 characters).",
    )


class ReportRequest(BaseModel):
    """Payload for POST /api/v1/report — PDF report generation.

    Accepts the document type and the list of analyzed clauses.
    """

    document_type: str = Field(
        ...,
        max_length=200,
        description="Detected document type (max 200 characters).",
    )
    clauses: list[ClauseCard] = Field(
        ...,
        max_length=200,
        description="List of analysed clauses (max 200 items).",
    )

