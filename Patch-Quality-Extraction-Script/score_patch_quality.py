#!/usr/bin/env python3
"""Apply SWE-agent patches and report lint finding counts."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


HUNK_RE = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def run(args: list[str], *, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=check)


def changed_lines(patch_text: str) -> dict[str, set[int]]:
    """Return added/replacement line numbers keyed by new-file path."""
    result: dict[str, set[int]] = {}
    path = None
    new_line = 0
    in_hunk = False
    for line in patch_text.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
            if path != "/dev/null":
                result.setdefault(path, set())
            in_hunk = False
        elif line.startswith("+++ "):
            path = None
        elif line.startswith("@@ "):
            match = HUNK_RE.match(line)
            if match:
                new_line = int(match.group(3))
                in_hunk = True
        elif in_hunk and line.startswith("+") and not line.startswith("+++"):
            if path:
                result[path].add(new_line)
            new_line += 1
        elif in_hunk and line.startswith("-") and not line.startswith("---"):
            continue
        elif in_hunk and line.startswith(" "):
            new_line += 1
        elif line.startswith("\\ No newline"):
            continue
        else:
            in_hunk = False
    return {path: lines for path, lines in result.items() if lines}


def get_findings(repo_dir: Path, changed: dict[str, set[int]]) -> list[dict]:
    py_files = sorted(path for path in changed if path.endswith(".py"))
    if not py_files:
        return []
    findings: list[dict] = []

    def relative_path(value: str) -> str:
        path = Path(value)
        if path.is_absolute():
            try:
                return path.resolve().relative_to(repo_dir.resolve()).as_posix()
            except ValueError:
                return path.as_posix()
        return path.as_posix()

    semgrep = shutil.which("semgrep")
    ruff = shutil.which("ruff")
    if semgrep:
        proc = run([semgrep, "scan", "--json", "--quiet", *py_files], cwd=repo_dir, check=False)
        try:
            payload = json.loads(proc.stdout or "{}")
            if proc.returncode not in (0, 1) or payload.get("errors"):
                raise RuntimeError(f"Semgrep failed (exit {proc.returncode}): {proc.stderr[-1000:] or payload.get('errors')}")
            for item in payload.get("results", []):
                path = relative_path(item.get("path", ""))
                start = item.get("start", {}).get("line", 0)
                findings.append({"tool": "semgrep", "path": path, "line": start,
                                 "on_changed_line": start in changed.get(path, set()),
                                 "code": item.get("check_id", ""),
                                 "message": item.get("extra", {}).get("message", "")})
        except json.JSONDecodeError:
            raise RuntimeError(f"Semgrep returned invalid JSON: {proc.stderr[-1000:]}")
    if ruff:
        proc = run([ruff, "check", "--output-format", "json", *py_files], cwd=repo_dir, check=False)
        try:
            if proc.returncode not in (0, 1):
                raise RuntimeError(f"Ruff failed (exit {proc.returncode}): {proc.stderr[-1000:]}")
            for item in json.loads(proc.stdout or "[]"):
                path = relative_path(item.get("filename", ""))
                start = item.get("location", {}).get("row", 0)
                findings.append({"tool": "ruff", "path": path, "line": start,
                                 "on_changed_line": start in changed.get(path, set()),
                                 "code": item.get("code", ""),
                                 "message": item.get("message", "")})
        except json.JSONDecodeError:
            raise RuntimeError(f"Ruff returned invalid JSON: {proc.stderr[-1000:]}")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trajectories", type=Path, default=Path("qwen-3-8-flash-openrouter-no-doc-test-100"))
    parser.add_argument("--repo-cache", type=Path, default=Path(".source-cache"))
    parser.add_argument("--output", type=Path, default=Path("patch_quality.json"))
    parser.add_argument("--limit", type=int, help="Process only the first N patch files")
    args = parser.parse_args()

    if not shutil.which("git"):
        parser.error("git is required")
    missing = [name for name in ("semgrep", "ruff") if not shutil.which(name)]
    if missing:
        parser.error("Install required command(s) and rerun: " + ", ".join(missing))
    args.repo_cache.mkdir(parents=True, exist_ok=True)
    instances = sorted(path for path in args.trajectories.iterdir() if path.is_dir())
    if args.limit:
        instances = instances[:args.limit]
    rows = []
    for instance_dir in instances:
        instance = instance_dir.name
        patch_path = instance_dir / f"{instance}.patch"
        config_path = patch_path.parent / f"{instance}.config.yaml"
        row = {"instance": instance, "patch": str(patch_path), "status": "error"}
        if not patch_path.is_file():
            row.update(status="missing_patch", error="No output patch file found for this trajectory.")
            rows.append(row)
            print(f"{instance}: missing_patch")
            continue
        try:
            config = yaml.safe_load(config_path.read_text())
            # SWE-agent's batch exporter wraps the JSON config in a quoted YAML scalar.
            if isinstance(config, str):
                config = json.loads(config)
            repo_name = config["env"]["repo"]["repo_name"]
            commit = config["env"]["repo"]["base_commit"]
            # The task folder names follow SWE-bench's owner__repository-id convention.
            owner, repo = instance.split("__", 1)
            clone = args.repo_cache / f"{owner}__{repo.split('-', 1)[0]}"
            git_url = f"https://github.com/{owner}/{repo.split('-', 1)[0]}.git"
            if not clone.exists():
                run(["git", "clone", "--quiet", "--filter=blob:none", git_url, str(clone)])
            run(["git", "fetch", "--quiet", "origin", commit], cwd=clone, check=False)
            archive = subprocess.run(["git", "archive", commit], cwd=clone,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if archive.returncode:
                raise RuntimeError(f"Could not export base commit {commit}: {archive.stderr.decode(errors='replace')[-500:]}")
            changed = changed_lines(patch_path.read_text())
            with tempfile.TemporaryDirectory(prefix="swe-quality-") as tmp:
                worktree = Path(tmp) / "repo"
                worktree.mkdir()
                # Extract git archive without shell interpolation.
                import io
                import tarfile
                with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as tar:
                    tar.extractall(worktree, filter="data")
                applied = run(["git", "apply", "--check", str(patch_path.resolve())], cwd=worktree, check=False)
                if applied.returncode:
                    raise RuntimeError(f"Patch does not apply: {applied.stderr[-500:]}")
                run(["git", "apply", str(patch_path.resolve())], cwd=worktree)
                findings = get_findings(worktree, changed)
            changed_count = sum(len(lines) for path, lines in changed.items() if path.endswith(".py"))
            changed_finding_count = sum(finding["on_changed_line"] for finding in findings)
            row.update(status="ok", repository=repo_name, base_commit=commit,
                       changed_python_lines=changed_count,
                       changed_line_finding_count=changed_finding_count,
                       total_finding_count=len(findings), findings=findings)
        except Exception as exc:  # Keep processing the remaining instances.
            row["error"] = str(exc)
        rows.append(row)
        print(f"{instance}: {row['status']}" +
              (f", changed-line findings={row['changed_line_finding_count']}, total findings={row['total_finding_count']}"
               if row["status"] == "ok" else f", {row.get('error')}"))

    summary = {
        "total_instances": len(rows),
        "successful": sum(row["status"] == "ok" for row in rows),
        "errors": sum(row["status"] == "error" for row in rows),
        "missing_patch": sum(row["status"] == "missing_patch" for row in rows),
    }
    args.output.write_text(json.dumps({"finding_scope": "All findings in changed Python files; on_changed_line marks findings whose reported line is changed",
                                       "tool_settings": "Semgrep scan and Ruff check defaults",
                                       "summary": summary, "results": rows}, indent=2) + "\n")
    print(f"Wrote {args.output} ({summary['successful']}/{summary['total_instances']} successful; "
          f"{summary['errors']} errors; {summary['missing_patch']} missing patches)")
    return 0 if all(r["status"] == "ok" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
