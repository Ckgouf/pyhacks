from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import httpx
from pypdf import PdfReader, PdfWriter


BACKEND_DIR = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _make_pdf(path: Path, pages: int = 3) -> Path:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def _make_encrypted_pdf(path: Path) -> Path:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret123")
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def _stream_until_done(client: httpx.Client, base_url: str, job_id: str) -> tuple[list[str], dict]:
    events: list[str] = []
    terminal_payload: dict = {}
    current_event = "message"

    with client.stream("GET", f"{base_url}/api/jobs/{job_id}/events", timeout=30.0) as resp:
        assert resp.status_code == 200
        for raw_line in resp.iter_lines():
            line = raw_line.strip()
            if not line or line.startswith(":"):
                continue
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
                events.append(current_event)
            elif line.startswith("data:"):
                data = json.loads(line.split(":", 1)[1].strip())
                if current_event in ("complete", "error"):
                    terminal_payload = data
                    break

    return events, terminal_payload


def test_real_uvicorn_lifecycle_and_all_three_tools(tmp_path: Path) -> None:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"

    proc = subprocess.Popen(
        [sys.executable, "run_server.py", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    try:
        with httpx.Client(timeout=10.0) as client:
            # 1. Wait for /health just like Tauri does
            ready = False
            for _ in range(80):
                try:
                    r = client.get(f"{base_url}/health")
                    if r.status_code == 200 and r.json()["status"] == "ok":
                        ready = True
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            assert ready, "FastAPI backend did not pass /health in time"

            # Verify CORS allows Tauri webview origin
            cors_resp = client.options(
                f"{base_url}/api/tools",
                headers={
                    "Origin": "http://tauri.localhost",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert cors_resp.headers.get("access-control-allow-origin") == "http://tauri.localhost"

            # 2. Encrypted PDF inspection rejects cleanly
            enc_pdf = _make_encrypted_pdf(tmp_path / "locked.pdf")
            enc_info = client.post(
                f"{base_url}/api/inspect/pdf",
                json={"path": str(enc_pdf)},
            ).json()
            assert enc_info["is_encrypted"] is True
            assert enc_info["error"] is not None

            # 3. Merge PDFs over live HTTP + SSE
            merge_dir = tmp_path / "merge_src"
            merge_dir.mkdir()
            _make_pdf(merge_dir / "part10.pdf", pages=2)
            _make_pdf(merge_dir / "part2.pdf", pages=3)
            run_merge = client.post(
                f"{base_url}/api/tools/merge_pdfs/run",
                json={"params": {"inputs": [str(merge_dir)], "natural_sort_folders": True}},
            ).json()
            events, payload = _stream_until_done(client, base_url, run_merge["job_id"])
            assert "complete" in events
            assert payload["status"] == "succeeded"
            merged_pdf = Path(payload["result"]["output_paths"][0])
            assert merged_pdf.exists()
            assert len(PdfReader(str(merged_pdf)).pages) == 5

            # 4. Extract Page Range over live HTTP + SSE
            run_extract = client.post(
                f"{base_url}/api/tools/pdf_page_extractor/run",
                json={
                    "params": {
                        "pdf_path": str(merged_pdf),
                        "start_page": 2,
                        "end_page": 4,
                    }
                },
            ).json()
            events, payload = _stream_until_done(client, base_url, run_extract["job_id"])
            assert "complete" in events
            extracted_pdf = Path(payload["result"]["output_paths"][0])
            assert extracted_pdf.name == "merged_pages_2-4.pdf"
            assert len(PdfReader(str(extracted_pdf)).pages) == 3

            # 5. PDF -> Word over live HTTP + SSE
            run_word = client.post(
                f"{base_url}/api/tools/pdf_to_word/run",
                json={"params": {"pdf_path": str(extracted_pdf)}},
            ).json()
            events, payload = _stream_until_done(client, base_url, run_word["job_id"])
            assert "complete" in events
            docx_path = Path(payload["result"]["output_paths"][0])
            assert docx_path.name == "merged_pages_2-4_converted.docx"
            assert docx_path.exists()
            assert zipfile.is_zipfile(docx_path)

            # 6. Clean /api/shutdown terminates uvicorn promptly
            shutdown_resp = client.post(f"{base_url}/api/shutdown")
            assert shutdown_resp.status_code == 200

        exit_code = proc.wait(timeout=10)
        assert exit_code is not None
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
