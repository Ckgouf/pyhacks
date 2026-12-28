from __future__ import annotations

import io
import json
import os
import time
import zipfile
from pathlib import Path

import fitz
import pandas as pd
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader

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


def _make_rich_pdf(
    path: Path,
    pages: int = 3,
    with_image: bool = False,
    with_bookmarks: bool = False,
) -> Path:
    doc = fitz.open()
    for i in range(1, pages + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 90), f"PyHacks Sample Document - Page {i}", fontsize=18)
        if with_image and i == 1:
            img = Image.new("RGB", (600, 400), color=(40, 120, 220))
            # Add some pixel variance so JPEG recompression can shrink it noticeably
            px = img.load()
            for x in range(0, 600, 4):
                for y in range(0, 400, 4):
                    px[x, y] = ((x * 3) % 255, (y * 5) % 255, ((x + y) * 2) % 255)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            page.insert_image(fitz.Rect(72, 130, 500, 420), stream=buf.getvalue())
    if with_bookmarks and pages >= 3:
        doc.set_toc([[1, "Chapter One", 1], [1, "Chapter Two", 3]])
    doc.save(str(path))
    doc.close()
    return path


def _make_image(
    path: Path,
    size: tuple[int, int] = (320, 200),
    color: tuple[int, int, int] = (80, 140, 220),
    exif_orientation: int | None = None,
    add_gps_exif: bool = False,
) -> Path:
    img = Image.new("RGB", size, color)
    exif = img.getexif()
    if exif_orientation is not None:
        exif[274] = exif_orientation  # Orientation tag
    if add_gps_exif:
        exif[271] = "TestCameraMake"
        exif[272] = "TestCameraModel"
        exif[34853] = {1: "N", 2: (30.0, 2.0, 0.0)}  # GPSInfo IFD
    kwargs = {"exif": exif.tobytes()} if len(exif) > 0 else {}
    img.save(path, **kwargs)
    return path


# ---------------------------------------------------------------------------
# Phase 2 Tests: Converters
# ---------------------------------------------------------------------------


def test_phase2_images_to_pdf_exif_and_natural_sort(tmp_path: Path) -> None:
    img_dir = tmp_path / "imgs"
    img_dir.mkdir()
    # 300x100 rotated 90deg via EXIF=6 should transpose to portrait (100x300)
    _make_image(img_dir / "img10.jpg", size=(300, 100), exif_orientation=6)
    _make_image(img_dir / "img2.png", size=(200, 200), color=(20, 200, 90))

    prev = client.post(
        "/api/tools/images_to_pdf/preview",
        json={"params": {"inputs": [str(img_dir)], "natural_sort_folders": True}},
    ).json()
    assert prev["valid"] is True
    assert [Path(p).name for p in prev["resolved_inputs"]] == ["img2.png", "img10.jpg"]

    done = _run_job(
        "images_to_pdf", {"inputs": [str(img_dir)], "natural_sort_folders": True}
    )
    assert done["status"] == "succeeded", done
    out_pdf = Path(done["result"]["output_paths"][0])
    assert out_pdf.is_file()
    with fitz.open(str(out_pdf)) as doc:
        assert len(doc) == 2
        # Page 2 came from img10.jpg with EXIF orientation 6 -> height > width
        assert doc[1].rect.height > doc[1].rect.width


def test_phase2_pdf_to_images(tmp_path: Path) -> None:
    pdf = _make_rich_pdf(tmp_path / "deck.pdf", pages=4)
    done = _run_job(
        "pdf_to_images",
        {"pdf_path": str(pdf), "page_range": "1, 3-4", "image_format": "png", "dpi": "150"},
    )
    assert done["status"] == "succeeded", done
    out_dir = Path(done["result"]["output_paths"][0])
    rendered = sorted(p.name for p in out_dir.glob("*.png"))
    assert rendered == ["deck_page_001.png", "deck_page_003.png", "deck_page_004.png"]


