import unittest
from io import BytesIO
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

import pymupdf
import pytesseract
from PIL import Image

from touchstone import preprocessing


def make_pdf(pages: list[str], *, password: str = "") -> bytes:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    options = {}
    if password:
        options = {
            "encryption": pymupdf.PDF_ENCRYPT_AES_256,
            "owner_pw": "owner",
            "user_pw": password,
        }
    return document.tobytes(**options)


def make_png() -> bytes:
    image = Image.new("RGB", (640, 320), "white")
    output = BytesIO()
    image.save(output, format="PNG")
    image.close()
    return output.getvalue()


class PreprocessingTests(unittest.TestCase):
    def test_normalize_text_preserves_lines_and_collapses_blank_runs(self) -> None:
        self.assertEqual(
            preprocessing.normalize_text("Recruiter: hr@example.test\r\nRole\r\n\r\n\r\nDeadline"),
            "Recruiter: hr@example.test\nRole\n\nDeadline",
        )

    def test_image_ocr_returns_editable_text_and_image_metadata(self) -> None:
        with patch.object(
            preprocessing,
            "_ocr_image",
            return_value="Recruiter: hr@example.test\nRole: Data Analyst Intern",
        ):
            result = preprocessing.extract_upload(make_png(), "offer.PNG")

        self.assertEqual(result.file_type, "image/png")
        self.assertIsNone(result.page_count)
        self.assertEqual(result.method, "ocr")
        self.assertIn("hr@example.test", result.text)

    def test_missing_tesseract_returns_safe_availability_error(self) -> None:
        with patch.object(preprocessing, "_find_tesseract", return_value=None):
            with patch.object(
                pytesseract,
                "image_to_string",
                side_effect=pytesseract.pytesseract.TesseractNotFoundError(),
            ):
                with self.assertRaisesRegex(preprocessing.ExtractionError, "temporarily unavailable"):
                    preprocessing.extract_upload(make_png(), "offer.png")

    def test_missing_english_language_data_is_an_availability_error(self) -> None:
        with patch.object(pytesseract, "image_to_string", side_effect=pytesseract.TesseractError(
            1, "Error opening data file /internal/path/eng.traineddata"
        )):
            with self.assertRaisesRegex(preprocessing.ExtractionError, "temporarily unavailable") as error:
                preprocessing.extract_upload(make_png(), "offer.png")
        self.assertEqual(error.exception.status_code, 503)
        self.assertNotIn("/internal/path", str(error.exception))

    def test_ocr_timeout_returns_clear_error(self) -> None:
        with patch.object(pytesseract, "image_to_string", side_effect=RuntimeError("Tesseract timeout")):
            with self.assertRaisesRegex(preprocessing.ExtractionError, "took too long"):
                preprocessing.extract_upload(make_png(), "offer.png")

    def test_tesseract_is_discovered_in_default_windows_install_location(self) -> None:
        with patch.object(preprocessing.sys, "platform", "win32"):
            with patch.object(preprocessing.shutil, "which", return_value=None):
                with patch.dict(
                    preprocessing.os.environ,
                    {"ProgramW6432": r"C:\Program Files"},
                ):
                    with patch.object(Path, "is_file", return_value=True):
                        self.assertEqual(
                            str(PureWindowsPath(preprocessing._find_tesseract())),
                            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                        )

    def test_extracted_text_limit_is_an_error_not_a_truncation(self) -> None:
        extracted = "Complete recruiter contact hr@example.test and role details."
        with patch.object(preprocessing, "_ocr_image", return_value=extracted):
            with patch.object(preprocessing, "MAX_EXTRACTED_CHARS", 10):
                with self.assertRaisesRegex(preprocessing.ExtractionError, "character processing limit"):
                    preprocessing.extract_upload(make_png(), "offer.png")

    def test_image_requires_actual_supported_content(self) -> None:
        with self.assertRaisesRegex(preprocessing.ExtractionError, "corrupted|decoded"):
            preprocessing.extract_upload(b"not an image", "offer.png")

    def test_digital_pdf_extracts_page_order_and_text(self) -> None:
        result = preprocessing.extract_upload(
            make_pdf(["Acme internship offer with recruiter contact hr@acme.example and stipend"]),
            "offer.pdf",
        )

        self.assertEqual(result.file_type, "application/pdf")
        self.assertEqual(result.page_count, 1)
        self.assertEqual(result.method, "text")
        self.assertIn("hr@acme.example", result.text)
        self.assertTrue(result.text.startswith("[Page 1]"))

    def test_mixed_pdf_uses_ocr_only_for_scanned_pages(self) -> None:
        pdf = make_pdf(["Digital internship offer contact hr@acme.example, please apply soon.", ""])
        with patch.object(preprocessing, "_ocr_image", return_value="Scanned deadline: June 30"):
            result = preprocessing.extract_upload(pdf, "mixed.pdf")

        self.assertEqual(result.method, "mixed")
        self.assertEqual(result.page_count, 2)
        self.assertLess(result.text.index("[Page 1]"), result.text.index("[Page 2]"))
        self.assertIn("Scanned deadline: June 30", result.text)

    def test_scanned_pdf_uses_ocr(self) -> None:
        with patch.object(preprocessing, "_ocr_image", return_value="Scanned offer with recruiter details"):
            result = preprocessing.extract_upload(make_pdf([""]), "scanned.pdf")

        self.assertEqual(result.method, "ocr")
        self.assertIn("Scanned offer with recruiter details", result.text)

    def test_page_limit_is_enforced(self) -> None:
        with patch.object(preprocessing, "MAX_PDF_PAGES", 1):
            with self.assertRaisesRegex(preprocessing.ExtractionError, "limit is 1"):
                preprocessing.extract_upload(make_pdf(["", ""]), "many-pages.pdf")

    def test_encrypted_pdf_is_rejected(self) -> None:
        with self.assertRaisesRegex(preprocessing.ExtractionError, "password-protected"):
            preprocessing.extract_upload(make_pdf(["Offer details"], password="secret"), "locked.pdf")

    def test_corrupted_pdf_and_oversized_file_are_rejected(self) -> None:
        with self.assertRaisesRegex(preprocessing.ExtractionError, "corrupted"):
            preprocessing.extract_upload(b"%PDF-corrupt", "broken.pdf")
        with patch.object(preprocessing, "MAX_UPLOAD_BYTES", 2):
            with self.assertRaisesRegex(preprocessing.ExtractionError, "upload limit"):
                preprocessing.extract_upload(b"123", "large.png")

    def test_unsupported_extension_is_rejected(self) -> None:
        with self.assertRaisesRegex(preprocessing.ExtractionError, "Unsupported file type"):
            preprocessing.extract_upload(b"image-bytes", "offer.gif")


if __name__ == "__main__":
    unittest.main()
