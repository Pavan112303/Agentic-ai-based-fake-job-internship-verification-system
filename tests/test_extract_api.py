import unittest
from io import BytesIO
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient
from PIL import Image

import server
from touchstone.preprocessing import MAX_UPLOAD_BYTES, ExtractionError, ExtractionResult


def digital_offer_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text(
        (72, 72),
        "Acme internship offer. Contact recruiter hr@acme.example for the role details and stipend.",
    )
    return document.tobytes()


class ExtractionApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(server.app)

    def test_pdf_upload_returns_structured_extraction(self) -> None:
        response = self.client.post(
            "/api/extract",
            files={"file": ("offer.pdf", digital_offer_pdf(), "application/pdf")},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["file_type"], "application/pdf")
        self.assertEqual(payload["page_count"], 1)
        self.assertEqual(payload["method"], "text")
        self.assertIn("hr@acme.example", payload["text"])

    def test_multiple_uploads_are_rejected(self) -> None:
        pdf = digital_offer_pdf()
        response = self.client.post(
            "/api/extract",
            files=[
                ("file", ("one.pdf", pdf, "application/pdf")),
                ("file", ("two.pdf", pdf, "application/pdf")),
            ],
        )

        self.assertEqual(response.status_code, 422)
        self.assertFalse(response.json()["success"])

    def test_image_upload_uses_extraction_service_and_returns_metadata(self) -> None:
        image = Image.new("RGB", (64, 64), "white")
        encoded = BytesIO()
        image.save(encoded, format="PNG")
        image.close()
        result = ExtractionResult(
            "Recruiter: hr@acme.example and internship role details",
            "image/png",
            None,
            "ocr",
            [],
        )
        with patch("server.extract_upload", return_value=result):
            response = self.client.post(
                "/api/extract",
                files={"file": ("offer.png", encoded.getvalue(), "image/png")},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["method"], "ocr")
        self.assertIsNone(response.json()["page_count"])

    def test_upload_extraction_error_is_returned_as_structured_error(self) -> None:
        with patch(
            "server.extract_upload",
            side_effect=ExtractionError("Tesseract OCR is not installed.", 503),
        ):
            response = self.client.post(
                "/api/extract",
                files={"file": ("offer.pdf", digital_offer_pdf(), "application/pdf")},
            )

        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.json()["success"])
        self.assertIn("Tesseract OCR", response.json()["error"])

    def test_request_body_size_guard_rejects_oversized_upload(self) -> None:
        payload = b"x" * (MAX_UPLOAD_BYTES + 128 * 1024 + 1)
        response = self.client.post(
            "/api/extract",
            files={"file": ("large.pdf", payload, "application/pdf")},
        )

        self.assertEqual(response.status_code, 413)
        self.assertFalse(response.json()["success"])

    def test_existing_config_and_sample_routes_remain_available(self) -> None:
        config = self.client.get("/api/config")
        sample = self.client.get("/api/samples/genuine")

        self.assertEqual(config.status_code, 200)
        self.assertEqual(config.json()["max_upload_bytes"], MAX_UPLOAD_BYTES)
        self.assertEqual(config.json()["max_pdf_pages"], server.MAX_PDF_PAGES)
        self.assertEqual(sample.status_code, 200)
        self.assertTrue(sample.json()["text"])
        routes = {route.path for route in server.app.routes}
        self.assertIn("/api/investigate", routes)


if __name__ == "__main__":
    unittest.main()
