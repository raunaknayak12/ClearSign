"""Reconcile LLM clause output with structural segments and parse JSON responses."""

import json
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..models.enums import ClauseType
from .clause_segmenter import ClauseSegment

_ALLOWED_CLAUSE_TYPES = {ct.value for ct in ClauseType}


class _LLMClauseOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    clause_title: str = Field(..., min_length=1, max_length=300)
    clause_type: str = Field(default=ClauseType.STANDARD.value, max_length=50)
    explanation: str = Field(
        default="This clause is part of the agreement.",
        max_length=10000,
    )
    is_non_standard: bool = False
    grounding_statement: str | None = Field(default=None, max_length=1000)


def _validate_clause_dict(item: object) -> dict | None:
    """Validate and normalize a single LLM-returned clause object."""
    if not isinstance(item, dict):
        return None
    try:
        validated = _LLMClauseOutput.model_validate(item)
    except ValidationError:
        return None
    clause_type = validated.clause_type.lower().strip()
    if clause_type not in _ALLOWED_CLAUSE_TYPES:
        clause_type = ClauseType.STANDARD.value
    return {
        "clause_title": validated.clause_title,
        "clause_type": clause_type,
        "explanation": validated.explanation,
        "is_non_standard": validated.is_non_standard,
        "grounding_statement": validated.grounding_statement,
    }


def parse_clauses_from_json(json_text: str) -> list[dict]:
    """Parse clause data from AI-generated JSON response."""
    text = json_text.strip()

    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(
            line for line in lines if not line.strip().startswith("```")
        )
        text = text.strip()

    for candidate in (text, _repair_json_array(text)):
        if not candidate:
            continue
        try:
            result = json.loads(candidate)
            if isinstance(result, list):
                validated = [_validate_clause_dict(item) for item in result]
                return [item for item in validated if item is not None]
            if isinstance(result, dict):
                single = _validate_clause_dict(result)
                return [single] if single is not None else []
        except json.JSONDecodeError:
            continue

    objects = re.findall(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", text, re.DOTALL)
    parsed: list[dict] = []
    for obj_str in objects:
        try:
            obj = json.loads(obj_str)
            validated = _validate_clause_dict(obj)
            if validated is not None:
                parsed.append(validated)
        except json.JSONDecodeError:
            continue
    return parsed


def _repair_json_array(text: str) -> str | None:
    """Attempt to repair truncated or malformed JSON arrays."""
    start = text.find("[")
    if start == -1:
        return None
    fragment = text[start:]
    fragment = re.sub(r",\s*$", "", fragment.rstrip())
    if not fragment.endswith("]"):
        fragment += "]"
    return fragment


def reconcile_clauses(
    segments: list[ClauseSegment],
    llm_clauses: list[dict],
) -> list[dict]:
    """Align LLM output to structurally parsed segments.

    Structural segments define the authoritative clause count and text.
    """
    reconciled: list[dict] = []

    for idx, segment in enumerate(segments):
        llm = llm_clauses[idx] if idx < len(llm_clauses) else {}

        reconciled.append({
            "clause_title": llm.get("clause_title") or segment.title or f"Section {segment.section_ref}",
            "clause_type": llm.get("clause_type", "standard"),
            "original_text": segment.text,
            "explanation": llm.get("explanation", "This clause is part of the agreement."),
            "is_non_standard": bool(llm.get("is_non_standard", False)),
            "grounding_statement": llm.get(
                "grounding_statement",
                f"This is based on section {segment.section_ref} of the document.",
            ),
        })

    return reconciled
