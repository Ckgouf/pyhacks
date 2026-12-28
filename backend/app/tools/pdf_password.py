from __future__ import annotations

from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _resolve_output(pdf_path: Path, action: str, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".pdf" else out.with_suffix(".pdf")
    suffix = "locked" if action == "lock" else "unlocked"
    return pdf_path.with_name(f"{pdf_path.stem}_{suffix}.pdf")


def preview_pdf_password(params: dict[str, Any]) -> PreviewResult:
    raw_pdf = clean_path(params.get("pdf_path"))
    action = str(params.get("action") or "lock")
    password = str(params.get("password") or "")
    overwrite = bool(params.get("overwrite", False))

    if not raw_pdf:
        return PreviewResult(valid=False, errors=["Select a PDF file."])

    pdf_path = Path(raw_pdf)
    if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
        return PreviewResult(valid=False, errors=["Please select a valid .pdf file."])

    errors: list[str] = []
    warnings: list[str] = []

    try:
        reader = PdfReader(str(pdf_path))
        is_encrypted = reader.is_encrypted
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not read PDF: {exc}"])

    if not password:
        errors.append("Enter a password.")

    if action == "lock" and is_encrypted:
        errors.append("This PDF is already encrypted. Unlock it first to change the password.")
    elif action == "unlock":
        if not is_encrypted:
            errors.append("This PDF is not password-protected.")
        elif password:
            try:
                dec = reader.decrypt(password)
                if dec == 0:
                    errors.append("Incorrect password — cannot decrypt this PDF.")
                else:
                    _ = len(reader.pages)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Password validation failed: {exc}")

    output = _resolve_output(pdf_path, action, params.get("output_path"))
    if output.resolve(strict=False) == pdf_path.resolve(strict=False):
        errors.append("Output path cannot overwrite the original PDF.")

    exists = output.exists()
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    valid = len(errors) == 0
    verb = "AES-256 encrypt" if action == "lock" else "decrypt"
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(pdf_path)],
        warnings=warnings,
        errors=errors,
        summary=f"Ready to {verb} {pdf_path.name} -> {output.name}" if valid else None,
    )


def run_pdf_password(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_pdf_password(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid password settings.")

    pdf_path = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    action = str(params.get("action") or "lock")
    password = str(params.get("password") or "")
    owner_password = str(params.get("owner_password") or "").strip() or None
    overwrite = bool(params.get("overwrite", False))

    ctx.log(f"Opening {pdf_path.name} for {action}ing...")
    ctx.progress(15, 100, "Validating PDF...", percent=15.0)

    reader = PdfReader(str(pdf_path))
    if action == "unlock":
        if not reader.is_encrypted:
            raise ValueError("PDF is not encrypted.")
        if reader.decrypt(password) == 0:
            raise ValueError("Incorrect password — decryption rejected.")
        ctx.log("Password verified cleanly.")

    writer = PdfWriter()
    try:
        total = len(reader.pages)
        for idx, page in enumerate(reader.pages, start=1):
            writer.add_page(page)
            ctx.progress(
                idx,
                total,
                f"Copying page {idx}/{total}",
                percent=20.0 + (idx / max(total, 1)) * 60.0,
            )

        if reader.metadata:
            writer.add_metadata(reader.metadata)

        if action == "lock":
            ctx.log("Applying AES-256 encryption via cryptography...")
            writer.encrypt(
                user_password=password,
                owner_password=owner_password,
                algorithm="AES-256",
            )

        def _write(tmp: Path) -> None:
            with tmp.open("wb") as fh:
                writer.write(fh)

        atomic_write_file(output, _write, overwrite=overwrite)
    finally:
        writer.close()

    # Post-write sanity check
    verify_reader = PdfReader(str(output))
    if action == "lock" and not verify_reader.is_encrypted:
        raise RuntimeError("Output PDF failed encryption verification.")
    if action == "unlock" and verify_reader.is_encrypted:
        raise RuntimeError("Output PDF is still encrypted.")

    summary = (
        f"Encrypted {pdf_path.name} with AES-256 -> {output.name}"
        if action == "lock"
        else f"Unlocked {pdf_path.name} -> {output.name}"
    )
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "action": action,
            "pages": len(reader.pages),
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="pdf_password",
        title="PDF Password Lock / Unlock",
        section="pdf_lifehacks",
        description="Protect a PDF with AES-256 encryption or unlock a password-protected PDF after verifying the password.",
        icon="Lock",
        inputs=[
            ToolInputField(
                name="pdf_path",
                label="Source PDF File",
                type="file",
                required=True,
                accept=["pdf"],
                inspector="pdf_info",
            ),
            ToolInputField(
                name="action",
                label="Action",
                type="select",
                required=True,
                default="lock",
                options=[
                    SelectOption(label="Lock (AES-256 Encrypt)", value="lock"),
                    SelectOption(label="Unlock (Decrypt with Password)", value="unlock"),
                ],
            ),
            ToolInputField(
                name="password",
                label="Password",
                type="password",
                required=True,
                placeholder="Enter user password to lock or unlock",
            ),
            ToolInputField(
                name="owner_password",
                label="Owner Password (Optional)",
                type="password",
                required=False,
                placeholder="Optional separate permissions password",
                visible_when={"action": "lock"},
            ),
            ToolInputField(
                name="output_path",
                label="Output PDF Path (Optional)",
                type="save_file",
                required=False,
                accept=["pdf"],
                save_default_ext="pdf",
                placeholder="Defaults to <name>_locked.pdf or <name>_unlocked.pdf",
            ),
        ],
        preview_output=preview_pdf_password,
        runner=run_pdf_password,
    )
)
