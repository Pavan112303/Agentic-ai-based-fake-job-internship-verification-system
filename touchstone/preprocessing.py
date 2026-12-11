"""In-memory text extraction for uploaded job and internship documents."""

from __future__ import annotations

import logging
import os
import re
import shutil
import sys
import time
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePath
from typing import Any


def _positive_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer.") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return parsed


MAX_UPLOAD_BYTES = _positive_int("TOUCHSTONE_MAX_UPLOAD_BYTES", 10 * 1024 * 1024)
MAX_PDF_PAGES = _positive_int("TOUCHSTONE_MAX_PDF_PAGES", 20)
MAX_IMAGE_PIXELS = _positive_int("TOUCHSTONE_MAX_IMAGE_PIXELS", 40_000_000)
MAX_EXTRACTED_CHARS = _positive_int("TOUCHSTONE_MAX_EXTRACTED_CHARS", 250_000)
OCR_TIMEOUT_SECONDS = _positive_int("TOUCHSTONE_OCR_TIMEOUT_SECONDS", 30)
MAX_OCR_SECONDS = _positive_int("TOUCHSTONE_MAX_OCR_SECONDS", 120)
IMAGE_BATCH_MAX_FILES = 5
IMAGE_BATCH_MAX_FILE_BYTES = min(5 * 1024 * 1024, MAX_UPLOAD_BYTES)
IMAGE_BATCH_MAX_TOTAL_BYTES = 15 * 1024 * 1024
IMAGE_BATCH_TIMEOUT_SECONDS = _positive_int("TOUCHSTONE_IMAGE_BATCH_TIMEOUT_SECONDS", 75)
PDF_RENDER_MAX_PIXELS = 12_000_000
PDF_RENDER_MAX_DIMENSION = 3_000
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
_logger = logging.getLogger(__name__)


class ExtractionError(Exception):
    """A safe, user-facing upload or extraction error."""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ExtractionResult:
    text: str
    file_type: str
    page_count: int | None
    method: str
    warnings: list[str]


def normalize_text(text: str) -> str:
    """Normalize line endings and excess blank lines without rewriting content."""
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _load_pillow() -> tuple[Any, Any]:
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        _logger.error("Image extraction unavailable: Pillow dependency missing")
        raise ExtractionError("Image text extraction is temporarily unavailable.", 503) from exc
    return Image, ImageOps


def _open_image(data: bytes, expected_extension: str) -> tuple[Any, str]:
    Image, _ = _load_pillow()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as probe:
                image_format = probe.format
                width, height = probe.size
                if image_format not in {"JPEG", "PNG"}:
                    raise ExtractionError("Only JPEG, JPG and PNG images are supported.")
                if expected_extension not in IMAGE_EXTENSIONS:
                    raise ExtractionError("The filename extension does not match an accepted image format.")
                if (image_format == "JPEG" and expected_extension == ".png") or (
                    image_format == "PNG" and expected_extension in {".jpg", ".jpeg"}
                ):
                    raise ExtractionError("The image content does not match its filename extension.")
                if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                    raise ExtractionError(
                        f"The image dimensions exceed the {MAX_IMAGE_PIXELS:,}-pixel processing limit.",
                        413,
                    )
                probe.verify()
            image = Image.open(BytesIO(data))
            try:
                image.load()
            except Exception:
                image.close()
                raise
        return image, "image/jpeg" if image_format == "JPEG" else "image/png"
    except ExtractionError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ExtractionError("The image dimensions are too large to process.", 413) from exc
    except (OSError, ValueError) as exc:
        raise ExtractionError("The image is corrupted or cannot be decoded.") from exc


def _prepare_image(image: Any) -> Any:
    Image, ImageOps = _load_pillow()
    prepared = ImageOps.exif_transpose(image).convert("L")
    prepared = ImageOps.autocontrast(prepared)
    largest_dimension = max(prepared.size)
    if largest_dimension < 1_200:
        scale = min(2.0, 1_200 / largest_dimension)
        prepared = prepared.resize(
            (round(prepared.width * scale), round(prepared.height * scale)),
            Image.Resampling.LANCZOS,
        )
    return prepared


