from __future__ import annotations

import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

from app.main import app


client = TestClient(app)


def _create_sample_pdf(path: Path, num_pages: int = 3, bookmark: str | None = None) -> Path:
    writer = PdfWriter()
    for i in range(num_pages):
        page = writer.add_blank_page(width=612, height=792)
        _ = page
    if bookmark:
        writer.add_outline_item(bookmark, 0)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def _wait_for_job(job_id: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in ("succeeded", "failed"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


def test_health_and_registry() -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["tools_count"] == 51

    sections = client.get("/api/sections").json()
    assert len(sections) == 5

    tools = client.get("/api/tools").json()
    tool_ids = {t["id"] for t in tools}
    assert {"merge_pdfs", "pdf_page_extractor", "pdf_to_word"}.issubset(tool_ids)


def test_inspect_pdf(tmp_path: Path) -> None:
    sample = _create_sample_pdf(tmp_path / "sample.pdf", num_pages=5)
    resp = client.post("/api/inspect/pdf", json={"path": str(sample)})
    assert resp.status_code == 200
    info = resp.json()
    assert info["page_count"] == 5
    assert info["is_encrypted"] is False
    assert info["error"] is None


def test_merge_pdfs_natural_sort_and_non_destructive(tmp_path: Path) -> None:
    folder = tmp_path / "batch"
    folder.mkdir()
    _create_sample_pdf(folder / "doc10.pdf", num_pages=2, bookmark="Doc 10")
    _create_sample_pdf(folder / "doc2.pdf", num_pages=1, bookmark="Doc 2")
    _create_sample_pdf(folder / "doc1.pdf", num_pages=3, bookmark="Doc 1")

    preview_resp = client.post(
        "/api/tools/merge_pdfs/preview",
        json={"params": {"inputs": [str(folder)], "natural_sort_folders": True}},
    )
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert preview["valid"] is True
    assert [Path(p).name for p in preview["resolved_inputs"]] == [
        "doc1.pdf",
        "doc2.pdf",
        "doc10.pdf",
    ]
    expected_out = folder / "merged.pdf"
    assert preview["output_paths"] == [str(expected_out)]
    assert preview["output_exists"] is False

    run_resp = client.post(
        "/api/tools/merge_pdfs/run",
        json={"params": {"inputs": [str(folder)], "natural_sort_folders": True}},
    )
    assert run_resp.status_code == 200
    job_id = run_resp.json()["job_id"]
    done = _wait_for_job(job_id)
    assert done["status"] == "succeeded"
    assert expected_out.exists()

    reader = PdfReader(str(expected_out))
    assert len(reader.pages) == 6
    assert len(reader.outline) >= 3

    # Re-running without overwrite must fail safely without modifying output.
    run_again = client.post(
        "/api/tools/merge_pdfs/run",
        json={"params": {"inputs": [str(folder)], "overwrite": False}},
    )
    done_again = _wait_for_job(run_again.json()["job_id"])
    assert done_again["status"] == "failed"
    assert "already exists" in done_again["error"].lower()

    # Re-running with explicit overwrite succeeds.
    run_overwrite = client.post(
        "/api/tools/merge_pdfs/run",
        json={"params": {"inputs": [str(folder)], "overwrite": True}},
    )
    done_overwrite = _wait_for_job(run_overwrite.json()["job_id"])
    assert done_overwrite["status"] == "succeeded"


def test_pdf_page_extractor_end_to_end(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "book.pdf", num_pages=7)
    original_bytes = src.read_bytes()

    preview = client.post(
        "/api/tools/pdf_page_extractor/preview",
        json={"params": {"pdf_path": str(src), "start_page": 2, "end_page": 5}},
    ).json()
    assert preview["valid"] is True
    expected_out = tmp_path / "book_pages_2-5.pdf"
    assert preview["output_paths"] == [str(expected_out)]

    job_id = client.post(
        "/api/tools/pdf_page_extractor/run",
        json={"params": {"pdf_path": str(src), "start_page": 2, "end_page": 5}},
    ).json()["job_id"]
    done = _wait_for_job(job_id)
    assert done["status"] == "succeeded"
    assert expected_out.exists()
    assert len(PdfReader(str(expected_out)).pages) == 4
    # Original PDF untouched.
    assert src.read_bytes() == original_bytes


def test_pdf_to_word_end_to_end_and_sse(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "report.pdf", num_pages=2)
    original_bytes = src.read_bytes()

    preview = client.post(
        "/api/tools/pdf_to_word/preview",
        json={"params": {"pdf_path": str(src)}},
    ).json()
    assert preview["valid"] is True
    expected_out = tmp_path / "report_converted.docx"
    assert preview["output_paths"] == [str(expected_out)]

    job_id = client.post(
        "/api/tools/pdf_to_word/run",
        json={"params": {"pdf_path": str(src)}},
    ).json()["job_id"]
    done = _wait_for_job(job_id, timeout=30.0)
    assert done["status"] == "succeeded"
    assert expected_out.exists()
    assert zipfile.is_zipfile(expected_out)
    assert src.read_bytes() == original_bytes

    # Verify SSE endpoint replays events cleanly for completed jobs.
    with client.stream("GET", f"/api/jobs/{job_id}/events") as stream:
        body = "".join(stream.iter_text())
    assert "event: log" in body
    assert "event: complete" in body
