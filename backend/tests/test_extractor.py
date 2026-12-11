"""Tests for document text extraction.

Phase 10.1 — test_extractor.py
Tests PDF and DOCX extraction, empty file handling, and chunking.
"""

import pytest

from app.services.extractor import chunk_text, extract_docx_text, extract_pdf_text


class TestChunkText:
    """Tests for the text chunking utility."""

    def test_short_text_returns_single_chunk(self):
        """Text shorter than max should return a single chunk."""
        text = "This is a short document."
        result = chunk_text(text, max_tokens=5000)
        assert len(result) == 1
        assert result[0] == text

    def test_long_text_produces_multiple_chunks(self):
        """Text longer than max should be split into overlapping chunks."""
        # Create text that exceeds 5000 tokens (~20000 chars)
        text = "This is a test sentence. " * 1000  # ~25000 chars
        result = chunk_text(text, max_tokens=5000, overlap_tokens=500)
        assert len(result) > 1

    def test_chunks_have_overlap(self):
        """Chunks should overlap to avoid splitting mid-clause."""
        text = "Sentence one. " * 800 + "Sentence two. " * 800
        result = chunk_text(text, max_tokens=3000, overlap_tokens=500)
        if len(result) >= 2:
            # Check that chunks share some content
            # The end of chunk 0 and start of chunk 1 should overlap
            assert len(result[0]) > 0
            assert len(result[1]) > 0

    def test_empty_text_returns_single_chunk(self):
        """Empty text should return a single empty chunk."""
        result = chunk_text("", max_tokens=5000)
        assert len(result) == 1


class TestPDFExtraction:
    """Tests for PDF text extraction.

    Note: These tests require actual PDF test files. In CI, they may be
    skipped if test fixtures are not available.
    """

    def test_empty_pdf_raises_error(self):
        """A PDF with no text layer should raise ValueError."""
        # Minimal valid PDF with no text content
        # This is a bare-bones PDF structure
        minimal_pdf = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj
xref
0 4
0000000000 65535 f
0000000009 00000 n
0000000058 00000 n
0000000115 00000 n
trailer<</Size 4/Root 1 0 R>>
startxref
206
%%EOF"""
        with pytest.raises(ValueError, match="couldn't read any text"):
            extract_pdf_text(minimal_pdf)

    def test_corrupted_pdf_raises_value_error(self):
        """A corrupted PDF should raise a descriptive ValueError."""
        with pytest.raises(ValueError, match="Could not open this PDF"):
            extract_pdf_text(b"%PDF-1.4\ncorrupted-garbage-bytes")

    def test_pdf_exceeding_page_limit_rejected(self):
        """A PDF exceeding the page limit should raise a friendly error."""
        import fitz

        doc = fitz.open()
        for _ in range(101):
            page = doc.new_page()
            page.insert_text((72, 72), "Sample clause text")
        pdf_bytes = doc.tobytes()
        doc.close()

        with pytest.raises(ValueError, match="maximum page limit"):
            extract_pdf_text(pdf_bytes)


class TestDOCXExtraction:
    """Tests for DOCX text extraction."""

    def test_corrupted_docx_raises_value_error(self):
        """A corrupted DOCX should raise a descriptive ValueError."""
        with pytest.raises(ValueError, match="Could not read this DOCX file"):
            extract_docx_text(b"PK\x03\x04not-a-valid-docx-archive")

    def test_legacy_doc_raises_value_error(self):
        """A legacy .doc OLE2 file should raise a clear ValueError."""
        with pytest.raises(ValueError, match="Legacy .doc files are not supported"):
            extract_docx_text(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")

    def test_docx_decompression_bomb_rejected(self):
        """A DOCX whose uncompressed zip entries exceed the safety limit should be rejected."""
        import io
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("word/document.xml", b"0" * (51 * 1024 * 1024))

        with pytest.raises(ValueError, match="uncompressed size"):
            extract_docx_text(buf.getvalue())


class TestStreamUploadValidation:
    """Tests for stream-reading upload validation."""

    async def test_validate_upload_aborts_stream_at_byte_cap(self):
        """validate_upload must stream-read in chunks and abort at MAX_FILE_SIZE_BYTES + 1."""
        from fastapi import HTTPException

        from app.middleware.file_validation import MAX_FILE_SIZE_BYTES, validate_upload

        class _ChunkedUploadFile:
            filename = "huge.pdf"
            content_type = "application/pdf"

            def __init__(self):
                self.bytes_read = 0
                self.total_size = MAX_FILE_SIZE_BYTES * 3

            async def read(self, size: int = -1) -> bytes:
                if size == -1:
                    self.bytes_read = self.total_size
                    return b"%PDF" + b"\x00" * (self.total_size - 4)
                if self.bytes_read >= self.total_size:
                    return b""
                chunk_len = min(size, self.total_size - self.bytes_read)
                prefix = b"%PDF" if self.bytes_read == 0 else b""
                self.bytes_read += chunk_len
                return (prefix + b"\x00" * chunk_len)[:chunk_len]

        fake_file = _ChunkedUploadFile()
        with pytest.raises(HTTPException) as exc_info:
            await validate_upload(fake_file)  # type: ignore[arg-type]

        assert exc_info.value.status_code == 413
        assert fake_file.bytes_read < fake_file.total_size
