#!/usr/bin/env python3
"""How clean is each model patch? Lint/format deltas of the changed .py files.

Run on the server with the lint venv (pinned ruff + semgrep + datasets):
  ~/lint-venv/bin/python analysis/patch_quality.py <run_dir> [<run_dir> ...]
  ~/lint-venv/bin/python analysis/patch_quality.py --gold <run_dir> [...]   # gold reference rows

Work happens in ~/NCA/lint-work (override with --work). For each instance it clones the repo
once, checks out base_commit, and measures the changed .py files before and after
`git apply` of the patch:
  ruff_new         new violations under the repo's own Ruff config ((file, code) multiset delta)
  ruff_new_strict  same with --isolated --select E,W,F,I,B,UP,SIM,C4,RET,PIE
  format_lines     extra changed lines in `ruff format --diff` (after - before, floored at 0)
  semgrep_new      (path, check_id) delta of `semgrep scan -c p/python --json --metrics off`
  patch_added / patch_removed
Output: <run_dir>/quality/patch_quality.{json,md}; with --gold, <work>/gold/quality/.
"""

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

STRICT_SELECT = "E,W,F,I,B,UP,SIM,C4,RET,PIE"
DATASET = "princeton-nlp/SWE-bench_Verified"
BIN = Path(sys.executable).parent
RUFF = str(BIN / "ruff")
SEMGREP = str(BIN / "semgrep")


def sh(cmd: List[str], cwd: Optional[Path] = None, check: bool = False, timeout: int = 600) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed ({proc.returncode}): {proc.stderr[-2000:]}")
    return proc


def load_dataset_index(work: Path) -> Dict[str, Dict[str, str]]:
    cache = work / "swebench_verified.json"
    if cache.is_file():
        return json.loads(cache.read_text())
    from datasets import load_dataset

    ds = load_dataset(DATASET, split="test")
    index = {r["instance_id"]: {"repo": r["repo"], "base_commit": r["base_commit"], "patch": r["patch"]}
             for r in ds}
    cache.write_text(json.dumps(index))
    return index


