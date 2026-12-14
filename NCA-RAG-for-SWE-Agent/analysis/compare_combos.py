#!/usr/bin/env python3
"""Merge tool-use metrics, patch quality, SWE-bench results and the offline eval; rank combos.

Usage (server):
  python3 analysis/compare_combos.py ~/NCA/SWE-agent/trajectories/qwen-3-8-flash-oneprovider-doc-test-3__* \
      [--gold ~/NCA/lint-work/gold/quality/patch_quality.json] \
      [--offline ~/NCA/lint-work/retrieval_eval.json] [--out <trajectories>/_comparison] [--suffix r2]

Writes combo_comparison.md and combo_comparison.csv.

Ranking (1 = best), over the 3 issues, among valid combo runs with the chosen --suffix (default:
none; a comma list such as r2,r3 takes, per combo, the run with the last listed suffix that exists).
The trial and the other runs are shown but not ranked. A run is invalid when more
than 30% of its model calls came back without a tool call (provider format errors).
  R_tools    rag_first count desc, lint_usage_errors asc, wrong_loop_max (summed) asc,
             lint_first_try_ok (pooled) desc
  R_beauty   ruff_new + semgrep_new + format_lines (summed) asc, ruff_new_strict asc,
             final_ruff_clean count desc; an empty or unappliable patch counts as worst
  R_resolved resolved desc, submitted desc
  Winner     lowest R_tools + R_beauty + R_resolved; tie-breaks: offline hit@3 (only combos with
             mean returned words <= 1500), higher flag_grounding, lower cost.
"""

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from traj_metrics import analyze_run  # noqa: E402

PREFIX = "qwen-3-8-flash-oneprovider-doc-test-3__"
BASELINE = "mdh23__bm25"
INF = math.inf


def read_meta(run: Path) -> Dict[str, str]:
    meta = {}
    path = run / "combo_meta.txt"
    if path.is_file():
        for line in path.read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                meta[k.strip()] = v.strip()
    return meta


def read_resolved(run: Path) -> Optional[set]:
    for report in sorted((run / "eval").glob("*.json")):
        try:
            data = json.loads(report.read_text())
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "resolved_ids" in data:
            return set(data["resolved_ids"])
    return None


def prewarm_failed(run: Path) -> bool:
    for log in [run / "console.log", *run.glob("*/*.debug.log"), *run.glob("*/*.info.log"),
                *run.glob("*/*.trace.log")]:
        if log.is_file() and "rag_tool prewarm FAILED" in log.read_text(errors="replace"):
            return True
    return False


def load_quality(path: Path) -> Dict[str, Dict[str, Any]]:
    if not path.is_file():
        return {}
    return {r["instance"]: r for r in json.loads(path.read_text())["instances"]}


def beauty_of(q: Optional[Dict[str, Any]]) -> float:
    if not q or q.get("empty_patch") or q.get("apply_failed"):
        return INF
    parts = [q.get("ruff_new"), q.get("semgrep_new"), q.get("format_lines")]
    return INF if any(p is None for p in parts) else float(sum(parts))


MAX_REQUERY_PCT = 30.0


def requery_count(run: Path) -> int:
    return sum(log.read_text(errors="replace").count("Requerying model") for log in run.glob("*/*.info.log"))