def test_phase2_image_format_swapper(tmp_path: Path) -> None:
    src_dir = tmp_path / "swap"
    src_dir.mkdir()
    webp = src_dir / "photo.webp"
    Image.new("RGBA", (120, 120), (10, 180, 90, 200)).save(webp, format="WEBP")
    orig_bytes = webp.read_bytes()

    done = _run_job(
        "image_format_swapper",
        {"inputs": [str(webp)], "target_format": "jpg", "quality": 88},
    )
    assert done["status"] == "succeeded", done
    out_dir = Path(done["result"]["output_paths"][0])
    jpg = out_dir / "photo.jpg"
    assert jpg.is_file()
    assert webp.read_bytes() == orig_bytes


def test_phase2_tabular_converter_arabic_utf8_sig(tmp_path: Path) -> None:
    # Verify Arabic & Unicode text round-trips cleanly CSV -> XLSX -> JSON -> CSV (with UTF-8-SIG BOM)
    src_csv = tmp_path / "arabic_data.csv"
    df_orig = pd.DataFrame(
        [
            {"الاسم": "أحمد محمد", "المدينة": "القاهرة", "القيمة": 1500},
            {"الاسم": "سارة علي", "المدينة": "الرياض", "القيمة": 2750},
        ]
    )
    df_orig.to_csv(src_csv, index=False, encoding="utf-8-sig")

    # 1. CSV -> XLSX
    done_xlsx = _run_job(
        "tabular_converter", {"input_path": str(src_csv), "target_format": "xlsx"}
    )
    assert done_xlsx["status"] == "succeeded", done_xlsx
    xlsx_path = Path(done_xlsx["result"]["output_paths"][0])
    assert xlsx_path.suffix == ".xlsx" and xlsx_path.is_file()

    # 2. XLSX -> JSON
    done_json = _run_job(
        "tabular_converter", {"input_path": str(xlsx_path), "target_format": "json"}
    )
    assert done_json["status"] == "succeeded", done_json
    json_path = Path(done_json["result"]["output_paths"][0])
    assert "أحمد محمد" in json_path.read_text(encoding="utf-8")

    # 3. JSON -> CSV (must carry utf-8-sig BOM for Excel Arabic safety)
    done_csv = _run_job(
        "tabular_converter", {"input_path": str(json_path), "target_format": "csv"}
    )
    assert done_csv["status"] == "succeeded", done_csv
    csv_out = Path(done_csv["result"]["output_paths"][0])
    raw = csv_out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "CSV export must include UTF-8-SIG BOM"
    df_roundtrip = pd.read_csv(csv_out, encoding="utf-8-sig")
    assert df_roundtrip.iloc[0]["المدينة"] == "القاهرة"
    assert df_roundtrip.iloc[1]["الاسم"] == "سارة علي"


def test_phase2_markdown_to_pdf(tmp_path: Path) -> None:
    md_file = tmp_path / "notes.md"
    md_file.write_text(
        "# Study Notes\n\nSome **bold** text and a table:\n\n| Key | Value |\n|---|---|\n| A | 1 |\n",
        encoding="utf-8",
    )
    done = _run_job("markdown_to_pdf", {"input_path": str(md_file), "page_size": "a4"})
    assert done["status"] == "succeeded", done
    out_pdf = Path(done["result"]["output_paths"][0])
    with fitz.open(str(out_pdf)) as doc:
        assert len(doc) >= 1
        assert "Study Notes" in doc[0].get_text("text")


# ---------------------------------------------------------------------------
# Phase 2 Tests: PDF Lifehacks
# ---------------------------------------------------------------------------


def test_phase2_pdf_compressor_light_and_strong(tmp_path: Path) -> None:
    pdf = _make_rich_pdf(tmp_path / "heavy.pdf", pages=2, with_image=True)
    orig_bytes = pdf.read_bytes()

    done_light = _run_job(
        "pdf_compressor",
        {"pdf_path": str(pdf), "mode": "light", "output_path": str(tmp_path / "light.pdf")},
    )
    assert done_light["status"] == "succeeded", done_light
    assert Path(done_light["result"]["output_paths"][0]).is_file()

    done_strong = _run_job(
        "pdf_compressor",
        {
            "pdf_path": str(pdf),
            "mode": "strong",
            "target_dpi": 96,
            "image_quality": 55,
            "output_path": str(tmp_path / "strong.pdf"),
        },
    )
    assert done_strong["status"] == "succeeded", done_strong
    assert done_strong["result"]["metrics"]["after_bytes"] < done_strong["result"]["metrics"]["before_bytes"]
    assert pdf.read_bytes() == orig_bytes


