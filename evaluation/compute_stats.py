#!/usr/bin/env python3
"""Compute doc vs no_doc statistics from patch-quality JSON and trajectory exit states.

Inputs (per condition, in --data-dir):
    patch_quality_<cond>.json   output of Patch-Quality-Extraction-Script/score_patch_quality.py
    traj_state_<cond>.txt       lines like `instance:     "exit_status": "submitted",`

Output: a single JSON file (default evaluation/results.json) read by evaluation/index.html.
The per-finding details are dropped; only counts and rule-code tallies are kept so the
output stays small.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONDITIONS = ("doc", "no_doc")
EXIT_RE = re.compile(r'^\s*([^:\s]+):\s*"exit_status":\s*"([^"]*)"')


def load_exit_status(path: Path) -> dict[str, str]:
    statuses: dict[str, str] = {}
    for line_no, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        match = EXIT_RE.match(line)
        if not match:
            raise ValueError(f"{path}:{line_no}: unrecognised line: {line!r}")
        statuses[match.group(1)] = match.group(2)
    return statuses


def describe(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "sum": 0, "mean": None, "median": None, "std": None, "min": None, "max": None}
    return {
        "n": len(values),
        "sum": sum(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "std": statistics.stdev(values) if len(values) > 1 else 0.0,
        "min": min(values),
        "max": max(values),
    }


def safe_div(a: float, b: float) -> float | None:
    return a / b if b else None


def _rank(values: list[float]) -> list[float]:
    """Ranks starting at 1, ties get the average rank."""
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the regularized incomplete beta (Numerical Recipes)."""
    tiny, qab, qap, qam = 1e-300, a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        for aa in (m * (b - m) * x / ((qam + m2) * (a + m2)),
                   -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))):
            d = 1 + aa * d
            d = 1 / (d if abs(d) > tiny else tiny)
            c = 1 + aa / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1) < 3e-14:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1 - front * _betacf(b, a, 1 - x) / b


