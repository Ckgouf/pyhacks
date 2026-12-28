from __future__ import annotations

import hashlib
import time
from pathlib import Path

import fitz
import openpyxl
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pptx import Presentation

from app.main import app


client = TestClient(app)


def _run_job(tool_id: str, params: dict, timeout: float = 30.0) -> dict:
    resp = client.post(f"/api/tools/{tool_id}/run", json={"params": params})
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = client.get(f"/api/jobs/{job_id}").json()
        if snap["status"] in ("succeeded", "failed"):
            return snap
        time.sleep(0.04)
    raise AssertionError(f"Job {tool_id}/{job_id} timed out")


def _make_pdf_with_text(path: Path, lines_per_page: list[list[str]], metadata: dict | None = None) -> Path:
    doc = fitz.open()
    for page_lines in lines_per_page:
        page = doc.new_page(width=595, height=842)
        y = 80
        for line in page_lines:
            page.insert_text((72, y), line, fontsize=14)
            y += 24
    if metadata:
        doc.set_metadata(metadata)
    doc.save(str(path))
    doc.close()
    return path


def _make_pdf_with_table(path: Path) -> Path:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    rows = [
        ["Item", "Qty", "Price"],
        ["Notebook", "3", "15"],
        ["Pen", "10", "5"],
    ]
    x0, y0, col_w, row_h = 60, 80, 140, 28
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            rect = fitz.Rect(
                x0 + c_idx * col_w,
                y0 + r_idx * row_h,
                x0 + (c_idx + 1) * col_w,
                y0 + (r_idx + 1) * row_h,
            )
            page.draw_rect(rect, color=(0, 0, 0), width=1)
            page.insert_text((rect.x0 + 8, rect.y0 + 18), val, fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


def _make_pdf_with_form(path: Path) -> Path:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 80), "Applicant Name:", fontsize=12)
    widget = fitz.Widget()
    widget.field_name = "applicant_name"
    widget.field_label = "Applicant Name"
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect = fitz.Rect(180, 65, 420, 90)
    widget.field_value = ""
    page.add_widget(widget)
    doc.save(str(path))
    doc.close()
    return path


# ---------------------------------------------------------------------------
# Phase 5: Expanded Converters
# ---------------------------------------------------------------------------


def test_phase5_pdf_to_excel_and_pptx_and_expanded_images(tmp_path: Path) -> None:
    # 1. PDF -> Excel
    table_pdf = _make_pdf_with_table(tmp_path / "invoice_table.pdf")
    done_xls = _run_job("pdf_to_excel", {"pdf_path": str(table_pdf)})
    assert done_xls["status"] == "succeeded", done_xls
    xlsx = Path(done_xls["result"]["output_paths"][0])
    wb = openpyxl.load_workbook(str(xlsx))
    ws = wb.active
    values = [[cell.value for cell in row] for row in ws.iter_rows()]
    assert any("Notebook" in [str(v) for v in row] for row in values)

    # 2. PDF -> PowerPoint
    deck_pdf = _make_pdf_with_text(tmp_path / "slides_src.pdf", [["Slide One"], ["Slide Two"]])
    done_ppt = _run_job("pdf_to_pptx", {"pdf_path": str(deck_pdf), "dpi": "120"})
    assert done_ppt["status"] == "succeeded", done_ppt
    pptx_path = Path(done_ppt["result"]["output_paths"][0])
    prs = Presentation(str(pptx_path))
    assert len(prs.slides) == 2

    # 3. Images -> Single PDF expanded formats (BMP, GIF, TIFF)
    img_dir = tmp_path / "extra_imgs"
    img_dir.mkdir()
    Image.new("RGB", (200, 150), (220, 40, 40)).save(img_dir / "1_a.bmp", format="BMP")
    Image.new("RGB", (200, 150), (40, 200, 40)).save(img_dir / "2_b.gif", format="GIF")
    Image.new("RGB", (200, 150), (40, 40, 220)).save(img_dir / "3_c.tiff", format="TIFF")

    done_imgs = _run_job("images_to_pdf", {"inputs": [str(img_dir)]})
    assert done_imgs["status"] == "succeeded", done_imgs
    with fitz.open(done_imgs["result"]["output_paths"][0]) as doc:
        assert len(doc) == 3


