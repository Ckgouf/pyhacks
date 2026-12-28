from __future__ import annotations

import csv
import html
import json
import random
import re
from pathlib import Path
from typing import Any

import fitz
from docx import Document
from docx.shared import Pt

from ..jobs import JobContext
from ..models import PreviewResult, SelectOption, ToolInputField, ToolResult
from ..registry import ToolSpec, registry
from ._common import atomic_write_file, clean_path


def _load_question_bank(path: Path) -> list[dict[str, Any]]:
    """Load questions from CSV, JSON, or Markdown.
    Normalized format: {"question": str, "choices": list[str], "answer": str}
    """
    ext = path.suffix.lower()
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    questions: list[dict[str, Any]] = []

    if ext == ".json":
        raw = json.loads(text)
        items = raw.get("questions", raw) if isinstance(raw, dict) else raw
        for item in items:
            if not isinstance(item, dict):
                continue
            q = str(item.get("question") or item.get("prompt") or "").strip()
            if not q:
                continue
            choices = [str(c).strip() for c in (item.get("choices") or item.get("options") or []) if str(c).strip()]
            ans = str(item.get("answer") or item.get("correct") or "").strip()
            questions.append({"question": q, "choices": choices, "answer": ans})
    elif ext == ".csv":
        reader = csv.DictReader(text.splitlines())
        for row in reader:
            norm = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            q = norm.get("question") or norm.get("prompt") or ""
            if not q:
                continue
            choices = [
                norm[k]
                for k in ("a", "b", "c", "d", "e", "option_a", "option_b", "option_c", "option_d")
                if norm.get(k)
            ]
            if not choices and norm.get("choices"):
                choices = [c.strip() for c in norm["choices"].split("|") if c.strip()]
            ans = norm.get("answer") or norm.get("correct") or ""
            # Resolve letter answer ("A", "B") to actual choice text so shuffling tracks the right option!
            if ans.upper() in ("A", "B", "C", "D", "E") and choices:
                idx = ord(ans.upper()) - ord("A")
                if 0 <= idx < len(choices):
                    ans = choices[idx]
            questions.append({"question": q, "choices": choices, "answer": ans})
    else:
        # Markdown question bank:
        # 1. Question text?
        # - Choice 1
        # - *Correct choice*  OR  Answer: Choice 1
        blocks = re.split(r"\n\s*\n", text.strip())
        for block in blocks:
            lines = [l.strip() for l in block.splitlines() if l.strip()]
            if not lines:
                continue
            q = re.sub(r"^(?:#+\s*|\d+[.)]\s*|Q\d*[:.]\s*)", "", lines[0]).strip()
            choices: list[str] = []
            ans = ""
            for line in lines[1:]:
                if re.match(r"^(?:answer|ans|key)\s*[:=]", line, re.I):
                    ans = re.split(r"[:=]", line, 1)[1].strip()
                elif re.match(r"^[-*+]\s+|^[A-Ea-e][.)]\s+", line):
                    opt = re.sub(r"^[-*+]\s+|^[A-Ea-e][.)]\s+", "", line).strip()
                    if opt.startswith("*") and opt.endswith("*") and len(opt) > 2:
                        opt = opt.strip("*").strip()
                        ans = opt
                    choices.append(opt)
            if q:
                questions.append({"question": q, "choices": choices, "answer": ans})

    return questions


def _resolve_output_dir(src: Path, raw_dir: object) -> Path:
    cleaned = clean_path(raw_dir)
    if cleaned:
        return Path(cleaned)
    return src.parent / f"{src.stem}_exams"


def preview_exam_generator(params: dict[str, Any]) -> PreviewResult:
    raw_bank = clean_path(params.get("bank_path"))
    if not raw_bank:
        return PreviewResult(valid=False, errors=["Select a question bank file (.csv, .json, or .md)."])

    src = Path(raw_bank)
    if not src.is_file() or src.suffix.lower() not in (".csv", ".json", ".md", ".txt"):
        return PreviewResult(valid=False, errors=["Supported question banks: .csv, .json, .md, .txt."])

    try:
        questions = _load_question_bank(src)
    except Exception as exc:  # noqa: BLE001
        return PreviewResult(valid=False, errors=[f"Could not parse question bank: {exc}"])

    if not questions:
        return PreviewResult(
            valid=False,
            errors=["No questions were parsed from this file. Check CSV headers (question, a, b, c, d, answer) or JSON/MD format."],
        )

    variants = max(1, min(6, int(params.get("num_variants") or 3)))
    fmt = str(params.get("export_format") or "docx").lower()
    out_dir = _resolve_output_dir(src, params.get("output_dir"))
    labels = [chr(ord("A") + i) for i in range(variants)]
    return PreviewResult(
        valid=True,
        output_paths=[str(out_dir)],
        resolved_inputs=[str(src)],
        summary=f"Parsed {len(questions)} questions -> will generate Forms {', '.join(labels)} + Answer Keys as .{fmt.upper()} in {out_dir.name}/",
    )


