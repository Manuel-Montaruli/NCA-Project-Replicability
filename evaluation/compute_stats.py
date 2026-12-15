#!/usr/bin/env python3
"""Compute doc vs no_doc statistics from patch-quality JSON and trajectory exit states.

Inputs (per condition, in --data-dir):
    patch_quality_<cond>.json   output of Patch-Quality-Extraction-Script/score_patch_quality.py
    traj_state_<cond>.txt       lines like `instance:     "exit_status": "submitted",`
    results_<cond>.json         SWE-bench harness report (resolved/unresolved ids); optional

Trajectories whose exit status is in --exclude-exit-status (default: exit_error) are removed from
every input before any statistic is computed. The two conditions can therefore have a different
number of trajectories, so every count that depends on that number is also reported as a share
of the condition's own trajectories (or of its scored patches).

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
# exit_error trajectories were interrupted because the LLM credits ran out, not by the agent.
DEFAULT_EXCLUDED_EXIT_STATUSES = ("exit_error",)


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


def shares(counts: dict[str, int], total: int) -> dict[str, float | None]:
    """Each count as a fraction of total (the condition's own trajectories or scored patches)."""
    return {k: safe_div(v, total) for k, v in counts.items()}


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


# Per-instance outcome of the functional tests, most specific first.
TEST_STATUS_ORDER = ("resolved", "unresolved", "empty_patch", "error", "infra_failure", "ambiguous_failure")


def load_test_results(path: Path, exclude: set[str]) -> dict | None:
    """Read a SWE-bench harness report, dropping excluded instances.
    Returns counts (recomputed from the id lists), shares and an instance -> test_status map."""
    if not path.is_file():
        return None
    report = json.loads(path.read_text())
    ids = {k: [n for n in report.get(f"{k}_ids", []) if n not in exclude]
           for k in ("submitted", "completed", *TEST_STATUS_ORDER)}
    status: dict[str, str] = {}
    for key in reversed(TEST_STATUS_ORDER):  # reversed so the most specific status wins
        for name in ids[key]:
            status[name] = key
    submitted = ids["submitted"]
    for name in submitted:
        status.setdefault(name, "not_evaluated")
    counts = {k: len(v) for k, v in ids.items()}
    status_counts = dict(Counter(status[n] for n in submitted))
    return {
        "counts": counts,
        "status_counts": status_counts,
        "status_shares": shares(status_counts, len(submitted)),
        # Rates over the submitted instances (the run), and over those the harness completed.
        "resolved_rate": safe_div(counts["resolved"], counts["submitted"]),
        "resolved_rate_of_completed": safe_div(counts["resolved"], counts["completed"]),
        "benchmark_total_instances": report.get("total_instances"),
        "submitted_ids": submitted,
        "status_by_instance": status,
    }


def mcnemar_exact(b: int, c: int) -> float | None:
    """Two-sided exact McNemar p-value from the discordant pair counts b and c."""
    n = b + c
    if n == 0:
        return None
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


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


def summarise_condition(cond: str, data_dir: Path, excluded_statuses: tuple[str, ...]) -> dict:
    payload = json.loads((data_dir / f"patch_quality_{cond}.json").read_text())
    all_exits = load_exit_status(data_dir / f"traj_state_{cond}.txt")
    excluded = sorted(n for n, s in all_exits.items() if s in excluded_statuses)
    excluded_set = set(excluded)
    exits = {n: s for n, s in all_exits.items() if n not in excluded_set}
    tests = load_test_results(data_dir / f"results_{cond}.json", excluded_set)
    test_status = tests["status_by_instance"] if tests else {}

    instances = []
    intro_codes: Counter[str] = Counter()
    total_codes: Counter[str] = Counter()
    for row in payload["results"]:
        if row["instance"] in excluded_set:
            continue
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
            "test_status": test_status.get(row["instance"], "unknown" if tests else None),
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
                              "test_status": test_status.get(name, "unknown" if tests else None),
                              "changed_python_lines": None, "changed_line_finding_count": None,
                              "total_finding_count": None, "error": None})

    ok = [i for i in instances if i["status"] == "ok"]

    # Lint quality split by functional-test outcome (scored instances only).
    quality_by_test = {}
    for outcome in ("resolved", "unresolved"):
        rows = [i for i in ok if i["test_status"] == outcome]
        quality_by_test[outcome] = {**derived(rows), "share_of_scored": safe_div(len(rows), len(ok)),
                                    "mean_changed_python_lines":
                                    statistics.fmean(r["changed_python_lines"] for r in rows) if rows else None}
    n_trajectories = len(exits)
    patch_status_counts = dict(Counter(i["status"] for i in instances))
    exit_status_counts = dict(Counter(exits.values()))
    first_patch = next((r.get("patch") for r in payload["results"] if r.get("patch")), None)
    return {
        "label": cond,
        # e.g. ../SWE-agent/trajectories/<run_name>/<instance>/<instance>.patch
        "run_name": Path(first_patch).parts[-3] if first_patch and len(Path(first_patch).parts) >= 3 else None,
        "n_trajectories": n_trajectories,
        "excluded": {"exit_statuses": list(excluded_statuses), "instances": excluded},
        "patch_status_counts": patch_status_counts,
        "patch_status_shares": shares(patch_status_counts, n_trajectories),
        "scored_ok_rate": safe_div(len(ok), n_trajectories),
        "exit_status_counts": exit_status_counts,
        "exit_status_shares": shares(exit_status_counts, n_trajectories),
        "tests": {k: v for k, v in tests.items() if k != "status_by_instance"} if tests else None,
        "quality_by_test_status": quality_by_test if tests else None,
        "raw": {
            "total_finding_count": describe([i["total_finding_count"] for i in ok]),
            "changed_line_finding_count": describe([i["changed_line_finding_count"] for i in ok]),
            "changed_python_lines": describe([i["changed_python_lines"] for i in ok]),
        },
        "derived": derived(ok),
        "spearman_changed_lines_vs_introduced": spearman(
            [i["changed_python_lines"] for i in ok], [i["changed_line_finding_count"] for i in ok]),
        # [code, count, count per 100 scored patches]: the per-100 value is comparable across conditions.
        "top_introduced_codes": [[k, v, 100 * v / len(ok) if ok else None] for k, v in intro_codes.most_common(15)],
        # Every introduced rule with its count, so a rule missing from one top-15 list is a known 0, not a gap.
        "introduced_codes_all": dict(intro_codes.most_common()),
        "introduced_by_tool": dict(Counter(code.split(":", 1)[0] for code in intro_codes.elements())),
        "top_total_codes": total_codes.most_common(15),
        "instances": sorted(instances, key=lambda i: i["instance"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=HERE.parent / "data")
    parser.add_argument("--output", type=Path, default=HERE / "results.json")
    parser.add_argument("--exclude-exit-status", action="append", dest="excluded",
                        help="exit status whose trajectories are removed (repeatable; default: exit_error)")
    args = parser.parse_args()
    excluded_statuses = tuple(args.excluded or DEFAULT_EXCLUDED_EXIT_STATUSES)

    conditions = {c: summarise_condition(c, args.data_dir, excluded_statuses) for c in CONDITIONS}

    # Paired subset: instances scored ok in both conditions, for a like-for-like comparison.
    ok_by_cond = {c: {i["instance"]: i for i in d["instances"] if i["status"] == "ok"} for c, d in conditions.items()}
    common = sorted(set.intersection(*(set(v) for v in ok_by_cond.values())))
    paired = {c: derived([ok_by_cond[c][name] for name in common]) for c in CONDITIONS}
    for c in CONDITIONS:
        paired[c]["mean_changed_python_lines"] = (
            statistics.fmean(ok_by_cond[c][n]["changed_python_lines"] for n in common) if common else None)

    # Paired functional outcome over instances submitted in both runs (2x2 table + exact McNemar).
    paired_tests = None
    if all(conditions[c]["tests"] for c in CONDITIONS):
        a, b = CONDITIONS
        status = {c: {i["instance"]: i["test_status"] for i in conditions[c]["instances"]} for c in CONDITIONS}
        shared = sorted(set(conditions[a]["tests"]["submitted_ids"]) & set(conditions[b]["tests"]["submitted_ids"]))
        res = {c: {n for n in shared if status[c].get(n) == "resolved"} for c in CONDITIONS}
        only_a, only_b = sorted(res[a] - res[b]), sorted(res[b] - res[a])
        paired_tests = {
            "n": len(shared),
            "both_resolved": len(res[a] & res[b]),
            f"only_{a}": only_a,
            f"only_{b}": only_b,
            "neither_resolved": len(shared) - len(res[a] | res[b]),
            "mcnemar_exact_p": mcnemar_exact(len(only_a), len(only_b)),
        }

    all_exit = sorted({s for d in conditions.values() for s in d["exit_status_counts"]},
                      key=lambda s: (not s.startswith("submitted"), s != "submitted", s))
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {c: {"patch_quality": f"patch_quality_{c}.json", "traj_state": f"traj_state_{c}.txt",
                        "tests": f"results_{c}.json"} for c in CONDITIONS},
        "notes": {
            "introduced_findings": "changed_line_finding_count: findings whose reported line is an added/modified line of the patch",
            "raw_and_derived_scope": "Computed only over instances with status == ok (patch applied and linted)",
            "ratio_of_means": "mean(introduced) / mean(total) over ok instances (equals sum/sum)",
            "mean_of_ratios": "average of per-instance introduced/total, instances with total > 0 only",
            "paired": "Same metrics restricted to instances that are ok in both conditions",
            "spearman": "Spearman rho between changed_python_lines and changed_line_finding_count over ok instances; "
                        "two-sided p-value from the t-distribution (n-2 df), equivalent to scipy.stats.spearmanr",
            "resolved": "SWE-bench harness: the patch makes the FAIL_TO_PASS tests pass without breaking PASS_TO_PASS tests",
            "resolved_rate": "resolved / submitted instances of the run (empty patches count as not resolved)",
            "resolved_rate_of_completed": "resolved / instances the harness completed (non-empty patch evaluated)",
            "paired_tests": "Instances submitted in both runs: resolved by both, by only one, by neither; "
                            "two-sided exact McNemar test on the discordant pairs",
            "quality_by_test_status": "Lint metrics recomputed separately for resolved and unresolved patches (ok instances only)",
            "exclusions": f"Trajectories with exit status {', '.join(excluded_statuses)} are removed from every input "
                          "(they were interrupted because the LLM credits ran out)",
            "normalisation": "The conditions can have a different number of trajectories, so every count that depends on it "
                             "is compared as a share of the condition's own trajectories (exit status, scoring outcome, "
                             "harness outcome) or per 100 scored patches (introduced findings per rule)",
        },
        "conditions_order": list(CONDITIONS),
        "exit_status_order": all_exit,
        "conditions": conditions,
        "paired": {"n": len(common), "instances": common, "metrics": paired},
        "test_status_order": [s for s in (*TEST_STATUS_ORDER, "not_evaluated")
                              if any((conditions[c]["tests"] or {}).get("status_counts", {}).get(s) for c in CONDITIONS)],
        "paired_tests": paired_tests,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(out, indent=2) + "\n")

    for c in CONDITIONS:
        print(f"[{c}] trajectories={conditions[c]['n_trajectories']} excluded={len(conditions[c]['excluded']['instances'])} "
              f"scored ok={conditions[c]['scored_ok_rate']:.1%}")
    for c in CONDITIONS:
        d = conditions[c]["derived"]
        print(f"[{c}] ok={d['n']}  mean introduced={d['mean_introduced_findings']:.3f}  "
              f"ratio of means={d['ratio_of_means_introduced_over_total']:.4f}  "
              f"spearman rho={conditions[c]['spearman_changed_lines_vs_introduced']['rho']:.4f} "
              f"p={conditions[c]['spearman_changed_lines_vs_introduced']['p_value']:.3g}  "
              f"exit={conditions[c]['exit_status_counts']}")
    for c in CONDITIONS:
        t = conditions[c]["tests"]
        if t:
            print(f"[{c}] tests: resolved {t['counts']['resolved']}/{t['counts']['submitted']} "
                  f"({t['resolved_rate']:.1%}), of completed {t['resolved_rate_of_completed']:.1%}, status={t['status_counts']}")
    if paired_tests:
        print(f"paired tests: both={paired_tests['both_resolved']} only_doc={len(paired_tests['only_doc'])} "
              f"only_no_doc={len(paired_tests['only_no_doc'])} neither={paired_tests['neither_resolved']} "
              f"McNemar p={paired_tests['mcnemar_exact_p']:.3g}")
    print(f"paired instances: {len(common)}")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