# ---------------------------------------------------------------------------
# Phase 5: 11 New PDF Lifehacks
# ---------------------------------------------------------------------------


def test_phase5_pdf_crop_reorder_number_and_add_text(tmp_path: Path) -> None:
    pdf_a = _make_pdf_with_text(tmp_path / "base.pdf", [["Page One"], ["Page Two"], ["Page Three"]])
    pdf_b = _make_pdf_with_text(tmp_path / "insert_me.pdf", [["Inserted Cover"]])

    # Crop margins
    crop_done = _run_job(
        "pdf_crop",
        {"pdf_path": str(pdf_a), "mode": "trim_margins", "margin_top_mm": 10, "margin_left_mm": 10},
    )
    assert crop_done["status"] == "succeeded", crop_done
    with fitz.open(crop_done["result"]["output_paths"][0]) as doc:
        assert doc[0].rect.width < 595

    # Reorder & Insert
    re_done = _run_job(
        "pdf_reorder_insert",
        {
            "pdf_path": str(pdf_a),
            "page_order": [3, 1, 2],
            "insert_pdf_path": str(pdf_b),
            "insert_at_position": 2,
        },
    )
    assert re_done["status"] == "succeeded", re_done
    with fitz.open(re_done["result"]["output_paths"][0]) as doc:
        assert len(doc) == 4
        assert "Page Three" in doc[0].get_text("text")
        assert "Inserted Cover" in doc[1].get_text("text")
        assert "Page One" in doc[2].get_text("text")

    # Number PDF Pages
    num_done = _run_job(
        "pdf_number_pages",
        {"pdf_path": str(pdf_a), "format_template": "P.{page}/{total}", "position": "bottom_right"},
    )
    assert num_done["status"] == "succeeded", num_done
    with fitz.open(num_done["result"]["output_paths"][0]) as doc:
        assert "P.2/3" in doc[1].get_text("text")

    # Add Text to PDF
    txt_done = _run_job(
        "pdf_add_text",
        {"pdf_path": str(pdf_a), "page_number": 1, "text": "Approved by QA", "x_percent": 20, "y_percent": 30},
    )
    assert txt_done["status"] == "succeeded", txt_done
    with fitz.open(txt_done["result"]["output_paths"][0]) as doc:
        assert "Approved by QA" in doc[0].get_text("text")


def test_phase5_pdf_form_sign_true_redact_and_metadata(tmp_path: Path) -> None:
    # 1. Fill & Sign
    form_pdf = _make_pdf_with_form(tmp_path / "application.pdf")
    sig_png = tmp_path / "sig.png"
    Image.new("RGBA", (200, 60), (0, 0, 180, 180)).save(sig_png, format="PNG")

    forms_resp = client.post("/api/inspect/pdf/forms", json={"path": str(form_pdf)}).json()
    assert len(forms_resp["fields"]) == 1
    assert forms_resp["fields"][0]["name"] == "applicant_name"

    sign_done = _run_job(
        "pdf_form_fill_sign",
        {
            "pdf_path": str(form_pdf),
            "field_values": {"applicant_name": "Nadia Hassan"},
            "signature_path": str(sig_png),
            "signature_page": 1,
            "flatten_after_fill": True,
        },
    )
    assert sign_done["status"] == "succeeded", sign_done
    with fitz.open(sign_done["result"]["output_paths"][0]) as doc:
        assert "Nadia Hassan" in doc[0].get_text("text")

    # 2. True Redaction permanently strips underlying text
    secret_pdf = _make_pdf_with_text(
        tmp_path / "secret_doc.pdf",
        [["Public Summary", "SECRET_SSN_999", "Footer Notes"]],
        metadata={"author": "Hidden Author", "title": "Confidential File", "creator": "TestApp"},
    )
    red_done = _run_job(
        "pdf_redact",
        {"pdf_path": str(secret_pdf), "redact_terms": "SECRET_SSN_999"},
    )
    assert red_done["status"] == "succeeded", red_done
    with fitz.open(red_done["result"]["output_paths"][0]) as doc:
        text_after = doc[0].get_text("text")
        assert "SECRET_SSN_999" not in text_after
        assert "Public Summary" in text_after

    # 3. PDF Metadata Cleaner scrubs author/title/creator
    meta_done = _run_job("pdf_metadata_cleaner", {"pdf_path": str(secret_pdf)})
    assert meta_done["status"] == "succeeded", meta_done
    with fitz.open(meta_done["result"]["output_paths"][0]) as doc:
        assert not (doc.metadata or {}).get("author")
        assert not (doc.metadata or {}).get("title")