def _export_variant_docx(
    title: str,
    form_label: str,
    items: list[dict[str, Any]],
    exam_path: Path,
    key_path: Path,
    overwrite: bool,
) -> None:
    # Student exam paper
    doc = Document()
    doc.add_heading(f"{title} — Form {form_label}", level=1)
    doc.add_paragraph("Name: _____________________________    Date: _______________")

    key_lines: list[str] = []
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for idx, q in enumerate(items, start=1):
        p = doc.add_paragraph()
        run = p.add_run(f"{idx}. {q['question']}")
        run.bold = True
        run.font.size = Pt(11)

        answer_letter = ""
        if q["choices"]:
            for c_idx, opt in enumerate(q["choices"]):
                letter = letters[c_idx % len(letters)]
                doc.add_paragraph(f"    {letter}) {opt}")
                if q["answer"] and opt.strip().lower() == q["answer"].strip().lower():
                    answer_letter = f"{letter}) {opt}"
            key_lines.append(f"{idx}. {answer_letter or q['answer'] or '(Open)'}")
        else:
            doc.add_paragraph("    ______________________________________________________")
            key_lines.append(f"{idx}. {q['answer'] or '(Open)'}")

    atomic_write_file(exam_path, lambda tmp: doc.save(str(tmp)), overwrite=overwrite)

    # Matching Answer Key
    kdoc = Document()
    kdoc.add_heading(f"{title} — Answer Key (Form {form_label})", level=1)
    for line in key_lines:
        kdoc.add_paragraph(line)
    atomic_write_file(key_path, lambda tmp: kdoc.save(str(tmp)), overwrite=overwrite)


def _export_variant_pdf(
    title: str,
    form_label: str,
    items: list[dict[str, Any]],
    exam_path: Path,
    key_path: Path,
    overwrite: bool,
) -> None:
    css = """
    body { font-family: sans-serif; font-size: 11pt; line-height: 1.45; color: #111827; }
    h1 { font-size: 17pt; border-bottom: 1pt solid #d4d4d8; padding-bottom: 4pt; margin-bottom: 8pt; }
    .meta { color: #52525b; margin-bottom: 14pt; font-size: 10pt; }
    .q { margin-bottom: 10pt; }
    .qt { font-weight: bold; margin-bottom: 3pt; }
    .opt { margin-left: 14pt; margin-bottom: 2pt; }
    """
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    q_blocks: list[str] = []
    key_blocks: list[str] = []

    for idx, q in enumerate(items, start=1):
        opts_html = []
        ans_display = ""
        if q["choices"]:
            for c_idx, opt in enumerate(q["choices"]):
                letter = letters[c_idx % len(letters)]
                opts_html.append(f"<div class='opt'>{letter}) {html.escape(opt)}</div>")
                if q["answer"] and opt.strip().lower() == q["answer"].strip().lower():
                    ans_display = f"{letter}) {opt}"
            key_blocks.append(f"<div class='q'><b>{idx}.</b> {html.escape(ans_display or q['answer'] or '(Open)')}</div>")
        else:
            opts_html.append("<div class='opt'>________________________________________________</div>")
            key_blocks.append(f"<div class='q'><b>{idx}.</b> {html.escape(q['answer'] or '(Open)')}</div>")
        q_blocks.append(
            f"<div class='q'><div class='qt'>{idx}. {html.escape(q['question'])}</div>{''.join(opts_html)}</div>"
        )

    def _render_html(html_body: str, target: Path) -> None:
        mediabox = fitz.Rect(0, 0, 595, 842)
        rect = fitz.Rect(48, 48, 547, 794)

        def _write(tmp: Path) -> None:
            story = fitz.Story(html=html_body, user_css=css)
            writer = fitz.DocumentWriter(str(tmp))
            try:
                more = True
                while more:
                    dev = writer.begin_page(mediabox)
                    more, _ = story.place(rect)
                    story.draw(dev)
                    writer.end_page()
            finally:
                writer.close()

        atomic_write_file(target, _write, overwrite=overwrite)

    exam_html = (
        f"<html><body><h1>{html.escape(title)} — Form {form_label}</h1>"
        "<div class='meta'>Name: _______________________________ &nbsp;&nbsp; Date: _______________</div>"
        f"{''.join(q_blocks)}</body></html>"
    )
    key_html = (
        f"<html><body><h1>{html.escape(title)} — Answer Key (Form {form_label})</h1>"
        f"{''.join(key_blocks)}</body></html>"
    )
    _render_html(exam_html, exam_path)
    _render_html(key_html, key_path)