def test_phase2_page_rotator_deleter_and_thumbnails(tmp_path: Path) -> None:
    pdf = _make_rich_pdf(tmp_path / "edit_me.pdf", pages=3)

    thumbs = client.post(
        "/api/inspect/pdf/thumbnails", json={"path": str(pdf)}
    ).json()
    assert thumbs["page_count"] == 3
    assert len(thumbs["thumbnails"]) == 3
    assert thumbs["thumbnails"][0]["data_url"].startswith("data:image/jpeg;base64,")

    done = _run_job(
        "pdf_page_rotator_deleter",
        {
            "pdf_path": str(pdf),
            "page_rotations": {"1": 90},
            "delete_pages": "2",
        },
    )
    assert done["status"] == "succeeded", done
    out_pdf = Path(done["result"]["output_paths"][0])
    reader = PdfReader(str(out_pdf))
    assert len(reader.pages) == 2
    assert reader.pages[0].rotation == 90


def test_phase2_pdf_splitter_every_n_and_bookmarks(tmp_path: Path) -> None:
    pdf = _make_rich_pdf(tmp_path / "chapters.pdf", pages=4, with_bookmarks=True)

    done_n = _run_job(
        "pdf_splitter",
        {
            "pdf_path": str(pdf),
            "split_mode": "every_n",
            "pages_per_chunk": 2,
            "output_dir": str(tmp_path / "split_n"),
        },
    )
    assert done_n["status"] == "succeeded", done_n
    assert len(list((tmp_path / "split_n").glob("*.pdf"))) == 2

    done_bm = _run_job(
        "pdf_splitter",
        {
            "pdf_path": str(pdf),
            "split_mode": "bookmarks",
            "output_dir": str(tmp_path / "split_bm"),
        },
    )
    assert done_bm["status"] == "succeeded", done_bm
    bm_files = sorted((tmp_path / "split_bm").glob("*.pdf"))
    assert len(bm_files) == 2
    assert "Chapter One" in bm_files[0].name
    assert "Chapter Two" in bm_files[1].name


def test_phase2_pdf_password_lock_and_unlock(tmp_path: Path) -> None:
    pdf = _make_rich_pdf(tmp_path / "secret_src.pdf", pages=2)

    # Lock with AES-256
    done_lock = _run_job(
        "pdf_password",
        {"pdf_path": str(pdf), "action": "lock", "password": "MyStrongPassword!"},
    )
    assert done_lock["status"] == "succeeded", done_lock
    locked = Path(done_lock["result"]["output_paths"][0])
    assert PdfReader(str(locked)).is_encrypted is True

    # Wrong password must fail preview & run
    bad_prev = client.post(
        "/api/tools/pdf_password/preview",
        json={"params": {"pdf_path": str(locked), "action": "unlock", "password": "wrong"}},
    ).json()
    assert bad_prev["valid"] is False

    # Correct password unlocks cleanly
    done_unlock = _run_job(
        "pdf_password",
        {"pdf_path": str(locked), "action": "unlock", "password": "MyStrongPassword!"},
    )
    assert done_unlock["status"] == "succeeded", done_unlock
    unlocked = Path(done_unlock["result"]["output_paths"][0])
    reader = PdfReader(str(unlocked))
    assert reader.is_encrypted is False
    assert len(reader.pages) == 2


def test_phase2_pdf_watermark_and_extract_assets(tmp_path: Path) -> None:
    pdf = _make_rich_pdf(tmp_path / "stamp_src.pdf", pages=2, with_image=True)

    done_wm = _run_job(
        "pdf_watermark",
        {
            "pdf_path": str(pdf),
            "watermark_text": "CONFIDENTIAL Page {page} of {total}",
            "position": "diagonal_center",
            "opacity": 0.3,
            "rotation": 45,
        },
    )
    assert done_wm["status"] == "succeeded", done_wm
    wm_pdf = Path(done_wm["result"]["output_paths"][0])
    with fitz.open(str(wm_pdf)) as doc:
        assert "CONFIDENTIAL Page 1 of 2" in doc[0].get_text("text")

    done_ext = _run_job(
        "pdf_extract_assets", {"pdf_path": str(pdf), "extract_mode": "both"}
    )
    assert done_ext["status"] == "succeeded", done_ext
    txt_file = Path(done_ext["result"]["output_paths"][0])
    img_dir = Path(done_ext["result"]["output_paths"][1])
    assert "PyHacks Sample Document" in txt_file.read_text(encoding="utf-8")
    assert len(list(img_dir.iterdir())) >= 1