def spearman(xs: list[float], ys: list[float]) -> dict:
    """Spearman rank correlation with a two-sided p-value (t approximation, df = n - 2),
    the same method scipy.stats.spearmanr uses."""
    n = len(xs)
    result = {"n": n, "rho": None, "p_value": None, "method": "Spearman rank correlation, average ranks for ties, "
              "two-sided p-value via t-distribution with n-2 df"}
    if n < 3:
        return result
    rx, ry = _rank(xs), _rank(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if not sxx or not syy:
        return result
    rho = sxy / math.sqrt(sxx * syy)
    df = n - 2
    if abs(rho) >= 1:
        p = 0.0
    else:
        t2 = rho * rho * df / (1 - rho * rho)
        p = _betainc(df / 2, 0.5, df / (df + t2))
    result.update(rho=rho, p_value=p)
    return result


def derived(rows: list[dict]) -> dict:
    """Derived metrics over rows with status == ok."""
    introduced = [r["changed_line_finding_count"] for r in rows]
    total = [r["total_finding_count"] for r in rows]
    lines = [r["changed_python_lines"] for r in rows]
    per_instance_ratio = [i / t for i, t in zip(introduced, total) if t > 0]
    mean_intro = statistics.fmean(introduced) if rows else None
    mean_total = statistics.fmean(total) if rows else None
    return {
        "n": len(rows),
        "mean_introduced_findings": mean_intro,
        "mean_total_findings": mean_total,
        # mean(introduced) / mean(total) == sum(introduced) / sum(total)
        "ratio_of_means_introduced_over_total": safe_div(sum(introduced), sum(total)),
        # average of per-instance introduced/total, only where total > 0
        "mean_of_ratios_introduced_over_total": statistics.fmean(per_instance_ratio) if per_instance_ratio else None,
        "n_with_findings": len(per_instance_ratio),
        "introduced_per_100_changed_lines": (100 * sum(introduced) / sum(lines)) if sum(lines) else None,
        "share_instances_with_introduced_findings": safe_div(sum(1 for v in introduced if v > 0), len(rows)),
    }


def summarise_condition(cond: str, data_dir: Path) -> dict:
    payload = json.loads((data_dir / f"patch_quality_{cond}.json").read_text())
    exits = load_exit_status(data_dir / f"traj_state_{cond}.txt")

    instances = []
    intro_codes: Counter[str] = Counter()
    total_codes: Counter[str] = Counter()
    for row in payload["results"]:
        findings = row.get("findings", [])
        for f in findings:
            code = f"{f.get('tool', '?')}:{f.get('code', '') or '?'}"
            total_codes[code] += 1
            if f.get("on_changed_line"):
                intro_codes[code] += 1
        instances.append({
            "instance": row["instance"],
            "status": row["status"],
            "exit_status": exits.get(row["instance"], "unknown"),
            "changed_python_lines": row.get("changed_python_lines"),
            "changed_line_finding_count": row.get("changed_line_finding_count"),
            "total_finding_count": row.get("total_finding_count"),
            "error": (row.get("error") or "")[:300] or None,
        })

    # Instances present in the trajectory list but not in the patch-quality output.
    known = {i["instance"] for i in instances}
    for name, status in exits.items():
        if name not in known:
            instances.append({"instance": name, "status": "not_scored", "exit_status": status,
                              "changed_python_lines": None, "changed_line_finding_count": None,
                              "total_finding_count": None, "error": None})

    ok = [i for i in instances if i["status"] == "ok"]
    first_patch = next((r.get("patch") for r in payload["results"] if r.get("patch")), None)
    return {
        "label": cond,
        # e.g. ../SWE-agent/trajectories/<run_name>/<instance>/<instance>.patch
        "run_name": Path(first_patch).parts[-3] if first_patch and len(Path(first_patch).parts) >= 3 else None,
        "patch_summary": payload.get("summary", {}),
        "patch_status_counts": dict(Counter(i["status"] for i in instances)),
        "exit_status_counts": dict(Counter(exits.values())),
        "raw": {
            "total_finding_count": describe([i["total_finding_count"] for i in ok]),
            "changed_line_finding_count": describe([i["changed_line_finding_count"] for i in ok]),
            "changed_python_lines": describe([i["changed_python_lines"] for i in ok]),
        },
        "derived": derived(ok),
        "spearman_changed_lines_vs_introduced": spearman(
            [i["changed_python_lines"] for i in ok], [i["changed_line_finding_count"] for i in ok]),
        "top_introduced_codes": intro_codes.most_common(15),
        "top_total_codes": total_codes.most_common(15),
        "instances": sorted(instances, key=lambda i: i["instance"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=HERE.parent / "data")
    parser.add_argument("--output", type=Path, default=HERE / "results.json")
    args = parser.parse_args()

    conditions = {c: summarise_condition(c, args.data_dir) for c in CONDITIONS}

    # Paired subset: instances scored ok in both conditions, for a like-for-like comparison.
    ok_by_cond = {c: {i["instance"]: i for i in d["instances"] if i["status"] == "ok"} for c, d in conditions.items()}
    common = sorted(set.intersection(*(set(v) for v in ok_by_cond.values())))
    paired = {c: derived([ok_by_cond[c][name] for name in common]) for c in CONDITIONS}
    for c in CONDITIONS:
        paired[c]["mean_changed_python_lines"] = (
            statistics.fmean(ok_by_cond[c][n]["changed_python_lines"] for n in common) if common else None)

    all_exit = sorted({s for d in conditions.values() for s in d["exit_status_counts"]},
                      key=lambda s: (not s.startswith("submitted"), s != "submitted", s))
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {c: {"patch_quality": f"patch_quality_{c}.json", "traj_state": f"traj_state_{c}.txt"}
                    for c in CONDITIONS},
        "notes": {
            "introduced_findings": "changed_line_finding_count: findings whose reported line is an added/modified line of the patch",
            "raw_and_derived_scope": "Computed only over instances with status == ok (patch applied and linted)",
            "ratio_of_means": "mean(introduced) / mean(total) over ok instances (equals sum/sum)",
            "mean_of_ratios": "average of per-instance introduced/total, instances with total > 0 only",
            "paired": "Same metrics restricted to instances that are ok in both conditions",
            "spearman": "Spearman rho between changed_python_lines and changed_line_finding_count over ok instances; "
                        "two-sided p-value from the t-distribution (n-2 df), equivalent to scipy.stats.spearmanr",
        },
        "conditions_order": list(CONDITIONS),
        "exit_status_order": all_exit,
        "conditions": conditions,
        "paired": {"n": len(common), "instances": common, "metrics": paired},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(out, indent=2) + "\n")

    for c in CONDITIONS:
        d = conditions[c]["derived"]
        print(f"[{c}] ok={d['n']}  mean introduced={d['mean_introduced_findings']:.3f}  "
              f"ratio of means={d['ratio_of_means_introduced_over_total']:.4f}  "
              f"spearman rho={conditions[c]['spearman_changed_lines_vs_introduced']['rho']:.4f} "
              f"p={conditions[c]['spearman_changed_lines_vs_introduced']['p_value']:.3g}  "
              f"exit={conditions[c]['exit_status_counts']}")
    print(f"paired instances: {len(common)}")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
