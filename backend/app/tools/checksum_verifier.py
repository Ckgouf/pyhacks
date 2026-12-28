from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import clean_path, format_size


def preview_checksum_verifier(params: dict[str, Any]) -> PreviewResult:
    raw_file = clean_path(params.get("file_path"))
    if not raw_file:
        return PreviewResult(valid=False, errors=["Select a file to hash or verify."])

    src = Path(raw_file)
    if not src.is_file():
        return PreviewResult(valid=False, errors=[f"File not found: {src}"])

    expected = str(params.get("expected_hash") or "").strip()
    action = "compute & compare" if expected else "compute SHA-256 / SHA-512 / MD5"
    return PreviewResult(
        valid=True,
        output_paths=[str(src)],
        resolved_inputs=[str(src)],
        summary=f"Ready to {action} for {src.name} ({format_size(src.stat().st_size)})",
    )


def run_checksum_verifier(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_checksum_verifier(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid checksum input.")

    src = Path(preview.resolved_inputs[0])
    algo = str(params.get("algorithm") or "all").lower()
    expected = str(params.get("expected_hash") or "").strip().lower().replace(" ", "")

    total_bytes = src.stat().st_size
    hashers: dict[str, Any] = {}
    if algo in ("all", "sha256"):
        hashers["sha256"] = hashlib.sha256()
    if algo in ("all", "md5"):
        hashers["md5"] = hashlib.md5()
    if algo in ("all", "sha512"):
        hashers["sha512"] = hashlib.sha512()

    ctx.log(f"Streaming {src.name} ({format_size(total_bytes)}) to compute checksums...")
    read_so_far = 0
    with src.open("rb") as fh:
        while True:
            chunk = fh.read(524288)
            if not chunk:
                break
            for h in hashers.values():
                h.update(chunk)
            read_so_far += len(chunk)
            if total_bytes > 0:
                ctx.progress(
                    read_so_far,
                    total_bytes,
                    f"Hashed {format_size(read_so_far)} / {format_size(total_bytes)}",
                    percent=min(95.0, (read_so_far / total_bytes) * 95.0),
                )

    digests = {k: h.hexdigest() for k, h in hashers.items()}
    for name, digest in digests.items():
        ctx.log(f"{name.upper()}: {digest}")

    matched_algo: str | None = None
    verified: bool | None = None
    if expected:
        for name, digest in digests.items():
            if digest.lower() == expected:
                matched_algo = name.upper()
                verified = True
                break
        if verified:
            summary = f"MATCH ({matched_algo}): Checksum verified for {src.name}"
            ctx.log(summary, level="success")
        else:
            verified = False
            summary = f"MISMATCH: Expected hash did NOT match {src.name}"
            ctx.log(summary, level="error")
            raise ValueError(
                f"Checksum MISMATCH! Expected {expected}, got "
                + ", ".join(f"{k.upper()}={v}" for k, v in digests.items())
            )
    else:
        primary = digests.get("sha256") or next(iter(digests.values()))
        summary = f"Computed checksums for {src.name} (SHA-256: {primary[:16]}...)"
        ctx.log(summary, level="success")

    return ToolResult(
        output_paths=[str(src)],
        summary=summary,
        metrics={
            "digests": digests,
            "verified": verified,
            "matched_algorithm": matched_algo,
        },
    )


registry.register(
    ToolSpec(
        id="checksum_verifier",
        title="Checksum Verifier (SHA-256 / MD5)",
        section="files_cleanup",
        description="Compute streaming SHA-256, SHA-512, and MD5 hashes for any file and verify integrity against an expected checksum.",
        icon="Fingerprint",
        supports_overwrite_prompt=False,
        non_destructive_note="100% read-only integrity check — never modifies the file.",
        inputs=[
            ToolInputField(
                name="file_path",
                label="File to Hash / Verify",
                type="file",
                required=True,
            ),
            ToolInputField(
                name="algorithm",
                label="Hash Algorithm",
                type="select",
                required=True,
                default="all",
                options=[
                    SelectOption(label="All (SHA-256 + MD5 + SHA-512)", value="all"),
                    SelectOption(label="SHA-256 Only", value="sha256"),
                    SelectOption(label="MD5 Only", value="md5"),
                    SelectOption(label="SHA-512 Only", value="sha512"),
                ],
            ),
            ToolInputField(
                name="expected_hash",
                label="Expected Hash to Compare (Optional)",
                type="text",
                required=False,
                placeholder="Paste SHA-256 / MD5 / SHA-512 hex digest to verify match",
            ),
        ],
        preview_output=preview_checksum_verifier,
        runner=run_checksum_verifier,
    )
)