def test_phase5_pdf_compare_nup_repair_and_grayscale(tmp_path: Path) -> None:
    pdf_v1 = _make_pdf_with_text(tmp_path / "v1.pdf", [["Contract Clause 1", "Amount: $100"], ["Page 2"], ["Page 3"], ["Page 4"]])
    pdf_v2 = _make_pdf_with_text(tmp_path / "v2.pdf", [["Contract Clause 1", "Amount: $250"], ["Page 2"], ["Page 3"], ["Page 4"]])

    # Compare PDFs
    cmp_done = _run_job("pdf_compare", {"pdf_a": str(pdf_v1), "pdf_b": str(pdf_v2), "compare_mode": "both", "dpi": 80})
    assert cmp_done["status"] == "succeeded", cmp_done
    assert cmp_done["result"]["metrics"]["changed_pages"] == 1
    assert "-Amount: $100" in cmp_done["result"]["metrics"]["text_diff"]
    assert "+Amount: $250" in cmp_done["result"]["metrics"]["text_diff"]
    assert (Path(cmp_done["result"]["output_paths"][0]) / "diff_page_001.png").is_file()

    # N-up & Booklet
    for layout, expected_sheets in (("2up", 2), ("4up", 1), ("booklet", 2)):
        nup_done = _run_job(
            "pdf_nup_booklet",
            {"pdf_path": str(pdf_v1), "layout": layout, "output_path": str(tmp_path / f"out_{layout}.pdf")},
        )
        assert nup_done["status"] == "succeeded", nup_done
        with fitz.open(nup_done["result"]["output_paths"][0]) as doc:
            assert len(doc) == expected_sheets

    # Repair & Flatten (bake + raster)
    for mode in ("repair", "flatten_bake", "flatten_raster"):
        rf_done = _run_job(
            "pdf_repair_flatten",
            {"pdf_path": str(pdf_v1), "mode": mode, "output_path": str(tmp_path / f"rf_{mode}.pdf")},
        )
        assert rf_done["status"] == "succeeded", rf_done
        assert Path(rf_done["result"]["output_paths"][0]).is_file()

    # Grayscale / Print-Ready
    gray_done = _run_job(
        "pdf_grayscale_print",
        {"pdf_path": str(pdf_v1), "convert_grayscale": True, "normalize_paper": "a4", "dpi": "150"},
    )
    assert gray_done["status"] == "succeeded", gray_done
    with fitz.open(gray_done["result"]["output_paths"][0]) as doc:
        assert len(doc) == 4


# ---------------------------------------------------------------------------
# Phase 5: Image Hacks, Privacy, Disk Analyzer & Study Tools
# ---------------------------------------------------------------------------


