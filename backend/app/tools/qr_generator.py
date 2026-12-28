from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

import qrcode
from qrcode.constants import (
    ERROR_CORRECT_H,
    ERROR_CORRECT_L,
    ERROR_CORRECT_M,
    ERROR_CORRECT_Q,
)

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


EC_MAP = {
    "L": ERROR_CORRECT_L,
    "M": ERROR_CORRECT_M,
    "Q": ERROR_CORRECT_Q,
    "H": ERROR_CORRECT_H,
}


def _escape_wifi(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace(":", "\\:")
    )


def build_qr_payload(params: dict[str, Any]) -> tuple[str, list[str]]:
    qr_type = str(params.get("qr_type") or "url")
    errors: list[str] = []

    if qr_type == "url":
        text = str(params.get("content") or "").strip()
        if not text:
            errors.append("Enter a URL or text to encode.")
        return text, errors

    if qr_type == "wifi":
        ssid = str(params.get("wifi_ssid") or "").strip()
        password = str(params.get("wifi_password") or "")
        encryption = str(params.get("wifi_encryption") or "WPA")
        hidden = "true" if bool(params.get("wifi_hidden", False)) else "false"
        if not ssid:
            errors.append("Enter a Wi-Fi network name (SSID).")
        if encryption != "nopass" and not password:
            errors.append("Enter the Wi-Fi password (or select 'Open / No Password').")
        payload = f"WIFI:T:{encryption};S:{_escape_wifi(ssid)};P:{_escape_wifi(password)};H:{hidden};;"
        return payload, errors

    if qr_type == "vcard":
        full_name = str(params.get("vcard_name") or "").strip()
        phone = str(params.get("vcard_phone") or "").strip()
        email = str(params.get("vcard_email") or "").strip()
        org = str(params.get("vcard_org") or "").strip()
        url = str(params.get("vcard_url") or "").strip()
        if not full_name:
            errors.append("Enter at least a full name for the vCard contact.")
        lines = [
            "BEGIN:VCARD",
            "VERSION:3.0",
            f"FN:{full_name}",
            f"N:{full_name};;;;",
        ]
        if org:
            lines.append(f"ORG:{org}")
        if phone:
            lines.append(f"TEL;TYPE=CELL:{phone}")
        if email:
            lines.append(f"EMAIL:{email}")
        if url:
            lines.append(f"URL:{url}")
        lines.append("END:VCARD")
        return "\n".join(lines), errors

    return "", [f"Unsupported QR type: {qr_type}"]


def _render_qr_png_bytes(payload: str, params: dict[str, Any]) -> bytes:
    ec_level = EC_MAP.get(str(params.get("error_correction") or "M").upper(), ERROR_CORRECT_M)
    box_size = max(4, min(24, int(params.get("box_size") or 10)))
    border = max(1, min(10, int(params.get("border") if params.get("border") not in (None, "") else 4)))
    fg = str(params.get("fill_color") or "#09090b")
    bg = str(params.get("back_color") or "#ffffff")

    qr = qrcode.QRCode(
        version=None,
        error_correction=ec_level,
        box_size=box_size,
        border=border,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color=fg, back_color=bg).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _resolve_output(params: dict[str, Any]) -> Path:
    cleaned = clean_path(params.get("output_path"))
    if cleaned:
        out = Path(cleaned)
        return out if out.suffix.lower() == ".png" else out.with_suffix(".png")
    qr_type = str(params.get("qr_type") or "url")
    default_dir = Path.home() / "Downloads"
    if not default_dir.is_dir():
        default_dir = Path.home()
    return default_dir / f"pyhacks_qr_{qr_type}.png"


def preview_qr_generator(params: dict[str, Any]) -> PreviewResult:
    payload, errors = build_qr_payload(params)
    output = _resolve_output(params)
    overwrite = bool(params.get("overwrite", False))
    exists = output.exists()
    warnings: list[str] = []
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another save path.")

    extra: dict[str, Any] = {"payload_text": payload}
    if not errors and payload:
        try:
            png_bytes = _render_qr_png_bytes(payload, params)
            b64 = base64.b64encode(png_bytes).decode("ascii")
            extra["qr_data_url"] = f"data:image/png;base64,{b64}"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Failed to render QR code: {exc}")

    valid = len(errors) == 0
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        warnings=warnings,
        errors=errors,
        summary=f"Ready to save QR code ({len(payload)} chars) -> {output.name}" if valid else None,
        extra=extra,
    )