def _find_tesseract() -> str | None:
    configured = os.getenv("TESSERACT_CMD")
    if configured:
        return configured

    on_path = shutil.which("tesseract")
    if on_path:
        return on_path

    if sys.platform == "win32":
        install_roots = (
            os.getenv("ProgramW6432"),
            os.getenv("ProgramFiles"),
            os.getenv("ProgramFiles(x86)"),
            r"C:\Program Files",
        )
        for root in install_roots:
            if root:
                executable = Path(root) / "Tesseract-OCR" / "tesseract.exe"
                if executable.is_file():
                    return str(executable)
    return None


def _ocr_image(image: Any, timeout: float = OCR_TIMEOUT_SECONDS) -> str:
    unavailable = "Image text extraction is temporarily unavailable. Try again later or paste the offer text."
    try:
        import pytesseract
    except ImportError as exc:
        _logger.error("OCR unavailable: pytesseract dependency missing")
        raise ExtractionError(unavailable, 503) from exc

    pytesseract.pytesseract.tesseract_cmd = _find_tesseract() or "tesseract"
    deadline = time.monotonic() + timeout
    try:
        prepared = _prepare_image(image)
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("OCR preparation exceeded its deadline")
            return normalize_text(
                pytesseract.image_to_string(prepared, lang="eng", config="--psm 6", timeout=remaining)
            )
        finally:
            prepared.close()
    except (pytesseract.pytesseract.TesseractNotFoundError, PermissionError) as exc:
        _logger.error("OCR unavailable: Tesseract executable missing or inaccessible")
        raise ExtractionError(unavailable, 503) from exc
    except pytesseract.pytesseract.TesseractError as exc:
        detail = str(exc).lower()
        if "traineddata" in detail or "could not initialize tesseract" in detail:
            _logger.error("OCR unavailable: Tesseract could not load English language data")
            raise ExtractionError(unavailable, 503) from exc
        _logger.warning("Tesseract could not process an image (exit status %s)", exc.status)
        raise ExtractionError("OCR could not read this image. Try a clearer image.") from exc
    except RuntimeError as exc:
        _logger.warning("OCR exceeded its processing deadline")
        raise ExtractionError("OCR took too long to process this image. Try a smaller or clearer file.") from exc


def _meaningful_text(text: str) -> bool:
    words = re.findall(r"[A-Za-z0-9]{2,}", text)
    return len(text.strip()) >= 20 and len(words) >= 3


def _check_text_limit(text: str) -> None:
    if len(text) > MAX_EXTRACTED_CHARS:
        raise ExtractionError(
            f"Extracted text exceeds the {MAX_EXTRACTED_CHARS:,}-character processing limit. "
            "Use a smaller document or split it into separate files.",
            413,
        )


def _extract_image(data: bytes, extension: str, deadline: float | None) -> ExtractionResult:
    image, file_type = _open_image(data, extension)
    try:
        if deadline is None:
            text = _ocr_image(image)
        else:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ExtractionError("The batch reached its time limit. Retry this image.")
            text = _ocr_image(image, timeout=min(OCR_TIMEOUT_SECONDS, remaining))
    finally:
        image.close()
    if len(text.strip()) < 20:
        raise ExtractionError(
            "Very little readable text was found. The image may be blurry or contain no offer details; "
            "try a clearer image."
        )
    _check_text_limit(text)
    return ExtractionResult(text, file_type, None, "ocr", [])


def _render_pdf_page(page: Any, fitz_module: Any) -> Any:
    rect = page.rect
    width, height = float(rect.width), float(rect.height)
    if width <= 0 or height <= 0:
        raise ExtractionError("A PDF page has invalid dimensions.")
    scale = min(
        2.0,
        PDF_RENDER_MAX_DIMENSION / max(width, height),
        (PDF_RENDER_MAX_PIXELS / (width * height)) ** 0.5,
    )
    pixmap = page.get_pixmap(
        matrix=fitz_module.Matrix(scale, scale),
        colorspace=fitz_module.csRGB,
        alpha=False,
    )
    Image, _ = _load_pillow()
    return Image.open(BytesIO(pixmap.tobytes("png")))


