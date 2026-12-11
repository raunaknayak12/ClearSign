"""Document analysis router — POST /api/v1/analyse.

Phase 6.4 — SSE streaming endpoint that:
1. Receives file upload (multipart/form-data)
2. Validates file (type, size, magic bytes)
3. Extracts text (PDF/DOCX)
4. Classifies document type
5. Segments clauses structurally (deterministic)
6. Streams clause-by-clause breakdown via SSE

All processing is in-memory. No file content is persisted.
"""

import io
import json
import logging

from fastapi import APIRouter, File, Response, UploadFile
from fastapi.responses import StreamingResponse

from ..middleware.file_validation import validate_upload
from ..models.enums import ClauseType
from ..models.request import ReportRequest
from ..models.response import ClauseCard
from ..prompts.breakdown import get_breakdown_prompt
from ..services.classifier import classify_document
from ..services.clause_reconciler import parse_clauses_from_json, reconcile_clauses
from ..services.clause_segmenter import chunk_segments, segment_clauses
from ..services.extractor import DocumentExtractionError, extract_text
from ..services.groq_client import LLMServiceError, stream_breakdown
from ..services.pdf_generator import generate_report_pdf

logger = logging.getLogger(__name__)

router = APIRouter()


def _validate_clause_type(clause_type_str: str) -> str:
    """Validate and normalise clause type string against the enum."""
    try:
        return ClauseType(clause_type_str.lower()).value
    except ValueError:
        return ClauseType.STANDARD.value


def _format_sse(event: str, data: str, event_id: str | None = None) -> str:
    """Format a Server-Sent Event string."""
    lines = []
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {data}")
    lines.append("")
    return "\n".join(lines) + "\n"


@router.post("/analyse")
async def analyse_document(file: UploadFile = File(...)):
    """Analyse an uploaded document and stream clause breakdown via SSE."""
    file_bytes, file_type = await validate_upload(file)

    async def generate_sse():
        try:
            try:
                analysis = extract_text(file_bytes, file_type)
            except DocumentExtractionError as e:
                yield _format_sse("error", json.dumps({"code": e.code, "message": str(e)}))
                yield _format_sse("done", "{}")
                return
            except ValueError as e:
                yield _format_sse("error", json.dumps({"code": "unsupported_file", "message": str(e)}))
                yield _format_sse("done", "{}")
                return

            doc_type_result = await classify_document(analysis.raw_text)

            yield _format_sse(
                "progress",
                json.dumps({
                    "percent": 5,
                    "message": "Document classified",
                    "document_type": doc_type_result.document_type,
                    "confidence": doc_type_result.confidence,
                }),
            )

            # Deterministic structural segmentation — same text always yields same count
            segments = segment_clauses(analysis.raw_text)
            if not segments:
                yield _format_sse(
                    "error",
                    json.dumps({
                        "message": "We couldn't identify any clauses in this document. Please check the file format."
                    }),
                )
                yield _format_sse("done", "{}")
                return

            logger.info(
                "Structurally segmented %d clauses from document (%d chars)",
                len(segments),
                analysis.char_count,
            )

            segment_chunks = chunk_segments(segments)
            total_chunks = len(segment_chunks)
            final_clauses: list[ClauseCard] = []
            clause_counter = 0
            total_segments = len(segments)

            for chunk_idx, chunk_segments_list in enumerate(segment_chunks):
                if total_chunks > 1:
                    yield _format_sse(
                        "progress",
                        json.dumps({
                            "percent": int(10 + (chunk_idx / total_chunks) * 80),
                            "message": f"Processing section {chunk_idx + 1} of {total_chunks}...",
                        }),
                    )

                prompt = get_breakdown_prompt(chunk_segments_list, doc_type_result.document_type)

                full_response = ""
                async for token in stream_breakdown(prompt):
                    full_response += token

                llm_clauses = parse_clauses_from_json(full_response)
                reconciled = reconcile_clauses(chunk_segments_list, llm_clauses)

                if len(llm_clauses) != len(chunk_segments_list):
                    logger.warning(
                        "LLM returned %d clauses for %d segments in chunk %d — reconciled to structural count",
                        len(llm_clauses),
                        len(chunk_segments_list),
                        chunk_idx + 1,
                    )

                for clause_data in reconciled:
                    clause_counter += 1
                    clause_id = f"clause_{clause_counter}"

                    clause = ClauseCard(
                        clause_id=clause_id,
                        clause_title=clause_data.get("clause_title", f"Clause {clause_counter}"),
                        clause_type=_validate_clause_type(
                            clause_data.get("clause_type", "standard")
                        ),
                        original_text=clause_data.get("original_text", ""),
                        explanation=clause_data.get("explanation", ""),
                        is_non_standard=clause_data.get("is_non_standard", False),
                        grounding_statement=clause_data.get("grounding_statement"),
                    )

                    yield _format_sse(
                        "clause",
                        clause.model_dump_json(),
                        event_id=clause_id,
                    )

                    progress_percent = min(
                        int(10 + (clause_counter / total_segments) * 85),
                        95,
                    )
                    yield _format_sse(
                        "progress",
                        json.dumps({
                            "percent": progress_percent,
                            "clauses_received": clause_counter,
                        }),
                    )

                    final_clauses.append(clause)

            final_count = len(final_clauses)

            yield _format_sse(
                "progress",
                json.dumps({
                    "percent": 100,
                    "clauses_received": final_count,
                    "message": f"Analysis complete — {final_count} clauses covered",
                }),
            )
            yield _format_sse("done", json.dumps({"total_clauses": final_count}))


        except LLMServiceError as e:
            logger.warning("LLM service error during document analysis (%s): %s", e.code, e)
            yield _format_sse("error", json.dumps({"code": e.code, "message": str(e)}))
            yield _format_sse("done", "{}")

        except Exception as exc:
            logger.exception("Error during document analysis (%s)", type(exc).__name__)
            yield _format_sse(
                "error",
                json.dumps({
                    "code": "analysis_failed",
                    "message": "Something went wrong while reading your document. Please try again."
                }),
            )
            yield _format_sse("done", "{}")

    return StreamingResponse(
        generate_sse(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/report")
async def generate_report(request: ReportRequest):
    """Generate a PDF report from the list of analyzed clauses and stream it back.

    Stateless and runs fully in-memory.
    """
    try:
        # Create an in-memory bytes stream
        pdf_buffer = io.BytesIO()

        # We need to construct the dictionary that the PDF generator expects
        # { "document_type": ..., "clauses": [ ... ] }
        report_data = {
            "document_type": request.document_type,
            "clauses": [clause.model_dump() for clause in request.clauses]
        }

        generate_report_pdf(report_data, pdf_buffer)

        pdf_bytes = pdf_buffer.getvalue()
        pdf_buffer.close()

        # Return as a direct response with Content-Length automatically set
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": "attachment; filename=clearsign-report.pdf",
                "Cache-Control": "no-cache",
            }
        )
    except Exception as e:
        logger.exception("Failed to generate PDF report")
        from fastapi import HTTPException
        raise HTTPException(status_code=500, detail="Could not generate PDF report. Please try again.") from e