def run_qr_generator(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_qr_generator(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid QR code fields.")

    payload = str(preview.extra["payload_text"])
    output = Path(preview.output_paths[0])
    overwrite = bool(params.get("overwrite", False))

    ctx.log(f"Generating PNG QR code ({len(payload)} characters)...")
    ctx.progress(30, 100, "Encoding QR matrix...", percent=30.0)
    png_bytes = _render_qr_png_bytes(payload, params)

    ctx.progress(80, 100, f"Saving {output.name}...", percent=80.0)
    atomic_write_file(output, lambda tmp: tmp.write_bytes(png_bytes), overwrite=overwrite)

    summary = f"Saved QR code PNG to {output.name}"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={
            "payload_length": len(payload),
            "output_size_bytes": output.stat().st_size,
        },
    )


registry.register(
    ToolSpec(
        id="qr_generator",
        title="QR Code Generator",
        section="text_utilities",
        description="Generate crisp PNG QR codes for URLs/Text, Wi-Fi networks, and Contact vCards with live instant preview.",
        icon="QrCode",
        ui_mode="qr_generator",
        inputs=[
            ToolInputField(
                name="qr_type",
                label="QR Type",
                type="select",
                required=True,
                default="url",
                options=[
                    SelectOption(label="URL / Plain Text", value="url"),
                    SelectOption(label="Wi-Fi Network", value="wifi"),
                    SelectOption(label="Contact (vCard)", value="vcard"),
                ],
            ),
            # URL / Text tab
            ToolInputField(
                name="content",
                label="URL or Text",
                type="textarea",
                required=True,
                placeholder="https://example.com or any text...",
                visible_when={"qr_type": "url"},
            ),
            # Wi-Fi tab
            ToolInputField(
                name="wifi_ssid",
                label="Network Name (SSID)",
                type="text",
                required=True,
                placeholder="MyHomeWiFi",
                visible_when={"qr_type": "wifi"},
            ),
            ToolInputField(
                name="wifi_encryption",
                label="Security",
                type="select",
                required=True,
                default="WPA",
                visible_when={"qr_type": "wifi"},
                options=[
                    SelectOption(label="WPA / WPA2 / WPA3", value="WPA"),
                    SelectOption(label="WEP", value="WEP"),
                    SelectOption(label="Open / No Password", value="nopass"),
                ],
            ),
            ToolInputField(
                name="wifi_password",
                label="Wi-Fi Password",
                type="password",
                required=False,
                placeholder="Enter Wi-Fi passphrase",
                visible_when={"qr_type": "wifi"},
            ),
            ToolInputField(
                name="wifi_hidden",
                label="Hidden Network",
                type="boolean",
                required=False,
                default=False,
                visible_when={"qr_type": "wifi"},
            ),
            # vCard tab
            ToolInputField(
                name="vcard_name",
                label="Full Name",
                type="text",
                required=True,
                placeholder="Jane Doe",
                visible_when={"qr_type": "vcard"},
            ),
            ToolInputField(
                name="vcard_phone",
                label="Phone Number",
                type="text",
                required=False,
                placeholder="+1 555 010 9988",
                visible_when={"qr_type": "vcard"},
            ),
            ToolInputField(
                name="vcard_email",
                label="Email Address",
                type="text",
                required=False,
                placeholder="jane@example.com",
                visible_when={"qr_type": "vcard"},
            ),
            ToolInputField(
                name="vcard_org",
                label="Organization / Company",
                type="text",
                required=False,
                placeholder="Acme Labs",
                visible_when={"qr_type": "vcard"},
            ),
            ToolInputField(
                name="vcard_url",
                label="Website (Optional)",
                type="text",
                required=False,
                placeholder="https://example.com",
                visible_when={"qr_type": "vcard"},
            ),
            # Shared styling + output
            ToolInputField(
                name="fill_color",
                label="Foreground Color",
                type="color",
                required=False,
                default="#09090b",
            ),
            ToolInputField(
                name="back_color",
                label="Background Color",
                type="color",
                required=False,
                default="#ffffff",
            ),
            ToolInputField(
                name="box_size",
                label="Pixel Scale (4-24)",
                type="integer",
                required=False,
                default=10,
                min_value=4,
                max_value=24,
            ),
            ToolInputField(
                name="error_correction",
                label="Error Correction",
                type="select",
                required=False,
                default="M",
                options=[
                    SelectOption(label="Low (7%)", value="L"),
                    SelectOption(label="Medium (15%)", value="M"),
                    SelectOption(label="Quartile (25%)", value="Q"),
                    SelectOption(label="High (30%)", value="H"),
                ],
            ),
            ToolInputField(
                name="output_path",
                label="Save PNG Path (Optional)",
                type="save_file",
                required=False,
                accept=["png"],
                save_default_ext="png",
                placeholder="Defaults to Downloads/pyhacks_qr_<type>.png",
            ),
        ],
        preview_output=preview_qr_generator,
        runner=run_qr_generator,
    )
)
