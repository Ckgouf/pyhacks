from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .core.plugins import resolve_dependency_model
from .jobs import JobContext
from .models import (
    ExternalDependency,
    PreviewResult,
    SectionSpec,
    ToolInputField,
    ToolMetadata,
    ToolResult,
    ToolUiMode,
)


SECTIONS: list[SectionSpec] = [
    SectionSpec(
        id="converters",
        title="Converters",
        description="Transform documents, images, spreadsheets, Markdown, and media between formats.",
        icon="ArrowLeftRight",
        planned_tools=[],
    ),
    SectionSpec(
        id="pdf_lifehacks",
        title="PDF Lifehacks",
        description="Merge, split, extract, compress, rotate, watermark, lock/unlock, and OCR PDFs.",
        icon="FileText",
        planned_tools=[],
    ),
    SectionSpec(
        id="image_media",
        title="Image & Media Hacks",
        description="Batch resize, compress to target size, strip EXIF metadata, and build photo collages.",
        icon="Image",
        planned_tools=[],
    ),
    SectionSpec(
        id="files_cleanup",
        title="Files & Folder Cleanup",
        description="Dry-run previewed bulk renaming, auto-sorting, deduplication, Recycle Bin cleanup, and batch zip.",
        icon="FolderKanban",
        planned_tools=[],
    ),
    SectionSpec(
        id="text_utilities",
        title="Text, Study & Quick Utilities",
        description="Everyday lightweight generators and quick productivity tools.",
        icon="Sparkles",
        planned_tools=[],
    ),
]


@dataclass
class ToolSpec:
    id: str
    title: str
    section: str
    description: str
    icon: str
    inputs: list[ToolInputField]
    preview_output: Callable[[dict[str, Any]], PreviewResult]
    runner: Callable[[dict[str, Any], JobContext], ToolResult]
    dependencies: list[ExternalDependency] = field(default_factory=list)
    supports_overwrite_prompt: bool = True
    requires_preview_confirmation: bool = False
    ui_mode: ToolUiMode = "standard"
    non_destructive_note: str = "Original input files are never modified."

    def to_metadata(self) -> ToolMetadata:
        resolved_deps = [resolve_dependency_model(dep) for dep in self.dependencies]
        return ToolMetadata(
            id=self.id,
            title=self.title,
            section=self.section,
            description=self.description,
            icon=self.icon,
            inputs=self.inputs,
            dependencies=resolved_deps,
            supports_overwrite_prompt=self.supports_overwrite_prompt,
            requires_preview_confirmation=self.requires_preview_confirmation,
            ui_mode=self.ui_mode,
            non_destructive_note=self.non_destructive_note,
        )


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._sections: dict[str, SectionSpec] = {s.id: s for s in SECTIONS}

    def register(self, spec: ToolSpec) -> ToolSpec:
        if spec.section not in self._sections:
            raise ValueError(f"Unknown section '{spec.section}' for tool '{spec.id}'")
        if spec.id in self._tools:
            raise ValueError(f"Duplicate tool id '{spec.id}'")
        self._tools[spec.id] = spec
        return spec

    def get(self, tool_id: str) -> ToolSpec | None:
        return self._tools.get(tool_id)

    def list_tools(self) -> list[ToolMetadata]:
        return [spec.to_metadata() for spec in self._tools.values()]

    def list_sections(self) -> list[SectionSpec]:
        return list(self._sections.values())


registry = ToolRegistry()