def semgrep_rules(work: Path) -> str:
    """Download p/python once so every run is measured with the same rules."""
    path = work / "rules" / "p_python.yaml"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request("https://semgrep.dev/c/p/python", headers={"User-Agent": "semgrep"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            path.write_bytes(resp.read())
    return str(path)


def ensure_repo(work: Path, repo: str) -> Path:
    path = work / "repos" / repo.replace("/", "__")
    if not path.is_dir():
        path.parent.mkdir(parents=True, exist_ok=True)
        sh(["git", "clone", "--quiet", f"https://github.com/{repo}.git", str(path)], check=True, timeout=1800)
    return path


def reset_repo(repo_dir: Path, commit: str) -> None:
    sh(["git", "checkout", "-f", "."], cwd=repo_dir)
    sh(["git", "clean", "-fdq"], cwd=repo_dir)
    sh(["git", "checkout", "-f", "-q", commit], cwd=repo_dir, check=True)


def patch_files(patch: str) -> List[str]:
    files = []
    for old, new in re.findall(r"^--- (\S+).*\n\+\+\+ (\S+)", patch, flags=re.MULTILINE):
        if new != "/dev/null" and new.endswith(".py"):
            files.append(new[2:] if new.startswith("b/") else new)
    return sorted(set(files))


def patch_size(patch: str) -> Dict[str, int]:
    lines = patch.splitlines()
    return {
        "patch_added": sum(1 for l in lines if l.startswith("+") and not l.startswith("+++")),
        "patch_removed": sum(1 for l in lines if l.startswith("-") and not l.startswith("---")),
    }


def _ruff_counts(repo_dir: Path, files: List[str], strict: bool) -> Optional[Counter]:
    cmd = [RUFF, "check", "--output-format", "json", "--no-cache", "--exit-zero"]
    if strict:
        cmd += ["--isolated", "--select", STRICT_SELECT]
    proc = sh(cmd + files, cwd=repo_dir)
    if proc.returncode != 0:
        return None
    counts: Counter = Counter()
    for item in json.loads(proc.stdout or "[]"):
        rel = str(Path(item["filename"]).resolve().relative_to(repo_dir.resolve()))
        counts[(rel, item.get("code") or "syntax-error")] += 1
    return counts


def _format_lines(repo_dir: Path, files: List[str]) -> Optional[int]:
    proc = sh([RUFF, "format", "--diff", "--no-cache"] + files, cwd=repo_dir)
    if proc.returncode not in (0, 1):
        return None
    return sum(1 for l in proc.stdout.splitlines()
               if (l.startswith("+") and not l.startswith("+++")) or (l.startswith("-") and not l.startswith("---")))


def _semgrep_counts(repo_dir: Path, files: List[str], rules: str) -> Optional[Counter]:
    proc = sh([SEMGREP, "scan", "-c", rules, "--json", "--metrics", "off", "--disable-version-check",
               "--quiet"] + files, cwd=repo_dir, timeout=900)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    return Counter((r["path"], r["check_id"]) for r in data.get("results", []))


def measure(repo_dir: Path, files: List[str], rules: str) -> Dict[str, Any]:
    present = [f for f in files if (repo_dir / f).is_file()]
    if not present:
        return {"ruff": Counter(), "ruff_strict": Counter(), "format": 0, "semgrep": Counter()}
    return {
        "ruff": _ruff_counts(repo_dir, present, strict=False),
        "ruff_strict": _ruff_counts(repo_dir, present, strict=True),
        "format": _format_lines(repo_dir, present),
        "semgrep": _semgrep_counts(repo_dir, present, rules),
    }


def delta(before: Optional[Counter], after: Optional[Counter]) -> Optional[int]:
    if before is None or after is None:
        return None
    return sum(max(0, n - before.get(k, 0)) for k, n in after.items())


def evaluate(work: Path, meta: Dict[str, str], patch: str, rules: str) -> Dict[str, Any]:
    row: Dict[str, Any] = {"empty_patch": not patch.strip(), "apply_failed": False}
    row.update(patch_size(patch))
    if row["empty_patch"]:
        return row
    files = patch_files(patch)
    row["files"] = files
    repo_dir = ensure_repo(work, meta["repo"])
    reset_repo(repo_dir, meta["base_commit"])
    try:
        before = measure(repo_dir, files, rules)
        patch_path = work / "current.patch"
        patch_path.write_text(patch if patch.endswith("\n") else patch + "\n")
        applied = sh(["git", "apply", "--whitespace=nowarn", str(patch_path)], cwd=repo_dir)
        if applied.returncode != 0:
            row["apply_failed"] = True
            row["apply_error"] = applied.stderr.strip()[-500:]
            return row
        after = measure(repo_dir, files, rules)
    finally:
        sh(["git", "checkout", "-f", "."], cwd=repo_dir)
        sh(["git", "clean", "-fdq"], cwd=repo_dir)
    row["ruff_new"] = delta(before["ruff"], after["ruff"])
    row["ruff_new_strict"] = delta(before["ruff_strict"], after["ruff_strict"])
    row["format_lines"] = (max(0, after["format"] - before["format"])
                           if before["format"] is not None and after["format"] is not None else None)
    row["semgrep_new"] = delta(before["semgrep"], after["semgrep"])
    row["new_ruff_codes"] = sorted({code for (f, code), n in (after["ruff"] or {}).items()
                                    if n > (before["ruff"] or {}).get((f, code), 0)})
    return row


def run_patches(run_dir: Path) -> Dict[str, str]:
    preds = run_dir / "preds.json"
    patches: Dict[str, str] = {}
    if preds.is_file():
        for iid, p in json.loads(preds.read_text()).items():
            patches[iid] = p.get("model_patch") or ""
    for traj in run_dir.glob("*/*.traj"):
        iid = traj.stem
        if iid not in patches:
            patches[iid] = (json.loads(traj.read_text()).get("info", {}).get("submission") or "")
    return patches


def tool_versions() -> Dict[str, str]:
    return {
        "ruff": sh([RUFF, "--version"]).stdout.strip(),
        "semgrep": sh([SEMGREP, "--version"]).stdout.strip(),
    }


COLS = ["instance", "empty_patch", "apply_failed", "ruff_new", "ruff_new_strict", "format_lines",
        "semgrep_new", "patch_added", "patch_removed", "new_ruff_codes"]


def write_outputs(out_dir: Path, name: str, rows: List[Dict[str, Any]], versions: Dict[str, str], rules: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"run": name, "tool_versions": versions, "semgrep_rules": rules, "instances": rows}
    (out_dir / "patch_quality.json").write_text(json.dumps(payload, indent=2))
    md = [f"# Patch quality: {name}", "", f"Tools: {versions}", "",
          "| " + " | ".join(COLS) + " |", "|" + "---|" * len(COLS)]
    md += ["| " + " | ".join(str(r.get(c, "")) for c in COLS) + " |" for r in rows]
    (out_dir / "patch_quality.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--gold", action="store_true", help="Measure the dataset's gold patches instead.")
    ap.add_argument("--work", type=Path, default=Path.home() / "NCA" / "lint-work")
    args = ap.parse_args()

    work = args.work.expanduser()
    work.mkdir(parents=True, exist_ok=True)
    index = load_dataset_index(work)
    rules = semgrep_rules(work)
    versions = tool_versions()

    if args.gold:
        iids = sorted({iid for r in args.runs for iid in run_patches(r)})
        rows = [{"instance": iid, **evaluate(work, index[iid], index[iid]["patch"], rules)} for iid in iids]
        write_outputs(work / "gold" / "quality", "gold", rows, versions, rules)
        return 0

    for run in args.runs:
        rows = []
        for iid, patch in sorted(run_patches(run).items()):
            rows.append({"instance": iid, **evaluate(work, index[iid], patch, rules)})
        write_outputs(run / "quality", run.name, rows, versions, rules)
    return 0


if __name__ == "__main__":
    sys.exit(main())
