from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path, format_size


MAGIC = b"PYHACKS1"
SALT_LEN = 16
NONCE_LEN = 12
ITERATIONS = 600_000


def _derive_key(password: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(password.encode("utf-8"))


def _resolve_output(src: Path, action: str, raw_output: object) -> Path:
    cleaned = clean_path(raw_output)
    if cleaned:
        return Path(cleaned)
    if action == "encrypt":
        return src.with_name(f"{src.name}.enc")
    if src.suffix.lower() == ".enc":
        return src.with_name(src.stem)
    return src.with_name(f"{src.stem}_decrypted{src.suffix}")


def preview_file_encrypt_decrypt(params: dict[str, Any]) -> PreviewResult:
    raw_file = clean_path(params.get("file_path"))
    action = str(params.get("action") or "encrypt")
    password = str(params.get("password") or "")
    confirm_password = str(params.get("confirm_password") or "")
    overwrite = bool(params.get("overwrite", False))

    if not raw_file:
        return PreviewResult(valid=False, errors=["Select a file to encrypt or decrypt."])

    src = Path(raw_file)
    if not src.is_file():
        return PreviewResult(valid=False, errors=[f"File not found: {src}"])

    errors: list[str] = []
    warnings: list[str] = []

    if not password:
        errors.append("Enter a password.")
    if action == "encrypt" and confirm_password and password != confirm_password:
        errors.append("Passwords do not match.")
    if action == "decrypt":
        header = src.read_bytes()[: len(MAGIC)]
        if header != MAGIC:
            errors.append("This file does not appear to be a PyHacks AES-256-GCM (.enc) file.")

    output = _resolve_output(src, action, params.get("output_path"))
    if output.resolve(strict=False) == src.resolve(strict=False):
        errors.append("Output path cannot overwrite the original file.")

    exists = output.exists()
    if exists and not overwrite:
        warnings.append(f"{output.name} already exists. Confirm overwrite or pick another path.")

    valid = len(errors) == 0
    verb = "AES-256-GCM encrypt" if action == "encrypt" else "decrypt"
    return PreviewResult(
        valid=valid,
        output_paths=[str(output)],
        output_exists=exists,
        existing_paths=[str(output)] if exists else [],
        resolved_inputs=[str(src)],
        warnings=warnings,
        errors=errors,
        summary=f"Ready to {verb} {src.name} ({format_size(src.stat().st_size)}) -> {output.name}"
        if valid
        else None,
    )


def run_file_encrypt_decrypt(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_file_encrypt_decrypt(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid encryption settings.")

    src = Path(preview.resolved_inputs[0])
    output = Path(preview.output_paths[0])
    action = str(params.get("action") or "encrypt")
    password = str(params.get("password") or "")
    overwrite = bool(params.get("overwrite", False))

    if action == "encrypt":
        ctx.log(f"Deriving 256-bit key via PBKDF2-HMAC-SHA256 ({ITERATIONS:,} iterations)...")
        ctx.progress(20, 100, "Deriving encryption key...", percent=20.0)
        salt = os.urandom(SALT_LEN)
        nonce = os.urandom(NONCE_LEN)
        key = _derive_key(password, salt, ITERATIONS)

        ctx.log(f"Encrypting {src.name} with AES-256-GCM...")
        ctx.progress(55, 100, "Encrypting payload...", percent=55.0)
        plaintext = src.read_bytes()
        aad = MAGIC + struct.pack(">I", ITERATIONS) + salt + nonce
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
        blob = aad + ciphertext

        atomic_write_file(output, lambda tmp: tmp.write_bytes(blob), overwrite=overwrite)
        summary = f"Encrypted {src.name} -> {output.name} (original untouched)"
    else:
        raw = src.read_bytes()
        header_len = len(MAGIC) + 4 + SALT_LEN + NONCE_LEN
        if len(raw) < header_len + 16 or raw[: len(MAGIC)] != MAGIC:
            raise ValueError("Invalid or corrupted PyHacks .enc file.")

        iters = struct.unpack(">I", raw[len(MAGIC) : len(MAGIC) + 4])[0]
        salt_start = len(MAGIC) + 4
        salt = raw[salt_start : salt_start + SALT_LEN]
        nonce = raw[salt_start + SALT_LEN : header_len]
        aad = raw[:header_len]
        ciphertext = raw[header_len:]

        ctx.log(f"Deriving key (PBKDF2-SHA256, {iters:,} iterations) & verifying GCM tag...")
        ctx.progress(30, 100, "Verifying password & authenticating...", percent=30.0)
        key = _derive_key(password, salt, iters)

        try:
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            raise ValueError(
                "Decryption failed: incorrect password or the encrypted file was tampered with."
            ) from exc

        ctx.progress(80, 100, f"Writing {output.name}...", percent=80.0)
        atomic_write_file(output, lambda tmp: tmp.write_bytes(plaintext), overwrite=overwrite)
        summary = f"Decrypted {src.name} -> {output.name}"

    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(output)],
        summary=summary,
        metrics={"action": action, "output_size_bytes": output.stat().st_size},
    )


registry.register(
    ToolSpec(
        id="file_encrypt_decrypt",
        title="File Encrypt / Decrypt (AES-256)",
        section="files_cleanup",
        description="Password-based authenticated AES-256-GCM file encryption (PBKDF2-SHA256) saving to .enc without modifying originals.",
        icon="KeyRound",
        inputs=[
            ToolInputField(
                name="file_path",
                label="Target File",
                type="file",
                required=True,
            ),
            ToolInputField(
                name="action",
                label="Operation",
                type="select",
                required=True,
                default="encrypt",
                options=[
                    SelectOption(label="Encrypt File -> .enc (AES-256-GCM)", value="encrypt"),
                    SelectOption(label="Decrypt .enc File -> Original", value="decrypt"),
                ],
            ),
            ToolInputField(
                name="password",
                label="Passphrase",
                type="password",
                required=True,
                placeholder="Enter a strong passphrase",
            ),
            ToolInputField(
                name="confirm_password",
                label="Confirm Passphrase (Optional Check)",
                type="password",
                required=False,
                placeholder="Re-enter passphrase to prevent typos",
                visible_when={"action": "encrypt"},
            ),
            ToolInputField(
                name="output_path",
                label="Output File Path (Optional)",
                type="save_file",
                required=False,
                placeholder="Defaults to <file>.enc or strips .enc beside the input",
            ),
        ],
        preview_output=preview_file_encrypt_decrypt,
        runner=run_file_encrypt_decrypt,
    )
)