def test_phase5_id_passport_scanner_and_blur(tmp_path: Path) -> None:
    portrait = tmp_path / "portrait.jpg"
    im = Image.new("RGB", (800, 1000), (190, 210, 230))
    draw = ImageDraw.Draw(im)
    draw.rectangle([150, 150, 650, 850], fill=(90, 120, 160))
    im.save(portrait, format="JPEG")

    # 1. ID / Passport Photo Maker (A4 at 300 DPI = 2480 x 3508)
    id_done = _run_job("id_passport_photo", {"image_path": str(portrait), "preset": "35x45", "copies": 8})
    assert id_done["status"] == "succeeded", id_done
    with Image.open(id_done["result"]["output_paths"][0]) as sheet:
        assert sheet.size == (2480, 3508)

    # 2. ID Card Scanner (4-corner warp + OpenCV corner inspect)
    insp = client.post("/api/inspect/image", json={"path": str(portrait), "detect_card": True}).json()
    assert insp["width"] == 800 and len(insp["detected_corners"]) == 4

    scan_done = _run_job(
        "id_card_scanner",
        {
            "front_path": str(portrait),
            "back_path": str(portrait),
            "front_corners": [[0.1, 0.1], [0.9, 0.12], [0.88, 0.88], [0.12, 0.9]],
            "output_format": "pdf",
        },
    )
    assert scan_done["status"] == "succeeded", scan_done
    assert Path(scan_done["result"]["output_paths"][0]).is_file()

    # 3. Blur / Pixelate Tool
    blur_done = _run_job(
        "image_blur_pixelate",
        {
            "image_path": str(portrait),
            "effect": "pixelate",
            "strength": 16,
            "regions": [{"x_pct": 10, "y_pct": 10, "w_pct": 40, "h_pct": 30}],
        },
    )
    assert blur_done["status"] == "succeeded", blur_done
    assert Path(blur_done["result"]["output_paths"][0]).is_file()


def test_phase5_disk_analyzer_encrypt_decrypt_and_checksum(tmp_path: Path) -> None:
    # 1. Disk Space Analyzer
    sub = tmp_path / "disk_root"
    (sub / "heavy").mkdir(parents=True)
    (sub / "light").mkdir()
    (sub / "heavy" / "big.bin").write_bytes(b"X" * 20_000)
    (sub / "light" / "small.bin").write_bytes(b"Y" * 500)

    disk_done = _run_job("disk_space_analyzer", {"folder_path": str(sub)})
    assert disk_done["status"] == "succeeded", disk_done
    assert disk_done["result"]["metrics"]["total_bytes"] == 20_500
    assert disk_done["result"]["metrics"]["largest_files"][0]["name"] == "big.bin"

    # 2. File Encrypt / Decrypt (AES-256-GCM)
    secret_file = tmp_path / "vault_note.txt"
    original_content = b"Top Secret PyHacks Payload 2026!"
    secret_file.write_bytes(original_content)

    enc_done = _run_job(
        "file_encrypt_decrypt",
        {"file_path": str(secret_file), "action": "encrypt", "password": "StrongPass#2026"},
    )
    assert enc_done["status"] == "succeeded", enc_done
    enc_path = Path(enc_done["result"]["output_paths"][0])
    assert enc_path.name == "vault_note.txt.enc"
    assert enc_path.read_bytes() != original_content

    # Wrong password rejected
    bad_dec = _run_job(
        "file_encrypt_decrypt",
        {
            "file_path": str(enc_path),
            "action": "decrypt",
            "password": "WrongPassword",
            "output_path": str(tmp_path / "restored.txt"),
        },
    )
    assert bad_dec["status"] == "failed"

    # Correct password decrypts byte-for-byte
    good_dec = _run_job(
        "file_encrypt_decrypt",
        {
            "file_path": str(enc_path),
            "action": "decrypt",
            "password": "StrongPass#2026",
            "output_path": str(tmp_path / "restored.txt"),
        },
    )
    assert good_dec["status"] == "succeeded", good_dec
    assert (tmp_path / "restored.txt").read_bytes() == original_content

    # 3. Checksum Verifier
    expected_sha = hashlib.sha256(original_content).hexdigest()
    chk_ok = _run_job(
        "checksum_verifier",
        {"file_path": str(secret_file), "algorithm": "all", "expected_hash": expected_sha},
    )
    assert chk_ok["status"] == "succeeded", chk_ok
    assert chk_ok["result"]["metrics"]["verified"] is True

    chk_bad = _run_job(
        "checksum_verifier",
        {"file_path": str(secret_file), "algorithm": "sha256", "expected_hash": "0" * 64},
    )
    assert chk_bad["status"] == "failed"


