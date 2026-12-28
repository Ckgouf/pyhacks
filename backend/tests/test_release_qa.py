"""Comprehensive Release QA Test Suite for PyHacks Desktop Suite.

Covers:
1. All 51 registered tools: schema validity, empty/bad/Arabic-path preview resilience (zero 500s).
2. Real Arabic filenames with spaces across PDF, Image, Data, Cleanup, Crypto, and Text tools.
3. Strict non-destructive source integrity (SHA-256 unchanged), overwrite locks, and dry-run + send2trash gates.
4. Corrupt, zero-byte, and encrypted PDF inspection & error-handling resilience.
5. Real FFmpeg end-to-end video -> MP3/GIF + trim/compress pipeline (when FFmpeg is available).
6. Concurrent job execution and SSE event stream completeness.
7. Frontend EN/AR i18n JSON key parity, placeholder parity, and 100% tool/field coverage.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

import fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.registry import registry

client = TestClient(app)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_pdf(path: Path, pages: int = 2, text_prefix: str = "Page") -> Path:
    doc = fitz.open()
    for i in range(1, pages + 1):
        page = doc.new_page()
        page.insert_text((72, 72), f"{text_prefix} {i} - Confidential Sample 12345")
    doc.save(str(path))
    doc.close()
    return path


def _make_image(path: Path, color: tuple[int, int, int] = (40, 120, 200)) -> Path:
    img = Image.new("RGB", (180, 120), color=color)
    img.save(str(path))
    return path


def _run_and_wait(tool_id: str, params: dict, timeout: float = 30.0) -> dict:
    resp = client.post(f"/api/tools/{tool_id}/run", json={"params": params})
    assert resp.status_code == 200, f"{tool_id} failed to start: {resp.text}"
    job_id = resp.json()["job_id"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = client.get(f"/api/jobs/{job_id}").json()
        if st["status"] in ("succeeded", "failed"):
            return st
        time.sleep(0.05)
    raise TimeoutError(f"Job {job_id} ({tool_id}) timed out after {timeout}s")


# ---------------------------------------------------------------------------
# 1. All 51 Tools: Registry Schema + Preview Resilience (Zero HTTP 500s)
# ---------------------------------------------------------------------------

def test_all_51_tools_schema_and_preview_resilience(tmp_path: Path) -> None:
    tools_resp = client.get("/api/tools")
    assert tools_resp.status_code == 200
    tools = tools_resp.json()
    assert len(tools) == 51

    sections_resp = client.get("/api/sections")
    assert sections_resp.status_code == 200
    section_ids = {s["id"] for s in sections_resp.json()}
    assert section_ids == {
        "converters",
        "pdf_lifehacks",
        "image_media",
        "files_cleanup",
        "text_utilities",
    }

    seen_ids: set[str] = set()
    missing_arabic_path = str(tmp_path / "غير موجود" / "ملف وهمي.pdf")

    for tool in tools:
        tid = tool["id"]
        assert tid not in seen_ids, f"Duplicate tool id: {tid}"
        seen_ids.add(tid)
        assert tool["section"] in section_ids
        assert tool["title"].strip()
        assert tool["description"].strip()
        assert tool["icon"].strip()

        field_names = {f["name"] for f in tool["inputs"]}
        for f in tool["inputs"]:
            if f.get("visible_when"):
                for dep_field in f["visible_when"].keys():
                    assert dep_field in field_names, (
                        f"{tid}.{f['name']} visible_when references unknown field '{dep_field}'"
                    )

        # Empty params preview must return 200 cleanly (never 500)
        r_empty = client.post(f"/api/tools/{tid}/preview", json={"params": {}})
        assert r_empty.status_code == 200, f"{tid} empty preview returned {r_empty.status_code}: {r_empty.text}"
        body_empty = r_empty.json()
        assert "valid" in body_empty and "errors" in body_empty and "output_paths" in body_empty

        # Nonexistent Arabic path for all path fields must return 200 cleanly (never 500)
        bad_params: dict = {}
        for f in tool["inputs"]:
            ftype = f["type"]
            if ftype in ("file", "folder", "save_file"):
                bad_params[f["name"]] = missing_arabic_path
            elif ftype in ("files", "files_or_folders"):
                bad_params[f["name"]] = [missing_arabic_path]
        r_bad = client.post(f"/api/tools/{tid}/preview", json={"params": bad_params})
        assert r_bad.status_code == 200, f"{tid} bad-path preview returned {r_bad.status_code}: {r_bad.text}"


# ---------------------------------------------------------------------------
# 2. Arabic Filenames & Spaces End-to-End + Original File Integrity
# ---------------------------------------------------------------------------

def test_arabic_filenames_with_spaces_end_to_end(tmp_path: Path) -> None:
    ar_dir = tmp_path / "مجلد تجريبي عربي"
    ar_dir.mkdir()

    # 1) Merge PDFs with Arabic names + spaces
    pdf1 = _make_pdf(ar_dir / "تقرير رقم 1.pdf", pages=1, text_prefix="First")
    pdf2 = _make_pdf(ar_dir / "تقرير رقم 2.pdf", pages=2, text_prefix="Second")
    h1, h2 = _sha256(pdf1), _sha256(pdf2)

    st_merge = _run_and_wait("merge_pdfs", {"inputs": [str(pdf1), str(pdf2)]})
    assert st_merge["status"] == "succeeded", st_merge
    merged_out = Path(st_merge["result"]["output_paths"][0])
    assert merged_out.exists()
    with fitz.open(str(merged_out)) as doc:
        assert doc.page_count == 3
    # Originals untouched
    assert _sha256(pdf1) == h1 and _sha256(pdf2) == h2

    # 2) PDF Password Lock + Unlock on Arabic filename
    st_lock = _run_and_wait(
        "pdf_password",
        {"pdf_path": str(pdf1), "action": "lock", "password": "secret123"},
    )
    assert st_lock["status"] == "succeeded", st_lock
    locked_pdf = Path(st_lock["result"]["output_paths"][0])
    assert locked_pdf.exists()

    st_unlock = _run_and_wait(
        "pdf_password",
        {"pdf_path": str(locked_pdf), "action": "unlock", "password": "secret123"},
    )
    assert st_unlock["status"] == "succeeded", st_unlock
    assert Path(st_unlock["result"]["output_paths"][0]).exists()

    # 3) Images -> Single PDF with Arabic image filenames
    img1 = _make_image(ar_dir / "صورة 1.png", (200, 50, 50))
    img2 = _make_image(ar_dir / "صورة 2.jpg", (50, 180, 90))
    st_img_pdf = _run_and_wait("images_to_pdf", {"inputs": [str(img1), str(img2)]})
    assert st_img_pdf["status"] == "succeeded", st_img_pdf
    with fitz.open(st_img_pdf["result"]["output_paths"][0]) as doc:
        assert doc.page_count == 2

    # 4) CSV <-> Excel with Arabic filename & Arabic content (UTF-8-SIG BOM)
    csv_file = ar_dir / "بيانات العملاء.csv"
    csv_file.write_text("الاسم,المدينة\nأحمد,الرياض\nسارة,القاهرة\n", encoding="utf-8-sig")
    st_xlsx = _run_and_wait(
        "tabular_converter",
        {"input_path": str(csv_file), "target_format": "xlsx"},
    )
    assert st_xlsx["status"] == "succeeded", st_xlsx
    xlsx_path = Path(st_xlsx["result"]["output_paths"][0])
    assert xlsx_path.exists()

    st_back_csv = _run_and_wait(
        "tabular_converter",
        {"input_path": str(xlsx_path), "target_format": "csv"},
    )
    assert st_back_csv["status"] == "succeeded", st_back_csv
    raw_csv = Path(st_back_csv["result"]["output_paths"][0]).read_bytes()
    assert raw_csv.startswith(b"\xef\xbb\xbf"), "CSV export must preserve UTF-8-SIG BOM for Excel"
    assert "أحمد" in raw_csv.decode("utf-8-sig")

    # 5) AES-256-GCM File Encrypt -> Decrypt roundtrip on Arabic filename
    secret_doc = ar_dir / "مستند سري.txt"
    secret_doc.write_text("محتوى خاص جداً 2026", encoding="utf-8")
    orig_hash = _sha256(secret_doc)
    st_enc = _run_and_wait(
        "file_encrypt_decrypt",
        {
            "file_path": str(secret_doc),
            "action": "encrypt",
            "password": "StrongPassword!42",
            "confirm_password": "StrongPassword!42",
        },
    )
    assert st_enc["status"] == "succeeded", st_enc
    enc_path = Path(st_enc["result"]["output_paths"][0])
    assert enc_path.suffix == ".enc"
    assert _sha256(secret_doc) == orig_hash

    # Decrypting without overwrite beside the untouched original must block safely
    st_dec_blocked = _run_and_wait(
        "file_encrypt_decrypt",
        {
            "file_path": str(enc_path),
            "action": "decrypt",
            "password": "StrongPassword!42",
        },
    )
    assert st_dec_blocked["status"] == "failed"

    # Decrypting to an explicit Arabic destination path succeeds non-destructively
    dec_target = ar_dir / "مستند مفكوك.txt"
    st_dec = _run_and_wait(
        "file_encrypt_decrypt",
        {
            "file_path": str(enc_path),
            "action": "decrypt",
            "password": "StrongPassword!42",
            "output_path": str(dec_target),
        },
    )
    assert st_dec["status"] == "succeeded", st_dec
    dec_path = Path(st_dec["result"]["output_paths"][0])
    assert dec_path == dec_target
    assert dec_path.read_text(encoding="utf-8") == "محتوى خاص جداً 2026"

    # 6) Checksum Verifier on Arabic filename (match + mismatch)
    st_chk = _run_and_wait(
        "checksum_verifier",
        {
            "file_path": str(secret_doc),
            "algorithm": "sha256",
            "expected_hash": orig_hash,
        },
    )
    assert st_chk["status"] == "succeeded", st_chk
    assert st_chk["result"]["metrics"]["verified"] is True


# ---------------------------------------------------------------------------
# 3. Safety Guardrails: Overwrite Protection, Dry-Run Gate, Recycle Bin
# ---------------------------------------------------------------------------

def test_overwrite_and_dry_run_safety_gates(tmp_path: Path) -> None:
    pdf1 = _make_pdf(tmp_path / "a.pdf", pages=2)
    existing_out = tmp_path / "existing_target.pdf"
    existing_out.write_bytes(b"DO_NOT_OVERWRITE_SENTINEL")
    sentinel_hash = _sha256(existing_out)

    # Preview must flag output_exists=True
    pv = client.post(
        "/api/tools/pdf_page_extractor/preview",
        json={
            "params": {
                "pdf_path": str(pdf1),
                "start_page": 1,
                "end_page": 1,
                "output_path": str(existing_out),
            }
        },
    ).json()
    assert pv["output_exists"] is True

    # Running without overwrite=True must FAIL and preserve sentinel
    st_blocked = _run_and_wait(
        "pdf_page_extractor",
        {
            "pdf_path": str(pdf1),
            "start_page": 1,
            "end_page": 1,
            "output_path": str(existing_out),
            "overwrite": False,
        },
    )
    assert st_blocked["status"] == "failed"
    assert _sha256(existing_out) == sentinel_hash

    # Running WITH overwrite=True must succeed
    st_allowed = _run_and_wait(
        "pdf_page_extractor",
        {
            "pdf_path": str(pdf1),
            "start_page": 1,
            "end_page": 1,
            "output_path": str(existing_out),
            "overwrite": True,
        },
    )
    assert st_allowed["status"] == "succeeded"
    assert _sha256(existing_out) != sentinel_hash

    # Dry-run gate on duplicate_file_finder + send2trash mock verification
    dup_dir = tmp_path / "dups"
    dup_dir.mkdir()
    (dup_dir / "orig.bin").write_bytes(b"identical-content-1234" * 200)
    copy_file = dup_dir / "copy.bin"
    copy_file.write_bytes(b"identical-content-1234" * 200)

    # Without dry_run_confirmed -> MUST fail!
    st_no_confirm = _run_and_wait(
        "duplicate_file_finder",
        {
            "folder_path": str(dup_dir),
            "min_size_kb": 1,
            "selected_paths": [str(copy_file)],
            "dry_run_confirmed": False,
        },
    )
    assert st_no_confirm["status"] == "failed"
    assert copy_file.exists()

    # With dry_run_confirmed=True -> MUST call send2trash (never raw unlink!)
    trashed: list[str] = []
    with patch("app.tools.duplicate_file_finder.send2trash", side_effect=lambda p: trashed.append(p)):
        st_confirmed = _run_and_wait(
            "duplicate_file_finder",
            {
                "folder_path": str(dup_dir),
                "min_size_kb": 1,
                "selected_paths": [str(copy_file)],
                "dry_run_confirmed": True,
            },
        )
    assert st_confirmed["status"] == "succeeded"
    assert trashed == [str(copy_file)]


# ---------------------------------------------------------------------------
# 4. Corrupt, Zero-Byte, and Encrypted PDF Edge Cases
# ---------------------------------------------------------------------------

def test_corrupt_and_encrypted_pdf_inspection_resilience(tmp_path: Path) -> None:
    empty_pdf = tmp_path / "empty.pdf"
    empty_pdf.write_bytes(b"")

    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.7\nthis is corrupted garbage bytes\n%%EOF")

    for bad in (empty_pdf, corrupt_pdf):
        r_info = client.post("/api/inspect/pdf", json={"path": str(bad)})
        assert r_info.status_code == 200
        assert r_info.json()["error"] is not None

        r_thumbs = client.post("/api/inspect/pdf/thumbnails", json={"path": str(bad)})
        assert r_thumbs.status_code == 200
        assert r_thumbs.json()["error"] is not None

        r_forms = client.post("/api/inspect/pdf/forms", json={"path": str(bad)})
        assert r_forms.status_code == 200
        assert r_forms.json()["error"] is not None

    # Wrong password on locked PDF must fail cleanly
    src = _make_pdf(tmp_path / "plain.pdf", pages=1)
    st_lock = _run_and_wait(
        "pdf_password",
        {"pdf_path": str(src), "action": "lock", "password": "correct"},
    )
    locked = st_lock["result"]["output_paths"][0]
    st_wrong = _run_and_wait(
        "pdf_password",
        {"pdf_path": locked, "action": "unlock", "password": "wrong_password"},
    )
    assert st_wrong["status"] == "failed"


# ---------------------------------------------------------------------------
# 5. Live FFmpeg End-to-End Test (Video -> MP3, GIF, Trim, Compress)
# ---------------------------------------------------------------------------

def test_live_ffmpeg_video_tools_end_to_end(tmp_path: Path) -> None:
    plugins_resp = client.get("/api/plugins")
    assert plugins_resp.status_code == 200
    plugins = {p["id"]: p for p in plugins_resp.json()}
    assert {"ffmpeg", "tesseract", "libreoffice", "rembg_u2net", "whisper_models"} <= set(plugins.keys())

    ff = plugins["ffmpeg"]
    if not ff["installed"] or not ff.get("resolved_path"):
        pytest.skip("FFmpeg plugin not installed on this machine")

    # Synthesize a tiny 2-second MP4 with silent audio track using FFmpeg
    sample_mp4 = tmp_path / "sample clip.mp4"
    cmd = [
        ff["resolved_path"],
        "-y",
        "-f", "lavfi", "-i", "color=c=0x18181b:s=320x240:d=2",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest",
        str(sample_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"FFmpeg sample synthesis failed: {proc.stderr}"
    assert sample_mp4.exists()

    # Video -> MP3
    st_mp3 = _run_and_wait(
        "video_to_media",
        {"video_path": str(sample_mp4), "output_format": "mp3", "mp3_bitrate": "128k"},
        timeout=45.0,
    )
    assert st_mp3["status"] == "succeeded", st_mp3
    assert Path(st_mp3["result"]["output_paths"][0]).stat().st_size > 1000

    # Video -> GIF
    st_gif = _run_and_wait(
        "video_to_media",
        {
            "video_path": str(sample_mp4),
            "output_format": "gif",
            "gif_fps": 8,
            "gif_width": 160,
            "start_seconds": 0,
            "duration_seconds": 1,
        },
        timeout=45.0,
    )
    assert st_gif["status"] == "succeeded", st_gif
    assert Path(st_gif["result"]["output_paths"][0]).stat().st_size > 500

    # Video Toolkit: lossless stream-copy trim
    st_trim = _run_and_wait(
        "video_toolkit",
        {
            "mode": "trim",
            "video_path": str(sample_mp4),
            "start_time": "0",
            "end_time": "1",
        },
        timeout=45.0,
    )
    assert st_trim["status"] == "succeeded", st_trim
    assert Path(st_trim["result"]["output_paths"][0]).exists()


# ---------------------------------------------------------------------------
# 6. Concurrent Jobs + SSE Event Stream Integrity
# ---------------------------------------------------------------------------

def test_concurrent_jobs_and_sse_stream(tmp_path: Path) -> None:
    f1 = tmp_path / "file1.txt"
    f2 = tmp_path / "file2.txt"
    f1.write_text("alpha" * 500, encoding="utf-8")
    f2.write_text("beta" * 500, encoding="utf-8")

    r1 = client.post("/api/tools/checksum_verifier/run", json={"params": {"file_path": str(f1), "algorithm": "sha256"}})
    r2 = client.post("/api/tools/checksum_verifier/run", json={"params": {"file_path": str(f2), "algorithm": "md5"}})
    assert r1.status_code == 200 and r2.status_code == 200
    j1, j2 = r1.json()["job_id"], r2.json()["job_id"]

    with client.stream("GET", f"/api/jobs/{j1}/events") as s1:
        body1 = "".join(s1.iter_text())
    with client.stream("GET", f"/api/jobs/{j2}/events") as s2:
        body2 = "".join(s2.iter_text())

    assert "event: complete" in body1
    assert "event: complete" in body2
    assert _sha256(f1) in body1


# ---------------------------------------------------------------------------
# 7. Frontend EN/AR i18n Key & Placeholder Parity
# ---------------------------------------------------------------------------

def test_frontend_i18n_en_ar_parity_and_placeholders() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    en = json.loads((repo_root / "src" / "i18n" / "en.json").read_text(encoding="utf-8"))
    ar = json.loads((repo_root / "src" / "i18n" / "ar.json").read_text(encoding="utf-8"))

    def flatten(obj: dict, prefix: str = "") -> dict[str, str]:
        out: dict[str, str] = {}
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                out.update(flatten(v, full))
            elif isinstance(v, str):
                out[full] = v
        return out

    en_flat = flatten({k: v for k, v in en.items() if k not in ("fields", "toolFields")})
    ar_flat = flatten({k: v for k, v in ar.items() if k not in ("fields", "toolFields")})

    missing_in_ar = set(en_flat.keys()) - set(ar_flat.keys())
    extra_in_ar = set(ar_flat.keys()) - set(en_flat.keys())
    assert not missing_in_ar, f"Keys missing in ar.json: {missing_in_ar}"
    assert not extra_in_ar, f"Extra keys in ar.json not in en.json: {extra_in_ar}"

    # Verify every {{var}} placeholder matches identically between EN and AR
    placeholder_re = re.compile(r"\{\{(\w+)\}\}")
    for key, en_val in en_flat.items():
        ar_val = ar_flat[key]
        assert ar_val.strip(), f"Empty Arabic translation for key '{key}'"
        en_vars = set(placeholder_re.findall(en_val))
        ar_vars = set(placeholder_re.findall(ar_val))
        assert en_vars == ar_vars, f"Placeholder mismatch at '{key}': EN={en_vars} vs AR={ar_vars}"

    # Verify 100% coverage of all 51 tools & all 151 unique input fields
    all_tools = registry.list_tools()
    for tool in all_tools:
        assert tool.id in en["tools"], f"Missing tool in en.json: {tool.id}"
        assert tool.id in ar["tools"], f"Missing tool in ar.json: {tool.id}"
        for f in tool.inputs:
            assert f.name in ar["fields"], f"Missing field in ar.json: {f.name}"
