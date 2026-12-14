
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from typing import Optional, List, Union, Dict, Any, Tuple

from doc_cleaning import clean_markdown, is_fence, split_sections

@dataclass
class Chunk:
    """Represents a discrete semantic chunk of a rule document."""
    chunk_id: str
    doc_id: str
    tags: List[str]
    text: str
    title: str = ""
    kind: str = "section"
    keys: List[str] = field(default_factory=list)


class ChunkingStrategy(ABC):
    """Abstract base class defining the contract for document chunking strategies."""

    def __init__(self, documents: Optional[List[Dict[str, Any]]] = None):
        """
        Initialize the chunking strategy.

        Args:
            documents: Optional list of documents to chunk upon initialization.
        """
        self.documents = documents

    @abstractmethod
    def chunk(self, documents: Union[List[Dict[str, Any]], Dict[str, Any]]) -> List[Chunk]:
        """
        Split document(s) into a flat list of Chunk objects.

        Args:
            documents: A single document dict or a list of document dicts.

        Returns:
            A flat list of Chunk instances.
        """


class RegexChunker(ChunkingStrategy):
    """Chunks documents using a regular expression delimiter."""

    def __init__(self, documents: Optional[List[Dict[str, Any]]] = None, regex: str = r"\n(?=#{2,3}\s)"):
        """
        Initialize the regex-based chunker.

        Args:
            documents: Optional list of documents to chunk.
            regex: Regular expression pattern used to split document text.
        """
        super().__init__(documents)
        self.regex = re.compile(regex)

    def chunk(self, documents: Union[List[Dict[str, Any]], Dict[str, Any]]) -> List[Chunk]:
        """
        Split document(s) into semantic chunks based on the compiled regex pattern.
        Supports both a single document dict and a list of document dicts.

        Args:
            documents: A single document dict or a list of document dicts.

        Returns:
            A flat list of Chunk instances with unique chunk IDs.
        """
        if isinstance(documents, dict):
            doc_list = [documents]
        else:
            doc_list = documents

        chunks: List[Chunk] = []

        for doc in doc_list:
            doc_id = doc["doc_id"]
            tags: List[str] = doc.get("tags", [])
            raw_text = doc["text"]

            sections = self.regex.split(raw_text)

            for idx, sec in enumerate(sections):
                sec_text = sec.strip()
                if not sec_text:
                    continue
                # Unique chunk ID combining document ID and section index
                chunks.append(Chunk(
                    chunk_id=f"{doc_id}_{idx}",
                    doc_id=doc_id,
                    tags=tags,
                    text=sec_text
                ))

        return chunks


class MarkdownHeaderChunker(RegexChunker):
    """Specialized chunker that splits Markdown documents by section headings (## and ###)."""

    def __init__(self, documents: Optional[List[Dict[str, Any]]] = None):
        """
        Initialize the Markdown header chunker.

        Args:
            documents: Optional list of documents to chunk.
        """
        super().__init__(documents, r'\n(?=#{2,3}\s)')

    def chunk(self, documents: Union[List[Dict[str, Any]], Dict[str, Any]]) -> List[Chunk]:
        """
        Chunk Markdown text by heading sections.

        Args:
            documents: A single document dict or a list of document dicts.

        Returns:
            A flat list of Chunk instances.
        """
        return super().chunk(documents)


# ---------------------------------------------------------------------------
# Helpers shared by the new chunkers
# ---------------------------------------------------------------------------