def _extract_pdf(data: bytes) -> ExtractionResult:
    try:
        import pymupdf as fitz
    except ImportError as exc:
        _logger.error("PDF extraction unavailable: PyMuPDF dependency missing")
        raise ExtractionError("PDF text extraction is temporarily unavailable.", 503) from exc

    chunks: list[str] = []
    methods: set[str] = set()
    notices: list[str] = []
    ocr_deadline = time.monotonic() + MAX_OCR_SECONDS
    try:
        document = fitz.open(stream=data, filetype="pdf")
    except (fitz.FileDataError, RuntimeError, ValueError) as exc:
        raise ExtractionError("The PDF is corrupted or cannot be opened.") from exc

    try:
        if document.needs_pass:
            raise ExtractionError("This PDF is password-protected. Remove its password before uploading.")
        page_count = document.page_count
        if page_count == 0:
            raise ExtractionError("The PDF contains no pages.")
        if page_count > MAX_PDF_PAGES:
            raise ExtractionError(
                f"The PDF has {page_count} pages; the limit is {MAX_PDF_PAGES}.",
                413,
            )

        for page_number in range(page_count):
            page = document.load_page(page_number)
            page_text = normalize_text(page.get_text("text", sort=True))
            if _meaningful_text(page_text):
                text, method = page_text, "text"
            else:
                image = _render_pdf_page(page, fitz)
                try:
                    remaining = ocr_deadline - time.monotonic()
                    if remaining <= 0:
                        raise ExtractionError(
                            "PDF OCR exceeded the processing time limit. Try fewer pages or a smaller file.",
                            413,
                        )
                    text = _ocr_image(image, timeout=min(OCR_TIMEOUT_SECONDS, remaining))
                finally:
                    image.close()
                method = "ocr"
                if not text:
                    notices.append(f"No readable text was found on page {page_number + 1}.")
                    continue
            chunks.append(f"[Page {page_number + 1}]\n{text}")
            methods.add(method)
            _check_text_limit("\n\n".join(chunks))
    except (fitz.FileDataError, RuntimeError, ValueError) as exc:
        raise ExtractionError("A PDF page could not be decoded.") from exc
    finally:
        document.close()

    extracted = normalize_text("\n\n".join(chunks))
    readable_chars = sum(len(chunk.split("\n", 1)[-1].strip()) for chunk in chunks)
    if readable_chars < 20:
        raise ExtractionError(
            "Very little readable text was found in the PDF. It may be empty, scanned, or unsupported."
        )
    method = "mixed" if len(methods) > 1 else next(iter(methods))
    return ExtractionResult(extracted, "application/pdf", page_count, method, notices)


def extract_upload(
    data: bytes, filename: str, *, image_deadline: float | None = None
) -> ExtractionResult:
    """Validate actual file contents and extract text without persisting the upload."""
    if not data:
        raise ExtractionError("The uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ExtractionError(
            f"The file exceeds the {MAX_UPLOAD_BYTES / (1024 * 1024):g} MiB upload limit.",
            413,
        )

    extension = PurePath(filename.replace("\\", "/")).suffix.lower()
    if image_deadline is not None:
        if extension not in IMAGE_EXTENSIONS:
            raise ExtractionError("Upload a JPG, JPEG or PNG image.")
        return _extract_image(data, extension, image_deadline)

    if b"%PDF-" in data[:1_024]:
        if extension != ".pdf":
            raise ExtractionError("The PDF content does not match its filename extension.")
        return _extract_pdf(data)

    if extension not in IMAGE_EXTENSIONS:
        raise ExtractionError("Unsupported file type. Upload a JPG, JPEG, PNG or PDF file.")
    return _extract_image(data, extension, image_deadline)