def run_exam_generator(params: dict[str, Any], ctx: JobContext) -> ToolResult:
    preview = preview_exam_generator(params)
    if not preview.valid:
        raise ValueError("; ".join(preview.errors) or "Invalid exam generator settings.")

    src = Path(preview.resolved_inputs[0])
    out_dir = Path(preview.output_paths[0])
    title = str(params.get("exam_title") or src.stem.replace("_", " ").title()).strip()
    variants = max(1, min(6, int(params.get("num_variants") or 3)))
    shuffle_choices = bool(params.get("shuffle_choices", True))
    fmt = str(params.get("export_format") or "docx").lower()
    seed = int(params.get("random_seed") or 42)
    overwrite = bool(params.get("overwrite", True))

    base_questions = _load_question_bank(src)
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx.log(f"Generating {variants} shuffled exam form(s) + answer keys ({fmt.upper()})...")

    created: list[str] = []
    for v_idx in range(variants):
        form_label = chr(ord("A") + v_idx)
        rng = random.Random(seed + v_idx * 101)
        shuffled = []
        for q in base_questions:
            choices = list(q["choices"])
            if shuffle_choices and len(choices) > 1:
                rng.shuffle(choices)
            shuffled.append({"question": q["question"], "choices": choices, "answer": q["answer"]})
        rng.shuffle(shuffled)

        exam_file = out_dir / f"{src.stem}_Form_{form_label}.{fmt}"
        key_file = out_dir / f"{src.stem}_Form_{form_label}_AnswerKey.{fmt}"
        if fmt == "pdf":
            _export_variant_pdf(title, form_label, shuffled, exam_file, key_file, overwrite)
        else:
            _export_variant_docx(title, form_label, shuffled, exam_file, key_file, overwrite)

        created.extend([str(exam_file), str(key_file)])
        ctx.log(f"[{v_idx + 1}/{variants}] Created Form {form_label} + Answer Key")
        ctx.progress(v_idx + 1, variants, f"Generated Form {form_label}", percent=15 + ((v_idx + 1) / variants) * 80)

    summary = f"Generated {variants} shuffled exam form(s) + matching answer keys -> {out_dir.name}/"
    ctx.log(summary, level="success")
    return ToolResult(
        output_paths=[str(out_dir)],
        summary=summary,
        metrics={"variants": variants, "questions_per_form": len(base_questions), "files_created": len(created)},
    )


registry.register(
    ToolSpec(
        id="exam_worksheet_generator",
        title="Exam & Worksheet Generator",
        section="text_utilities",
        description="Import a CSV, JSON, or Markdown question bank and export shuffled exam forms (Form A/B/C) with matching answer keys to Word (.docx) or PDF.",
        icon="ClipboardList",
        inputs=[
            ToolInputField(
                name="bank_path",
                label="Question Bank File (.csv, .json, .md)",
                type="file",
                required=True,
                accept=["csv", "json", "md", "txt"],
                description="CSV columns: question, a, b, c, d, answer. JSON: [{question, choices, answer}].",
            ),
            ToolInputField(
                name="exam_title",
                label="Exam / Worksheet Title (Optional)",
                type="text",
                required=False,
                placeholder="e.g. Midterm Exam — Biology 101",
            ),
            ToolInputField(
                name="num_variants",
                label="Number of Shuffled Forms (A, B, C...)",
                type="integer",
                required=True,
                default=3,
                min_value=1,
                max_value=6,
            ),
            ToolInputField(
                name="shuffle_choices",
                label="Also Shuffle Multiple-Choice Options",
                type="boolean",
                required=False,
                default=True,
            ),
            ToolInputField(
                name="export_format",
                label="Export Format",
                type="select",
                required=True,
                default="docx",
                options=[
                    SelectOption(label="Word Document (.docx)", value="docx"),
                    SelectOption(label="Printable PDF (.pdf)", value="pdf"),
                ],
            ),
            ToolInputField(
                name="random_seed",
                label="Shuffle Seed (Reproducible Forms)",
                type="integer",
                required=False,
                default=42,
            ),
            ToolInputField(
                name="output_dir",
                label="Output Folder (Optional)",
                type="folder",
                required=False,
                placeholder="Defaults to <name>_exams/ beside the question bank",
            ),
        ],
        preview_output=preview_exam_generator,
        runner=run_exam_generator,
    )
)