def _doc_list(documents: Union[List[Dict[str, Any]], Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [documents] if isinstance(documents, dict) else list(documents)


def word_count(text: str) -> int:
    return len(text.split())


def pack_windows(text: str, max_words: int, overlap_words: int) -> List[str]:
    """Pack whole lines into windows of at most `max_words` words.

    Consecutive windows share up to `overlap_words` words of trailing lines.
    A single line longer than `max_words` is split into word pieces first.
    """
    lines: List[str] = []
    piece = max(1, max_words // 2)
    for line in text.splitlines():
        words = line.split()
        if len(words) > max_words:
            lines.extend(" ".join(words[i:i + piece]) for i in range(0, len(words), piece))
        else:
            lines.append(line)

    windows: List[str] = []
    current: List[str] = []
    current_words = 0
    new_lines = 0  # lines added since the last emitted window

    def emit() -> None:
        body = "\n".join(current).strip()
        if body:
            windows.append(body)

    for line in lines:
        n = word_count(line)
        if current_words + n > max_words and new_lines > 0:
            emit()
            # Carry the trailing lines (up to overlap_words) into the next window.
            carry: List[str] = []
            carry_words = 0
            for prev in reversed(current):
                w = word_count(prev)
                if carry_words + w > overlap_words:
                    break
                carry.insert(0, prev)
                carry_words += w
            current = carry
            current_words = carry_words
            new_lines = 0
        current.append(line)
        current_words += n
        if line.strip():
            new_lines += 1
    if new_lines > 0 or not windows:
        emit()
    return windows


def _with_prefix(path: List[str], body: str) -> Tuple[str, str]:
    title = " > ".join(path)
    return title, (f"[{title}]\n{body}" if title else body)


def _root_title(h1: Optional[str], tags: List[str]) -> str:
    """Document title for heading paths, e.g. 'The Ruff Linter' or 'Semgrep CLI reference'."""
    tool = tags[0] if tags else ""
    title = h1 or tool
    if tool and tool.lower() not in title.lower():
        title = f"{tool.capitalize()} {title}"
    return title


# ---------------------------------------------------------------------------
# Key extraction (CLI flags, config keys, rule codes, suppression comments)
# ---------------------------------------------------------------------------

FLAG_RE = re.compile(r"(?<![\w-])(--?[A-Za-z][\w-]*)")
LONG_FLAG_RE = re.compile(r"(?<![\w-])(--[a-z][\w-]*)")
RULE_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,4}\d{2,4})(?![A-Za-z0-9])")
TOML_KEY_RE = re.compile(r"^\s*([a-z][a-z0-9_-]*)\s*=")
SETTING_RE = re.compile(r"`(?:lint|format|tool\.ruff)\.(?:[a-z0-9_-]+\.)*([a-z][a-z0-9_-]*)`")
SUPPRESSION_RE = re.compile(
    r"\b(noqa|fmt:\s*(?:off|on|skip)|ruff:\s*(?:noqa|disable|enable|ignore|file-ignore)|isort:\s*[a-z_-]+)",
    re.IGNORECASE,
)
ENV_VAR_RE = re.compile(r"\b(SEMGREP_[A-Z_]+)\b")


def _dedupe(items: List[str]) -> List[str]:
    seen = set()
    out = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def ruff_keys(text: str) -> List[str]:
    """Config keys (from TOML blocks and `lint.*` settings), flags, rule codes, suppressions."""
    keys: List[str] = []
    in_fence = False
    fence_is_toml = False
    for line in text.splitlines():
        if is_fence(line):
            if not in_fence:
                fence_is_toml = "toml" in line
            in_fence = not in_fence
            continue
        if in_fence and fence_is_toml:
            m = TOML_KEY_RE.match(line)
            if m:
                keys.append(m.group(1))
    keys += SETTING_RE.findall(text)
    keys += LONG_FLAG_RE.findall(text)
    keys += RULE_CODE_RE.findall(text)
    keys += [re.sub(r"\s+", " ", s.lower()).replace(":", ": ").replace(":  ", ": ")
             for s in SUPPRESSION_RE.findall(text)]
    return _dedupe([k.lower() for k in keys])


# ---------------------------------------------------------------------------
# New chunkers
# ---------------------------------------------------------------------------

class SlidingWindowChunker(ChunkingStrategy):
    """Structure-blind control: raw text packed into overlapping line windows."""

    def __init__(self, documents: Optional[List[Dict[str, Any]]] = None,
                 window_words: int = 300, overlap_words: int = 60):
        super().__init__(documents)
        self.window_words = window_words
        self.overlap_words = overlap_words

    def chunk(self, documents: Union[List[Dict[str, Any]], Dict[str, Any]]) -> List[Chunk]:
        chunks: List[Chunk] = []
        for doc in _doc_list(documents):
            tags = doc.get("tags", [])
            for idx, body in enumerate(pack_windows(doc["text"], self.window_words, self.overlap_words)):
                chunks.append(Chunk(chunk_id=f"{doc['doc_id']}_w{idx}", doc_id=doc["doc_id"],
                                    tags=tags, text=body, kind="window"))
        return chunks


class HeaderPathChunker(ChunkingStrategy):
    """Cleaned, fence-aware ##/### sections, each prefixed with its heading path.

    Sections longer than `max_words` become overlapping line windows that keep the prefix.
    """

    def __init__(self, documents: Optional[List[Dict[str, Any]]] = None,
                 max_words: int = 300, overlap_words: int = 50):
        super().__init__(documents)
        self.max_words = max_words
        self.overlap_words = overlap_words

    def section_chunks(self, doc_id: str, tags: List[str], path: List[str], body: str,
                       start_idx: int, with_keys: bool = False, kind: str = "section") -> List[Chunk]:
        chunks: List[Chunk] = []
        if not body.strip():
            return chunks
        pieces = [body] if word_count(body) <= self.max_words else pack_windows(
            body, self.max_words, self.overlap_words)
        for j, piece in enumerate(pieces):
            title, text = _with_prefix(path, piece)
            chunks.append(Chunk(
                chunk_id=f"{doc_id}_{start_idx + j}", doc_id=doc_id, tags=tags, text=text,
                title=title, kind=kind if len(pieces) == 1 else "window",
                keys=ruff_keys(piece) if with_keys else [],
            ))
        return chunks

    def _doc_chunks(self, doc: Dict[str, Any], with_keys: bool) -> List[Chunk]:
        tags = doc.get("tags", [])
        h1, sections = split_sections(clean_markdown(doc["text"]))
        root = _root_title(h1, tags)
        chunks: List[Chunk] = []
        for sec in sections:
            chunks += self.section_chunks(doc["doc_id"], tags, [root] + sec.path, sec.body,
                                          len(chunks), with_keys=with_keys)
        return chunks

    def chunk(self, documents: Union[List[Dict[str, Any]], Dict[str, Any]]) -> List[Chunk]:
        chunks: List[Chunk] = []
        for doc in _doc_list(documents):
            chunks += self._doc_chunks(doc, with_keys=False)
        return chunks


MAN_PAGE_RE = re.compile(r"^>\s*semgrep (scan|ci) --help\s*$")
MAN_SECTION_RE = re.compile(r"^> ([A-Z][A-Z ]+)$")
OPTION_LINE_RE = re.compile(r"^> {8}(-\S.*)$")


def _unquote(line: str) -> str:
    """Strip the blockquote marker from a man-page line."""
    return line[1:] if line.startswith(">") else line


def _paragraphs(lines: List[str]) -> str:
    """Join wrapped man-page lines into paragraphs."""
    paras: List[str] = []
    current: List[str] = []
    for line in lines:
        s = line.strip()
        if s:
            current.append(s)
        elif current:
            paras.append(" ".join(current))
            current = []
    if current:
        paras.append(" ".join(current))
    return "\n".join(paras)


class CliDocChunker(HeaderPathChunker):
    """Structure-aware chunker for CLI reference docs.

    - Semgrep man pages: one deduplicated *option card* per option (scan/ci), plus one chunk
      each for DESCRIPTION (with NAME/SYNOPSIS/ARGUMENTS), EXIT STATUS and ENVIRONMENT.
    - Semgrep `## Exit codes`: one `exit_codes` chunk.
    - Ruff docs: heading-path sections (<= max_words) with config keys, flags, rule codes and
      suppression comments in `keys`.
    """

    INFO_SECTIONS = {"NAME": "DESCRIPTION", "SYNOPSIS": "DESCRIPTION", "DESCRIPTION": "DESCRIPTION",
                     "ARGUMENTS": "DESCRIPTION", "EXIT STATUS": "EXIT STATUS",
                     "ENVIRONMENT": "ENVIRONMENT"}
    OPTION_SECTIONS = ("OPTIONS", "COMMON OPTIONS", "EXPERIMENTAL OPTIONS")

    def chunk(self, documents: Union[List[Dict[str, Any]], Dict[str, Any]]) -> List[Chunk]:
        chunks: List[Chunk] = []
        for doc in _doc_list(documents):
            tags = [t.lower() for t in doc.get("tags", [])]
            if "semgrep" in tags:
                chunks += self._semgrep_chunks(doc)
            else:
                chunks += self._doc_chunks(doc, with_keys=True)
        return chunks

    # -- Semgrep -------------------------------------------------------------

    def _parse_man_pages(self, body: str) -> Tuple[str, Dict[str, Dict[str, Any]]]:
        """Split a section body into (text outside man pages, parsed man pages)."""
        outside: List[str] = []
        pages: Dict[str, Dict[str, Any]] = {}
        page = None
        section = None
        in_fence = False
        current_opt: Optional[Dict[str, Any]] = None
        for line in body.splitlines():
            m = MAN_PAGE_RE.match(line)
            if m:
                page = m.group(1)
                pages[page] = {"info": {}, "options": [], "notes": {}}
                section = None
                in_fence = False
                continue
            if page is None:
                outside.append(line)
                continue
            if is_fence(line):
                if in_fence:  # closing fence ends the man page
                    page, section, current_opt = None, None, None
                in_fence = not in_fence
                continue
            m = MAN_SECTION_RE.match(line)
            if m:
                section = m.group(1).strip()
                current_opt = None
                continue
            if section is None:
                continue
            data = pages[page]
            if section in self.OPTION_SECTIONS:
                m = OPTION_LINE_RE.match(line)
                if m:
                    current_opt = {"section": section, "line": m.group(1).strip(), "desc": []}
                    data["options"].append(current_opt)
                elif current_opt is not None:
                    current_opt["desc"].append(_unquote(line))
                else:
                    data["notes"].setdefault(section, []).append(_unquote(line))
            elif section in self.INFO_SECTIONS:
                target = self.INFO_SECTIONS[section]
                data["info"].setdefault(target, [])
                if section != target:
                    data["info"][target].append(f"{section}:")
                data["info"][target].append(_unquote(line))
        return "\n".join(outside), pages

    def _semgrep_chunks(self, doc: Dict[str, Any]) -> List[Chunk]:
        doc_id = doc["doc_id"]
        tags = doc.get("tags", [])
        h1, sections = split_sections(clean_markdown(doc["text"]))
        root = _root_title(h1, tags)
        chunks: List[Chunk] = []

        def add(text: str, title: str, kind: str, keys: List[str]) -> None:
            chunks.append(Chunk(chunk_id=f"{doc_id}_{len(chunks)}", doc_id=doc_id, tags=tags,
                                text=text, title=title, kind=kind, keys=keys))

        for sec in sections:
            path = [root] + sec.path
            heading = sec.path[-1].lower() if sec.path else ""
            if heading == "exit codes":
                title, text = _with_prefix(path, sec.body)
                add(text, title, "exit_codes", [])
                continue
            if not any(MAN_PAGE_RE.match(line) for line in sec.body.splitlines()):
                chunks += self.section_chunks(doc_id, tags, path, sec.body, len(chunks))
                continue

            outside, pages = self._parse_man_pages(sec.body)
            chunks += self.section_chunks(doc_id, tags, path, outside, len(chunks))

            # Info sections (DESCRIPTION / EXIT STATUS / ENVIRONMENT), deduplicated.
            for target in ("DESCRIPTION", "EXIT STATUS", "ENVIRONMENT"):
                variants: List[Tuple[List[str], str]] = []  # (commands, text)
                for cmd in ("scan", "ci"):
                    lines = pages.get(cmd, {}).get("info", {}).get(target)
                    if not lines:
                        continue
                    text = _paragraphs(lines)
                    norm = re.sub(r"semgrep (scan|ci)", "semgrep CMD", text)
                    for v in variants:
                        if re.sub(r"semgrep (scan|ci)", "semgrep CMD", v[1]) == norm:
                            v[0].append(cmd)
                            break
                    else:
                        variants.append(([cmd], text))
                for cmds, text in variants:
                    label = f"semgrep {', '.join(cmds)} {target}"
                    kind = "exit_codes" if target == "EXIT STATUS" else "section"
                    keys = _dedupe([k.lower() for k in ENV_VAR_RE.findall(text)]) if target == "ENVIRONMENT" else []
                    add(f"{label}:\n{text}", label, kind, keys)

            # Section notes (e.g. the EXPERIMENTAL OPTIONS preamble), deduplicated.
            notes: Dict[Tuple[str, str], List[str]] = {}
            for cmd in ("scan", "ci"):
                for section, lines in pages.get(cmd, {}).get("notes", {}).items():
                    text = _paragraphs(lines)
                    if text:
                        notes.setdefault((section, text), []).append(cmd)
            for (section, text), cmds in notes.items():
                label = f"semgrep {', '.join(cmds)} {section}"
                add(f"{label}:\n{text}", label, "section", [])

            # Option cards, deduplicated across scan and ci.
            cards: Dict[Tuple[str, str, str], List[str]] = {}
            order: List[Tuple[str, str, str]] = []
            for cmd in ("scan", "ci"):
                for opt in pages.get(cmd, {}).get("options", []):
                    key = (opt["section"], opt["line"], _paragraphs(opt["desc"]))
                    if key not in cards:
                        cards[key] = []
                        order.append(key)
                    cards[key].append(cmd)
            for key in order:
                section, line, desc = key
                cmds = ", ".join(cards[key])
                text = f"semgrep {cmds} option ({section}): {line}\n{desc}".strip()
                flags = _dedupe([f.lower() for f in FLAG_RE.findall(line)])
                envs = _dedupe([e.lower() for e in ENV_VAR_RE.findall(line)])
                add(text, f"semgrep {cmds} option {line.split()[0].rstrip(',')}", "option", flags + envs)
        return chunks