# ---------------------------------------------------------------------------
# Phase 3 Tests: Image & Media, Safe Cleanup (Dry-Run + Recycle Bin), QR Code
# ---------------------------------------------------------------------------


def test_phase3_image_resizer_exif_stripper_and_collage(tmp_path: Path) -> None:
    # 1. Batch Resizer & Compressor with target KB
    big_img = tmp_path / "big_photo.png"
    img = Image.new("RGB", (1400, 900))
    px = img.load()
    for x in range(1400):
        for y in range(0, 900, 3):
            px[x, y] = ((x * 7) % 255, (y * 11) % 255, ((x ^ y) * 3) % 255)
    img.save(big_img)

    done_res = _run_job(
        "image_resizer_compressor",
        {
            "inputs": [str(big_img)],
            "output_format": "jpg",
            "max_width": 800,
            "target_kb": 40,
        },
    )
    assert done_res["status"] == "succeeded", done_res
    out_jpg = Path(done_res["result"]["output_paths"][0]) / "big_photo.jpg"
    assert out_jpg.is_file()
    assert out_jpg.stat().st_size <= 40 * 1024
    with Image.open(out_jpg) as check_im:
        assert check_im.width <= 800

    # 2. EXIF Stripper removes camera + GPS tags while preserving original
    exif_jpg = _make_image(tmp_path / "gps_photo.jpg", add_gps_exif=True)
    with Image.open(exif_jpg) as before_im:
        assert len(before_im.getexif()) >= 2

    done_exif = _run_job("exif_stripper", {"inputs": [str(exif_jpg)]})
    assert done_exif["status"] == "succeeded", done_exif
    clean_jpg = Path(done_exif["result"]["output_paths"][0]) / "gps_photo.jpg"
    with Image.open(clean_jpg) as after_im:
        assert len(after_im.getexif()) == 0
    with Image.open(exif_jpg) as still_has_exif:
        assert len(still_has_exif.getexif()) >= 2

    # 3. Collage Maker (2x2 grid)
    c_imgs = [
        _make_image(tmp_path / f"c{i}.jpg", size=(300, 200), color=(i * 50, 100, 200))
        for i in range(1, 5)
    ]
    done_col = _run_job(
        "image_collage",
        {
            "inputs": [str(p) for p in c_imgs],
            "layout": "2x2",
            "cell_size": 200,
            "spacing": 10,
            "background_color": "#111111",
            "output_format": "png",
        },
    )
    assert done_col["status"] == "succeeded", done_col
    collage = Path(done_col["result"]["output_paths"][0])
    with Image.open(collage) as col_im:
        # 2 * 200 + 3 * 10 = 430
        assert col_im.size == (430, 430)


