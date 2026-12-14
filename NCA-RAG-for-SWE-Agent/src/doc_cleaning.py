"""Shared Markdown cleaning and fence-aware heading parsing.

Used by every chunker except the `mdh23` baseline, which keeps the raw text.
"""

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

FENCE_RE = re.compile(r"^\s*(?:>\s*)?(```|~~~)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LINK_RE = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
MARKER_RE = re.compile(r"\[(?:tab|accordion|![A-Za-z]+)\]\s*")
THEME_RE = re.compile(r"\s+theme=\{null\}")
HTML_TAG_RE = re.compile(r"<[^>\n]+>")
TAB_LABEL_RE = re.compile(r'^===\s+"([^"]+)"\s*$')

RUFF_TOML_NOTE = "(ruff.toml: same keys without the tool.ruff prefix)"


def is_fence(line: str) -> bool:
    """True if the line opens or closes a code fence (also inside a blockquote)."""
    return bool(FENCE_RE.match(line))


def _drop_documentation_index(lines: List[str]) -> List[str]:
    """Drop the Mintlify `> ## Documentation Index` blockquote at the top of a page."""
    for i, line in enumerate(lines[:10]):
        if line.lstrip().startswith("> ## Documentation Index"):
            j = i
            while j < len(lines) and lines[j].startswith(">"):
                j += 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            return lines[:i] + lines[j:]
    return lines


def _collapse_tab_pairs(lines: List[str]) -> List[str]:
    """Collapse MkDocs `=== "pyproject.toml"` / `=== "ruff.toml"` tab pairs.

    The pyproject.toml block is kept (dedented); the ruff.toml block is replaced by a note.
    """

    def read_block(start: int) -> Tuple[List[str], int]:
        block: List[str] = []
        k = start
        while k < len(lines) and (not lines[k].strip() or lines[k].startswith("    ")):
            block.append(lines[k][4:] if lines[k].startswith("    ") else "")
            k += 1
        while block and not block[-1].strip():
            block.pop()
        while block and not block[0].strip():
            block.pop(0)
        return block, k

    out: List[str] = []
    i = 0
    while i < len(lines):
        m = TAB_LABEL_RE.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        label = m.group(1)
        block, j = read_block(i + 1)
        if label == "pyproject.toml":
            out.append("pyproject.toml:")
            out.extend(block)
            # Look for the matching ruff.toml tab right after it.
            k = j
            while k < len(lines) and not lines[k].strip():
                k += 1
            m2 = TAB_LABEL_RE.match(lines[k]) if k < len(lines) else None
            if m2 and m2.group(1) == "ruff.toml":
                _, j = read_block(k + 1)
                out.append(RUFF_TOML_NOTE)
            out.append("")
        else:
            out.append(f"{label}:")
            out.extend(block)
            out.append("")
        i = j
    return out


def clean_markdown(text: str) -> str:
    """Remove export boilerplate and link noise from a Markdown doc."""
    lines = text.splitlines()
    lines = _drop_documentation_index(lines)
    lines = _collapse_tab_pairs(lines)

    out: List[str] = []
    in_fence = False
    for line in lines:
        if is_fence(line):
            in_fence = not in_fence
            out.append(THEME_RE.sub("", line).rstrip())
            continue
        if in_fence:
            out.append(MARKER_RE.sub("", line) if "[tab]" in line else line)
            continue
        line = MARKER_RE.sub("", line)
        line = LINK_RE.sub(r"\1", line)
        out.append(line.rstrip())

    # Collapse runs of blank lines.
    cleaned: List[str] = []
    for line in out:
        if not line.strip() and cleaned and not cleaned[-1].strip():
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip() + "\n"


def clean_heading(text: str) -> str:
    """Strip Markdown/HTML decoration from a heading line's text."""
    text = HTML_TAG_RE.sub("", text)
    text = LINK_RE.sub(r"\1", text)
    return text.replace("`", "").strip()


@dataclass
class Section:
    """A run of lines under one heading path."""
    path: List[str]
    level: int
    lines: List[str] = field(default_factory=list)

    @property
    def body(self) -> str:
        return "\n".join(self.lines).strip()


def split_sections(text: str, split_levels: Tuple[int, ...] = (2, 3)) -> Tuple[Optional[str], List[Section]]:
    """Fence-aware split on the given heading levels.

    Lines inside ``` fences are never headings. Headings of other levels stay in the body.

    Returns:
        (h1 title or None, list of sections). The first section holds the text before the
        first split heading, with an empty path.
    """
    h1: Optional[str] = None
    stack: List[Tuple[int, str]] = []
    sections: List[Section] = [Section(path=[], level=1)]
    in_fence = False
    for line in text.splitlines():
        if is_fence(line):
            in_fence = not in_fence
            sections[-1].lines.append(line)
            continue
        m = None if in_fence else HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            title = clean_heading(m.group(2))
            if level == 1 and h1 is None:
                h1 = title
                continue
            if level in split_levels:
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, title))
                sections.append(Section(path=[t for _, t in stack], level=level))
                continue
        sections[-1].lines.append(line)
    return h1, [s for s in sections if s.body or s.path]
