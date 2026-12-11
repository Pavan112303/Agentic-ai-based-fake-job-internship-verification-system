import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient
from PIL import Image

import server
from touchstone.preprocessing import MAX_UPLOAD_BYTES, ExtractionError, ExtractionResult
from test_preprocessing import make_png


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

    def post_images(self, files):
        return self.client.post(
            "/api/extract/images",
            files=[("files", (name, content, "application/octet-stream")) for name, content in files],
        )

    def test_batch_uses_config_limits_and_preserves_ocr_order(self):
        limits = self.client.get("/api/config").json()["image_limits"]
        self.assertEqual(limits, {
            "max_files": 5, "max_file_bytes": 5 * 1024**2, "max_total_bytes": 15 * 1024**2,
        })
        image = make_png()
        for count in (1, 2, 5):
            with self.subTest(count=count):
                texts = [f"Internship details for position {index}" for index in range(1, count + 1)]
                with patch("touchstone.preprocessing._ocr_image", side_effect=texts) as ocr:
                    response = self.post_images([(f"{i}.png", image) for i in range(count)])
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["text"], "\n\n".join(
                    f"Image {index}:\n{text}" for index, text in enumerate(texts, 1)
                ))
                self.assertEqual([row["text"] for row in response.json()["results"]], texts)
                self.assertEqual(ocr.call_count, count)

    def test_batch_rejects_count_and_size_before_starting_ocr(self):
        cases = [
            ([(f"{i}.png", b"small") for i in range(6)], 422),
            ([("oversized.png", b"x" * (5 * 1024**2 + 1))], 413),
            ([(f"{i}.png", b"x" * (4 * 1024**2)) for i in range(4)], 413),
            ([(f"{i}.png", b"x" * (3 * 1024**2 + 1)) for i in range(5)], 413),
        ]
        with patch("touchstone.preprocessing._ocr_image") as ocr:
            for files, expected in cases:
                with self.subTest(expected=expected, count=len(files)):
                    response = self.post_images(files)
                    self.assertEqual(response.status_code, expected)
                    self.assertFalse(response.json()["success"])
        ocr.assert_not_called()

    def test_batch_request_limit_applies_to_streamed_bodies(self):
        chunk = b"x" * (1024 * 1024)
        response = self.client.post(
            "/api/extract/images",
            content=(chunk for _ in range(16)),
            headers={"Content-Type": "multipart/form-data; boundary=batch"},
        )
        self.assertEqual(response.status_code, 413)
        self.assertIn("request exceeds", response.json()["error"])

    def test_frontend_entrypoints_do_not_replace_api_responses(self):
        with tempfile.TemporaryDirectory() as tmp:
            frontend = Path(tmp)
            (frontend / "index.html").write_text("<title>HireGuard AI</title>", encoding="utf-8")
            with patch.object(server, "WEB", frontend):
                for route in ("/", "/verify", "/history"):
                    self.assertIn("<title>HireGuard AI</title>", self.client.get(route).text)
                self.assertEqual(self.client.get("/api/config").status_code, 200)
                self.assertEqual(self.client.get("/api/invalid").status_code, 404)

    def test_batch_returns_partial_results_and_rejects_unsupported_content(self):
        image = make_png()
        with patch("touchstone.preprocessing._ocr_image", return_value="Recruiter and internship details") as ocr:
            response = self.post_images([
                ("first.png", image), ("broken.png", b"corrupt"),
                ("offer.pdf", digital_offer_pdf()), ("offer.png", digital_offer_pdf()), ("offer.gif", image),
            ])
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual([row["success"] for row in payload["results"]], [True, False, False, False, False])
        self.assertEqual(len(payload["warnings"]), 4)
        self.assertEqual(payload["text"], "Image 1:\nRecruiter and internship details")
        ocr.assert_called_once()

    def test_batch_reports_blank_image_and_unavailable_ocr(self):
        with patch("touchstone.preprocessing._ocr_image", side_effect=[
            "", ExtractionError("Image text extraction is temporarily unavailable.", 503),
        ]):
            response = self.post_images([("blank.png", make_png()), ("second.png", make_png())])
        self.assertFalse(response.json()["success"])
        self.assertEqual(response.json()["text"], "")
        self.assertIn("readable text", response.json()["results"][0]["error"])
        self.assertIn("temporarily unavailable", response.json()["results"][1]["error"])

    def test_batch_stops_extracting_after_total_deadline(self):
        def consume_budget(*args, **kwargs):
            time.sleep(0.06)
            raise ExtractionError("OCR took too long.")

        files = [(f"{i}.png", make_png()) for i in range(2)]
        with patch("server.IMAGE_BATCH_TIMEOUT_SECONDS", 0.05):
            with patch("server.extract_upload", side_effect=consume_budget) as extract:
                response = self.post_images(files)
        extract.assert_called_once()
        self.assertIn("took too long", response.json()["results"][0]["error"])
        self.assertIn("batch reached its time limit", response.json()["results"][1]["error"])

    def test_batch_returns_text_over_investigation_limit_without_truncation(self):
        text = "Recruiter and internship details. " * 150
        with patch("touchstone.preprocessing._ocr_image", return_value=text):
            response = self.post_images([("one.png", make_png()), ("two.png", make_png())])
        combined = response.json()["text"]
        self.assertGreater(len(combined), 8000)
        self.assertEqual(combined, f"Image 1:\n{text}\n\nImage 2:\n{text}")
        investigation = self.client.post("/api/investigate", json={"offer": combined, "input_type": "image"})
        self.assertEqual(investigation.status_code, 422)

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