def test_phase3_cleanup_tools_require_dry_run_and_use_recycle_bin(tmp_path: Path) -> None:
    # 1. Smart Bulk Renamer blocks without dry_run_confirmed
    ren_dir = tmp_path / "rename_box"
    ren_dir.mkdir()
    (ren_dir / "IMG_01.txt").write_text("a")
    (ren_dir / "IMG_02.txt").write_text("b")

    blocked = _run_job(
        "smart_bulk_renamer",
        {
            "folder_path": str(ren_dir),
            "find_text": r"IMG_(\d+)",
            "replace_text": r"trip_\1",
            "use_regex": True,
            "prefix": "2026_",
            "dry_run_confirmed": False,
        },
    )
    assert blocked["status"] == "failed"
    assert "blocked" in blocked["error"].lower()

    allowed = _run_job(
        "smart_bulk_renamer",
        {
            "folder_path": str(ren_dir),
            "find_text": r"IMG_(\d+)",
            "replace_text": r"trip_\1",
            "use_regex": True,
            "prefix": "2026_",
            "dry_run_confirmed": True,
        },
    )
    assert allowed["status"] == "succeeded", allowed
    assert sorted(p.name for p in ren_dir.iterdir()) == ["2026_trip_01.txt", "2026_trip_02.txt"]

    # 2. Downloads Auto-Sorter blocks without dry_run_confirmed & saves undo manifest
    dl_dir = tmp_path / "downloads_sim"
    dl_dir.mkdir()
    (dl_dir / "invoice.pdf").write_bytes(b"%PDF")
    (dl_dir / "pic.png").write_bytes(b"PNG")
    (dl_dir / "archive.zip").write_bytes(b"PK")

    sort_blocked = _run_job(
        "downloads_auto_sorter", {"folder_path": str(dl_dir), "dry_run_confirmed": False}
    )
    assert sort_blocked["status"] == "failed"

    sort_ok = _run_job(
        "downloads_auto_sorter", {"folder_path": str(dl_dir), "dry_run_confirmed": True}
    )
    assert sort_ok["status"] == "succeeded", sort_ok
    assert (dl_dir / "PDFs" / "invoice.pdf").is_file()
    assert (dl_dir / "Images" / "pic.png").is_file()
    assert (dl_dir / "Archives" / "archive.zip").is_file()
    manifest = Path(sort_ok["result"]["metrics"]["undo_manifest"])
    assert manifest.is_file()
    manifest_json = json.loads(manifest.read_text(encoding="utf-8"))
    assert len(manifest_json["moves"]) == 3

    # 3. Duplicate File Finder (real send2trash to Recycle Bin!)
    dup_dir = tmp_path / "dup_scan"
    dup_dir.mkdir()
    payload = b"PyHacks Duplicate Detection Payload 1234567890" * 20
    f1 = dup_dir / "orig.bin"
    f2 = dup_dir / "copy.bin"
    f3 = dup_dir / "unique.bin"
    f1.write_bytes(payload)
    f2.write_bytes(payload)
    f3.write_bytes(b"totally different")

    dup_prev = client.post(
        "/api/tools/duplicate_file_finder/preview",
        json={"params": {"folder_path": str(dup_dir)}},
    ).json()
    assert dup_prev["valid"] is True
    groups = dup_prev["extra"]["groups"]
    assert len(groups) == 1
    assert len(groups[0]["files"]) == 2
    copy_to_trash = next(f["path"] for f in groups[0]["files"] if not f["recommended_keep"])

    dup_blocked = _run_job(
        "duplicate_file_finder",
        {"folder_path": str(dup_dir), "selected_paths": [copy_to_trash], "dry_run_confirmed": False},
    )
    assert dup_blocked["status"] == "failed"

    dup_ok = _run_job(
        "duplicate_file_finder",
        {"folder_path": str(dup_dir), "selected_paths": [copy_to_trash], "dry_run_confirmed": True},
    )
    assert dup_ok["status"] == "succeeded", dup_ok
    assert not Path(copy_to_trash).exists()
    assert f3.exists()

    # 4. Empty Folder & Junk Cleaner (real send2trash to Recycle Bin!)
    clean_dir = tmp_path / "clean_me"
    (clean_dir / "empty_parent" / "empty_child").mkdir(parents=True)
    (clean_dir / "keep_folder").mkdir()
    (clean_dir / "keep_folder" / "important.txt").write_text("keep")
    junk = clean_dir / "keep_folder" / "temp_scratch.tmp"
    junk.write_text("junk")

    clean_prev = client.post(
        "/api/tools/empty_junk_cleaner/preview",
        json={"params": {"folder_path": str(clean_dir), "include_junk_files": True}},
    ).json()
    assert clean_prev["valid"] is True
    assert clean_prev["extra"]["empty_count"] == 2
    assert clean_prev["extra"]["junk_count"] == 1

    clean_blocked = _run_job(
        "empty_junk_cleaner", {"folder_path": str(clean_dir), "dry_run_confirmed": False}
    )
    assert clean_blocked["status"] == "failed"

    clean_ok = _run_job(
        "empty_junk_cleaner", {"folder_path": str(clean_dir), "dry_run_confirmed": True}
    )
    assert clean_ok["status"] == "succeeded", clean_ok
    assert not (clean_dir / "empty_parent").exists()
    assert not junk.exists()
    assert (clean_dir / "keep_folder" / "important.txt").is_file()