def test_phase5_arabic_text_fixer_and_exam_generator(tmp_path: Path) -> None:
    # 1. Arabic Text Fixer: presentation forms + reversed PDF text
    # Visual reversed "مرحبا" ("ابحرم") + presentation form "\ufe91" -> logical "مرحبا"
    ar_done = _run_job(
        "arabic_text_fixer",
        {"fix_mode": "pdf_extract_repair", "input_text": "ابحرم"},
    )
    assert ar_done["status"] == "succeeded", ar_done
    assert ar_done["result"]["metrics"]["fixed_text"] == "مرحبا"

    # 2. Exam & Worksheet Generator (CSV -> 3 shuffled Forms A/B/C in DOCX & PDF)
    bank_csv = tmp_path / "bio_quiz.csv"
    bank_csv.write_text(
        "question,a,b,c,d,answer\n"
        "What is the powerhouse of the cell?,Mitochondria,Nucleus,Ribosome,Golgi,A\n"
        "What gas do plants absorb?,Oxygen,Carbon Dioxide,Nitrogen,Helium,B\n"
        "H2O is the formula for?,Salt,Sugar,Water,Ozone,C\n",
        encoding="utf-8",
    )

    for fmt in ("docx", "pdf"):
        ex_done = _run_job(
            "exam_worksheet_generator",
            {
                "bank_path": str(bank_csv),
                "exam_title": "Biology Quiz",
                "num_variants": 3,
                "export_format": fmt,
                "output_dir": str(tmp_path / f"exams_{fmt}"),
            },
        )
        assert ex_done["status"] == "succeeded", ex_done
        files = sorted(p.name for p in (tmp_path / f"exams_{fmt}").iterdir())
        assert len(files) == 6  # Forms A, B, C + 3 Answer Keys


# ---------------------------------------------------------------------------
# Phase 6: Heavy On-Demand Model Plugins & Screen Capture
# ---------------------------------------------------------------------------


def test_phase6_models_plugin_lifecycle_and_screen_capture(tmp_path: Path, monkeypatch) -> None:
    fake_models = tmp_path / "pyhacks_models"
    monkeypatch.setenv("PYHACKS_MODELS_DIR", str(fake_models))

    # Simulate downloaded u2net.onnx (>1MB) and whisper small model.bin
    fake_models.mkdir(parents=True)
    (fake_models / "u2net.onnx").write_bytes(b"\x00" * 1_200_000)
    w_small = fake_models / "whisper" / "small"
    w_small.mkdir(parents=True)
    (w_small / "model.bin").write_bytes(b"\x00" * 50_000)

    plugins = {p["id"]: p for p in client.get("/api/plugins").json()}
    assert plugins["rembg_u2net"]["installed"] is True
    assert plugins["rembg_u2net"]["can_uninstall"] is True
    assert plugins["whisper_models"]["installed"] is True
    assert "small" in (plugins["whisper_models"]["notes"] or "")

    # Uninstall both cleanly via DELETE /api/plugins/{id}
    assert client.delete("/api/plugins/rembg_u2net").status_code == 200
    assert not (fake_models / "u2net.onnx").exists()
    assert client.delete("/api/plugins/whisper_models").status_code == 200
    assert not (fake_models / "whisper").exists()

    # Screen capture endpoint via mss
    cap = client.post("/api/screen/capture", json={"delay_seconds": 0, "monitor_index": 1}).json()
    assert cap["error"] is None
    assert cap["width"] > 0 and cap["height"] > 0
    assert cap["data_url"].startswith("data:image/jpeg;base64,")