def summarize(run: Path, offline: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    name = run.name[len(PREFIX):] if run.name.startswith(PREFIX) else run.name
    meta = read_meta(run)
    combo = meta.get("combo", name)
    is_trial = name.startswith("trial")
    traj = analyze_run(run)["instances"]
    quality = load_quality(run / "quality" / "patch_quality.json")
    resolved = read_resolved(run)

    problems = []
    if not is_trial and meta.get("branch") != f"combo/{combo}":
        problems.append(f"combo_meta branch {meta.get('branch')!r} != combo/{combo}")
    if len(traj) != 3:
        problems.append(f"{len(traj)} .traj files (expected 3)")
    if sum(t["rag_errors"] for t in traj):
        problems.append(f"rag_errors={sum(t['rag_errors'] for t in traj)}")
    if prewarm_failed(run):
        problems.append("rag_tool prewarm FAILED in logs")
    api_calls = sum(t.get("api_calls", 0) for t in traj)
    requery_pct = round(100.0 * requery_count(run) / api_calls, 1) if api_calls else None
    if requery_pct is not None and requery_pct > MAX_REQUERY_PCT:
        problems.append(f"{requery_pct:g}% of model calls without a tool call (provider)")

    lint_calls = sum(t["lint_calls"] for t in traj)
    usage = sum(t["lint_usage_errors"] for t in traj)
    flags = [t["flag_grounding"] for t in traj if t["flag_grounding"] is not None]
    per_instance = {}
    beauty_total = 0.0
    strict_total = 0.0
    for t in traj:
        q = quality.get(t["instance"])
        b = beauty_of(q)
        beauty_total += b
        strict_total += (q or {}).get("ruff_new_strict") if (q or {}).get("ruff_new_strict") is not None else INF
        per_instance[t["instance"]] = {
            "resolved": (t["instance"] in resolved) if resolved is not None else None,
            "submitted": t["submitted"],
            "rag_first": t["rag_first"],
            "wrong_loop_max": t["wrong_loop_max"],
            "ruff_new": (q or {}).get("ruff_new"),
            "beauty": b,
        }
    off = offline.get(combo, {})
    return {
        "run": name, "combo": combo, "trial": is_trial, "suffix": meta.get("suffix", ""), "repeat": True,
        "commit": meta.get("commit", "")[:8], "valid": not problems, "problems": "; ".join(problems),
        "requery_pct": requery_pct,
        "rag_first": sum(t["rag_first"] for t in traj),
        "rag_first_strict": sum(t["rag_first_strict"] for t in traj),
        "rag_calls": sum(t["rag_calls"] for t in traj),
        "lint_calls": lint_calls,
        "lint_usage_errors": usage,
        "lint_timeouts": sum(t["lint_timeouts"] for t in traj),
        "wrong_loop_max": sum(t["wrong_loop_max"] for t in traj),
        "repeat_lint_cmds": sum(t["repeat_lint_cmds"] for t in traj),
        "lint_first_try_ok": round(1 - usage / lint_calls, 3) if lint_calls else 0.0,
        "final_ruff_clean": sum(t["final_ruff_clean"] for t in traj),
        "flag_grounding": round(sum(flags) / len(flags), 3) if flags else 0.0,
        "rag_words": round(sum(t["rag_words"] or 0 for t in traj) / max(1, sum(1 for t in traj if t["rag_words"])), 1),
        "beauty": beauty_total,
        "ruff_new": sum((quality.get(t["instance"]) or {}).get("ruff_new") or 0 for t in traj),
        "semgrep_new": sum((quality.get(t["instance"]) or {}).get("semgrep_new") or 0 for t in traj),
        "format_lines": sum((quality.get(t["instance"]) or {}).get("format_lines") or 0 for t in traj),
        "ruff_new_strict": strict_total,
        "resolved": len(resolved & {t["instance"] for t in traj}) if resolved is not None else None,
        "submitted": sum(t["submitted"] for t in traj),
        "cost": round(sum(t["cost"] for t in traj), 4),
        "api_calls": sum(t["api_calls"] for t in traj),
        "offline_hit3": off.get("hit@3"),
        "offline_mean_words": off.get("mean_words"),
        "per_instance": per_instance,
    }


def competition_rank(rows: List[Dict[str, Any]], key, field: str) -> None:
    ordered = sorted(rows, key=key)
    prev, rank = None, 0
    for pos, row in enumerate(ordered, start=1):
        k = key(row)
        if k != prev:
            rank, prev = pos, k
        row[field] = rank


def rank(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    ranked = [r for r in rows if r["valid"] and not r["trial"] and not r["repeat"]]
    if not ranked:
        return None
    competition_rank(ranked, lambda r: (-r["rag_first"], r["lint_usage_errors"], r["wrong_loop_max"],
                                        -r["lint_first_try_ok"]), "R_tools")
    competition_rank(ranked, lambda r: (r["beauty"], r["ruff_new_strict"], -r["final_ruff_clean"]), "R_beauty")
    competition_rank(ranked, lambda r: (-(r["resolved"] or 0), -r["submitted"]), "R_resolved")
    for r in ranked:
        r["R_total"] = r["R_tools"] + r["R_beauty"] + r["R_resolved"]

    def tiebreak(r):
        words_ok = r["offline_mean_words"] is not None and r["offline_mean_words"] <= 1500
        hit3 = r["offline_hit3"] if (words_ok and r["offline_hit3"] is not None) else -1
        return (r["R_total"], -hit3, -r["flag_grounding"], r["cost"])

    ranked.sort(key=tiebreak)
    return ranked[0]


def fmt(v: Any) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return "∞" if v == INF else (f"{v:g}")
    if isinstance(v, bool):
        return "yes" if v else "no"
    return str(v)


COLS = ["run", "valid", "R_total", "R_tools", "R_beauty", "R_resolved", "rag_first", "lint_usage_errors",
        "wrong_loop_max", "lint_first_try_ok", "beauty", "ruff_new", "semgrep_new", "format_lines",
        "ruff_new_strict", "final_ruff_clean", "resolved", "submitted", "flag_grounding", "rag_words",
        "rag_calls", "lint_timeouts", "requery_pct", "cost", "offline_hit3", "offline_mean_words", "commit", "problems"]
DELTA_COLS = ["rag_first", "lint_usage_errors", "wrong_loop_max", "beauty", "ruff_new", "resolved", "cost"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--gold", type=Path, default=Path.home() / "NCA/lint-work/gold/quality/patch_quality.json")
    ap.add_argument("--offline", type=Path, default=Path.home() / "NCA/lint-work/retrieval_eval.json")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--suffix", default="", help="rank runs with this combo_meta suffix; a comma list "
                    "(e.g. r2,r3) takes per combo the run with the last listed suffix")
    args = ap.parse_args()

    runs = [r for r in args.runs if r.is_dir() and list(r.glob("*/*.traj"))]
    offline = {}
    if args.offline.is_file():
        offline = {r["combo"]: r for r in json.loads(args.offline.read_text())["results"]}
    rows = [summarize(r, offline) for r in runs]
    order = args.suffix.split(",")
    best: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if r["trial"] or r["suffix"] not in order:
            continue
        cur = best.get(r["combo"])
        if cur is None or order.index(r["suffix"]) > order.index(cur["suffix"]):
            best[r["combo"]] = r
    for r in best.values():
        r["repeat"] = False
    winner = rank(rows)
    rows.sort(key=lambda r: (r["trial"], r.get("R_total", INF), r["run"]))

    gold = load_quality(args.gold)
    out = args.out or (runs[0].parent / "_comparison")
    out.mkdir(parents=True, exist_ok=True)

    with open(out / "combo_comparison.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for r in rows:
            w.writerow([fmt(r.get(c)) for c in COLS])
        for iid, q in sorted(gold.items()):
            w.writerow([f"gold:{iid}"] + [""] * 9 + [fmt(beauty_of(q)), q.get("ruff_new"), q.get("semgrep_new"),
                                               q.get("format_lines"), q.get("ruff_new_strict")])

    md = ["# Combo comparison (first 3 SWE-bench Verified issues)", ""]
    if winner:
        md += [f"**Winner: `{winner['combo']}`** (commit {winner['commit']}), R_total {winner['R_total']} "
               f"= tools {winner['R_tools']} + beauty {winner['R_beauty']} + resolved {winner['R_resolved']}.", ""]
        base = next((r for r in rows if r["combo"] == BASELINE and not r["repeat"] and not r["trial"]), None)
        if base and base.get("resolved") is not None and (winner.get("resolved") or 0) < base["resolved"]:
            md += [f"⚠ GUARD: the winner resolves fewer issues than {BASELINE}; ask before declaring it.", ""]
        second = [r for r in rows if "R_total" in r and r is not winner]
        if second and min(r["R_total"] for r in second) - winner["R_total"] <= 1:
            md += ["⚠ The top two are within 1 rank point: consider a repeat.", ""]
    md += ["## All runs", "", "| " + " | ".join(COLS) + " |", "|" + "---|" * len(COLS)]
    md += ["| " + " | ".join(fmt(r.get(c)) for c in COLS) + " |" for r in rows]
    if gold:
        md += ["", "## Gold patch reference", "", "| instance | ruff_new | semgrep_new | format_lines | ruff_new_strict |",
               "|---|---|---|---|---|"]
        md += [f"| {iid} | {fmt(q.get('ruff_new'))} | {fmt(q.get('semgrep_new'))} | {fmt(q.get('format_lines'))} | "
               f"{fmt(q.get('ruff_new_strict'))} |" for iid, q in sorted(gold.items())]

    for ref_name, pred in (("trial", lambda r: r["trial"]), (BASELINE, lambda r: r["combo"] == BASELINE and not r["trial"] and not r["repeat"])):
        ref = next((r for r in rows if pred(r)), None)
        if not ref:
            continue
        md += ["", f"## Deltas vs {ref_name} ({ref['run']})", "", "| run | " + " | ".join(DELTA_COLS) + " |",
               "|" + "---|" * (len(DELTA_COLS) + 1)]
        for r in rows:
            cells = []
            for c in DELTA_COLS:
                a, b = r.get(c), ref.get(c)
                cells.append("–" if a is None or b is None or INF in (a, b) else f"{a - b:+g}")
            md.append(f"| {r['run']} | " + " | ".join(cells) + " |")

    instances = sorted({i for r in rows for i in r["per_instance"]})
    for iid in instances:
        md += ["", f"## {iid}", "", "| run | resolved | submitted | rag_first | wrong_loop_max | ruff_new |",
               "|---|---|---|---|---|---|"]
        for r in rows:
            p = r["per_instance"].get(iid)
            if p:
                md.append(f"| {r['run']} | {fmt(p['resolved'])} | {fmt(p['submitted'])} | {fmt(p['rag_first'])} | "
                          f"{fmt(p['wrong_loop_max'])} | {fmt(p['ruff_new'])} |")

    (out / "combo_comparison.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