def test_phase3_quick_zip_batch_and_qr_generator(tmp_path: Path) -> None:
    # Quick Zip / Unzip Batch
    folder_a = tmp_path / "proj_a"
    folder_b = tmp_path / "proj_b"
    folder_a.mkdir()
    folder_b.mkdir()
    (folder_a / "a.txt").write_text("alpha")
    (folder_b / "b.txt").write_text("beta")

    z_done = _run_job(
        "quick_zip_batch",
        {"mode": "zip_folders", "inputs": [str(folder_a), str(folder_b)]},
    )
    assert z_done["status"] == "succeeded", z_done
    zip_a = tmp_path / "proj_a.zip"
    zip_b = tmp_path / "proj_b.zip"
    assert zipfile.is_zipfile(zip_a) and zipfile.is_zipfile(zip_b)

    extract_root = tmp_path / "extracted"
    u_done = _run_job(
        "quick_zip_batch",
        {
            "mode": "unzip_archives",
            "inputs": [str(zip_a), str(zip_b)],
            "output_dir": str(extract_root),
        },
    )
    assert u_done["status"] == "succeeded", u_done
    assert (extract_root / "proj_a" / "proj_a" / "a.txt").is_file()
    assert (extract_root / "proj_b" / "proj_b" / "b.txt").is_file()

    # QR Code Generator (URL, Wi-Fi, vCard) + live base64 preview
    wifi_prev = client.post(
        "/api/tools/qr_generator/preview",
        json={
            "params": {
                "qr_type": "wifi",
                "wifi_ssid": "MyOfficeNet",
                "wifi_encryption": "WPA",
                "wifi_password": "secret;pass",
                "output_path": str(tmp_path / "wifi_qr.png"),
            }
        },
    ).json()
    assert wifi_prev["valid"] is True
    assert wifi_prev["extra"]["payload_text"].startswith("WIFI:T:WPA;S:MyOfficeNet;")
    assert wifi_prev["extra"]["qr_data_url"].startswith("data:image/png;base64,")

    vcard_done = _run_job(
        "qr_generator",
        {
            "qr_type": "vcard",
            "vcard_name": "Alex Rivera",
            "vcard_phone": "+15550199",
            "vcard_email": "alex@example.com",
            "output_path": str(tmp_path / "contact_qr.png"),
        },
    )
    assert vcard_done["status"] == "succeeded", vcard_done
    assert (tmp_path / "contact_qr.png").is_file()


# ---------------------------------------------------------------------------
# Phase 4 Tests: Plugin Manager & External-Binary Tool Integration
# ---------------------------------------------------------------------------


def test_phase4_plugin_manager_detection_and_uninstall(tmp_path: Path, monkeypatch) -> None:
    fake_bin = tmp_path / "pyhacks_bin"
    monkeypatch.setenv("PYHACKS_BIN_DIR", str(fake_bin))

    # Create a managed portable ffmpeg.exe inside PYHACKS_BIN_DIR/ffmpeg/
    ff_dir = fake_bin / "ffmpeg"
    ff_dir.mkdir(parents=True)
    fake_ff = ff_dir / "ffmpeg.exe"
    fake_ff.write_bytes(b"MZ" + b"\x00" * 4096)

    plugins = {p["id"]: p for p in client.get("/api/plugins").json()}
    assert {"ffmpeg", "tesseract", "libreoffice", "rembg_u2net", "whisper_models"}.issubset(
        set(plugins.keys())
    )
    assert plugins["ffmpeg"]["installed"] is True
    assert plugins["ffmpeg"]["source"] == "appdata"
    assert plugins["ffmpeg"]["disk_usage_bytes"] >= 4098
    assert plugins["ffmpeg"]["can_uninstall"] is True

    # Uninstall managed plugin cleanly
    del_resp = client.delete("/api/plugins/ffmpeg")
    assert del_resp.status_code == 200
    assert not ff_dir.exists()

    # Tool metadata reflects dependency status dynamically
    video_tool = client.get("/api/tools/video_to_media").json()
    assert video_tool["dependencies"][0]["id"] == "ffmpeg"
    ocr_tool = client.get("/api/tools/pdf_ocr").json()
    assert ocr_tool["dependencies"][0]["id"] == "tesseract"
    office_tool = client.get("/api/tools/office_to_pdf").json()
    assert office_tool["dependencies"][0]["id"] == "libreoffice"
