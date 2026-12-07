"""The Thermal web UI's JSON API (web_app.py), on a temporary database.

Uses plain-text receipts so OCR isn't needed; the spaCy and sentence-transformer
models are real, as in test_dms.py.
"""

import json
import uuid

import pytest
from tornado.testing import AsyncHTTPTestCase

import web_app
from test_dms import IPOH_RECEIPT, KL_RECEIPT


@pytest.fixture(scope="class")
def temp_db(request, tmp_path_factory):
    folder = tmp_path_factory.mktemp("web")
    request.cls.folder = folder
    web_app.init_dms(folder / "dms.sqlite3")
    for name, text in [("kl.txt", KL_RECEIPT), ("ipoh.txt", IPOH_RECEIPT)]:
        (folder / name).write_text(text, encoding="utf-8")
        web_app.dms.ingest(folder / name)


@pytest.mark.usefixtures("temp_db")
class TestApi(AsyncHTTPTestCase):
    def get_app(self):
        return web_app.make_app()

    def get_json(self, url, **kwargs):
        response = self.fetch(url, **kwargs)
        return response.code, json.loads(response.body)

    def test_status_lists_labels_and_documents(self):
        code, status = self.get_json("/api/status")
        assert code == 200
        assert status["n_docs"] == 2
        assert set(status["labels"]) >= {"ORG", "LOC", "DATE", "MONEY"}
        # a database outside the project: only its name is shown, and it isn't Streamlit's
        assert status["db"] == "dms.sqlite3"
        assert status["db_is_streamlits"] is False

    def test_documents_have_key_fields(self):
        _, docs = self.get_json("/api/documents")
        kl = next(d for d in docs if d["filename"] == "kl.txt")
        assert kl["fields"]["company"] == "MUTIARA MART SDN BHD"
        assert kl["total_value"] == 39.80
        assert kl["date_iso"] == "2026-11-03"
        assert kl["kind"] == "text" and not kl["has_original"]

    def test_document_segments_rebuild_the_text(self):
        _, docs = self.get_json("/api/documents")
        _, doc = self.get_json(f"/api/documents/{docs[0]['id']}")
        assert "".join(s["t"] for s in doc["segments"]) == doc["text"]
        assert any(s.get("label") == "ORG" for s in doc["segments"])

    def test_exact_search_marks_the_match(self):
        code, result = self.get_json("/api/search?q=Kuala%20Lumpur")
        assert code == 200 and result["match_type"] == "exact"
        hit = result["hits"][0]
        assert hit["filename"] == "kl.txt"
        assert any(s.get("match") and s["t"] == "KUALA LUMPUR" for s in hit["segments"])

    def test_fuzzy_search_has_an_orbit(self):
        _, result = self.get_json("/api/search?q=Kuala%20Lumpr")
        assert result["match_type"] == "fuzzy"
        assert result["orbit"][0]["entity"] == "kuala lumpur"
        assert 0 < result["orbit"][0]["score"] <= 1

    def test_similar_search_falls_back_to_another_place(self):
        _, result = self.get_json("/api/search?q=Johor%20Bahru")
        assert result["match_type"] == "similar"
        assert result["guessed_label"] == "LOC"
        assert all(t["label"] == "LOC" for t in result["terms"])
        assert result["orbit"] and all(o["label"] == "LOC" for o in result["orbit"])

    def test_bad_search_requests_are_refused(self):
        assert self.fetch("/api/search?q=").code == 400
        assert self.fetch("/api/search?q=x&label=NOPE").code == 400

    def test_correcting_a_total_is_validated_and_saved(self):
        _, docs = self.get_json("/api/documents")
        doc_id = next(d["id"] for d in docs if d["filename"] == "ipoh.txt")
        bad = self.fetch(f"/api/documents/{doc_id}/fields", method="POST", body=json.dumps({"total": "abc"}))
        assert bad.code == 400
        code, doc = self.get_json(f"/api/documents/{doc_id}/fields", method="POST",
                                  body=json.dumps({"total": "RM 17"}))
        assert code == 200 and doc["fields"]["total"] == "17.00" and doc["edited"] == ["total"]
        _, doc = self.get_json(f"/api/documents/{doc_id}/fields", method="POST", body=json.dumps({}))
        assert doc["edited"] == []

    def test_upload_ingests_a_text_file_and_refuses_other_types(self):
        boundary = uuid.uuid4().hex
        parts = []
        for name, data in [("upload_test.txt", KL_RECEIPT), ("notes.docx", "x")]:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                         f'filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n{data}\r\n')
        body = "".join(parts) + f"--{boundary}--\r\n"
        original_uploads = web_app.UPLOADS
        web_app.UPLOADS = self.folder / "uploads"
        try:
            code, result = self.get_json("/api/upload", method="POST", body=body.encode(),
                                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        finally:
            web_app.UPLOADS = original_uploads
        assert code == 200
        assert [d["filename"] for d in result["added"]] == ["upload_test.txt"]
        assert result["failed"][0]["name"] == "notes.docx"
        self.fetch(f"/api/documents/{result['added'][0]['id']}", method="DELETE")
        _, status = self.get_json("/api/status")
        assert status["n_docs"] == 2

    def test_original_of_a_text_file_is_not_found(self):
        _, docs = self.get_json("/api/documents")
        assert self.fetch(f"/api/documents/{docs[0]['id']}/original").code == 404

    def test_evaluation_runs_load(self):
        _, runs = self.get_json("/api/eval")
        if not runs["runs"]:
            pytest.skip("no results/ files")
        code, run = self.get_json(f"/api/eval/{runs['default']}")
        assert code == 200 and run["fields"] and run["overall"]
        assert self.fetch("/api/eval/not_a_run").code == 404

    def test_page_is_served(self):
        response = self.fetch("/")
        assert response.code == 200 and b"Thermal" in response.body
