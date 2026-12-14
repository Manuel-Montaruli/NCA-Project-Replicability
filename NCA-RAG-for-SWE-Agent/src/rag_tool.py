#!/usr/bin/env python3
"""Typer-based RAG documentation retrieval CLI optimized for LLM/SWE-agent usage."""

import json
import shlex
import sys
from collections import Counter
from pathlib import Path
from typing import List, Optional, Tuple

import typer

from chunking import Chunk
from registry import get_retriever, load_chunks
from retrieval import RetrieverStrategy

app = typer.Typer(
    name="rag_tool",
    help=(
        "Retrieve relevant sections from indexed CLI documentation "
        "(Semgrep CLI, Ruff linter, Ruff formatter) using a search index.\n\n"
        "Examples:\n"
        "  rag_tool --list-tags\n"
        '  rag_tool "sarif output format" --tags semgrep\n'
        '  rag_tool "select and ignore rules" --tags ruff,check --top-k 5\n'
        '  rag_tool "line length" -t ruff -t format'
    ),
    add_completion=False,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
)


VALUE_OPTIONS = {"--tags", "-t", "--top-k", "-k", "--query", "-q"}
FLAG_OPTIONS = {"--json", "--list-tags", "--help", "-h"}


def normalize_argv(args: List[str]) -> List[str]:
    """Make the CLI robust to how SWE-agent passes arguments.

    SWE-agent hands the whole argument string over as ONE quoted argument, e.g.
    `rag_tool '"sarif output" --tags semgrep'`. Without this, `--tags`/`--top-k` were
    silently ignored and ended up as query words. A single argument is shell-split; then
    all non-option words are joined into one query. Tokens that are not rag_tool options
    (e.g. a Semgrep flag like `--sarif` being looked up) stay part of the query.
    """
    if len(args) == 1:
        try:
            args = shlex.split(args[0])
        except ValueError:
            return args
    words: List[str] = []
    options: List[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        name = arg.split("=", 1)[0]
        if arg in VALUE_OPTIONS and i + 1 < len(args):
            options += [arg, args[i + 1]]
            i += 2
            continue
        if arg in FLAG_OPTIONS or (name in VALUE_OPTIONS and "=" in arg):
            options.append(arg)
        else:
            words.append(arg)
        i += 1
    # `--` ends option parsing, so a query that starts with a dash is still a query.
    return options + (["--", " ".join(words)] if words else [])


def _load_chunks() -> List[Chunk]:
    """Load the active chunker's persisted chunks, building them on-the-fly if missing."""
    return load_chunks()


def _parse_tags(raw_tags: Optional[List[str]]) -> List[str]:
    """Normalize comma-separated or repeated tag arguments into unique lowercase tags."""
    if not raw_tags:
        return []

    parsed: List[str] = []
    seen = set()
    for item in raw_tags:
        for part in item.split(","):
            normalized = part.strip().lower()
            if normalized and normalized not in seen:
                seen.add(normalized)
                parsed.append(normalized)
    return parsed


def _summarize_tags(chunks: List[Chunk]) -> Tuple[List[str], Counter]:
    """Return sorted individual tags and a Counter of tag groups across chunks."""
    individual_tags = sorted({tag.lower() for chunk in chunks for tag in chunk.tags})
    group_counts = Counter(tuple(tag.lower() for tag in chunk.tags) for chunk in chunks)
    return individual_tags, group_counts


def _format_text_results(query: str, tags: List[str], results: List[Chunk]) -> str:
    """Format retrieved chunks as clearly delimited plain text for LLM consumption."""
    tags_label = ", ".join(tags) if tags else "all"
    total = len(results)
    lines = [
        f'Query: "{query}"',
        f"Tags: {tags_label}",
        f"Returned: {total} chunk(s)",
    ]

    for idx, chunk in enumerate(results, start=1):
        chunk_tags = ", ".join(chunk.tags)
        lines.append("")
        lines.append(
            f"=== [{idx}/{total}] chunk_id={chunk.chunk_id} | doc_id={chunk.doc_id} | tags={chunk_tags} ==="
        )
        lines.append(chunk.text)

    return "\n".join(lines)


def _format_json_results(
    query: str, tags: List[str], top_k: int, results: List[Chunk]
) -> str:
    """Serialize retrieved chunks and query metadata as formatted JSON."""
    payload = {
        "query": query,
        "tags": tags,
        "top_k": top_k,
        "count": len(results),
        "results": [
            {
                "rank": idx,
                "chunk_id": chunk.chunk_id,
                "doc_id": chunk.doc_id,
                "tags": chunk.tags,
                "text": chunk.text,
            }
            for idx, chunk in enumerate(results, start=1)
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


@app.command()
def main(
    query: Optional[str] = typer.Argument(
        None,
        help="Search query for documentation retrieval.",
    ),
    query_opt: Optional[str] = typer.Option(
        None,
        "--query",
        "-q",
        help="Optional named flag alternative for passing the search query.",
    ),
    tags: Optional[List[str]] = typer.Option(
        None,
        "--tags",
        "-t",
        help=(
            "Filter chunks by tags (all given tags must match). "
            "Supports comma-separated values (--tags ruff,check) or repeated flags (-t ruff -t check). "
            "Omit to search all indexed documentation."
        ),
    ),
    top_k: int = typer.Option(
        3,
        "--top-k",
        "-k",
        min=1,
        max=20,
        help="Number of top matching chunks to return.",
    ),
    list_tags: bool = typer.Option(
        False,
        "--list-tags",
        help="List all available tags and tag groups in the index, then exit.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Output results in JSON format.",
    ),
) -> None:
    """Search indexed Semgrep and Ruff documentation chunks using a search index."""
    all_chunks = _load_chunks()

    if list_tags:
        individual_tags, group_counts = _summarize_tags(all_chunks)
        if json_output:
            typer.echo(
                json.dumps(
                    {
                        "available_tags": individual_tags,
                        "tag_groups": [
                            {"tags": list(group), "chunks": count}
                            for group, count in sorted(group_counts.items())
                        ],
                    },
                    indent=2,
                )
            )
        else:
            typer.echo(f"Available tags: {', '.join(individual_tags)}")
            typer.echo("Available tag groups:")
            for group, count in sorted(group_counts.items()):
                typer.echo(f"  - {', '.join(group)} ({count} chunks)")
        raise typer.Exit(code=0)

    if query is not None and query_opt is not None:
        typer.echo(
            "Error: Pass the search query either positionally or with --query/-q, not both.",
            err=True,
        )
        raise typer.Exit(code=2)

    effective_query = (query if query is not None else query_opt or "").strip()
    if not effective_query:
        typer.echo(
            "Error: A non-empty search query is required (unless --list-tags is used). "
            "Run `rag_tool --help` for usage.",
            err=True,
        )
        raise typer.Exit(code=2)

    parsed_tags = _parse_tags(tags)

    if parsed_tags:
        filtered_chunks = [
            chunk
            for chunk in all_chunks
            if all(tag in {t.lower() for t in chunk.tags} for tag in parsed_tags)
        ]
    else:
        filtered_chunks = all_chunks

    if not filtered_chunks:
        individual_tags, group_counts = _summarize_tags(all_chunks)
        groups_str = "; ".join(", ".join(group) for group in sorted(group_counts))
        typer.echo(
            f"No chunks found matching all tags: {', '.join(parsed_tags)}.\n"
            f"Available tags: {', '.join(individual_tags)}\n"
            f"Valid tag groups: {groups_str}",
            err=True,
        )
        raise typer.Exit(code=1)

    retriever: RetrieverStrategy = get_retriever(filtered_chunks)
    relevant_chunks: List[Chunk] = retriever.retrieve(
        effective_query, top_k=min(top_k, len(filtered_chunks))
    )

    if json_output:
        typer.echo(
            _format_json_results(effective_query, parsed_tags, top_k, relevant_chunks)
        )
    else:
        typer.echo(_format_text_results(effective_query, parsed_tags, relevant_chunks))


if __name__ == "__main__":
    sys.argv = sys.argv[:1] + normalize_argv(sys.argv[1:])
    app()
