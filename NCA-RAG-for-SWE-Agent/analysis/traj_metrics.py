#!/usr/bin/env python3
"""Tool-use metrics for SWE-agent trajectories (stdlib only).

Usage: python3 analysis/traj_metrics.py <run_dir> [<run_dir> ...] [--json]

For every <run_dir>/<instance>/<instance>.traj it measures how the agent used rag_tool,
semgrep and ruff, and writes <run_dir>/traj_metrics.json. A markdown table goes to stdout.

A "call" is one agent step whose action runs the tool at least once (as a tool call such as
`ruff 'check a.py'`, or inside a bash command line such as `cd /testbed && ruff check a.py`).
"""

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

LINT_TOOLS = ("semgrep", "ruff")
TOOLS = ("rag_tool",) + LINT_TOOLS

# A rag_tool call failed when its own result header is missing, it found nothing, or the traceback
# is rag_tool's. (The docs themselves contain "Traceback" and "Error:" examples, so those words alone
# do not mean a failure.)
RAG_RESULT_RE = re.compile(r"^Returned: \d+ chunk", re.M)
# --list-tags and --help print no "Returned:" header.
RAG_INFO_FLAGS = {"--list-tags", "--help", "-h"}
RAG_OWN_ERROR_RE = re.compile(r'No chunks found|File "[^"]*rag_tool[^"]*", line \d+|rag_tool(?:\.py)?: error:')


def rag_failed(obs: str, n_calls: int) -> bool:
    if RAG_OWN_ERROR_RE.search(obs):
        return True
    return len(RAG_RESULT_RE.findall(obs)) < n_calls
USAGE_ERROR_RE = re.compile(
    r"unknown option|unexpected argument|unrecognized|invalid value|No such option|Usage:|Try .*--help",
    re.IGNORECASE,
)
TIMEOUT_RE = re.compile(r"took more than \d+ seconds|was cancelled because it took")
SEPARATORS = {"&&", "||", ";", "|", "&", "|&", ";;", "(", ")"}
WRAPPERS = {"timeout", "env", "time", "nice", "nohup", "command", "exec", "xargs"}


REDIRECT_RE = re.compile(r"(?<=\s)\d*(?:>&\d+|&>>?\s*[^\s;&|()]+|>>?\s*(?:&\d+|[^\s;&|()]+)|<\s*[^\s;&|()]+)")


def _split_commands(action: str) -> List[List[str]]:
    """Split an action into simple commands (token lists), dropping redirections."""
    commands: List[List[str]] = []
    for line in action.splitlines():
        line = REDIRECT_RE.sub(" ", line)
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()")
            lexer.whitespace_split = True
            lexer.commenters = ""
            tokens = list(lexer)
        except ValueError:
            tokens = line.split()
        current: List[str] = []
        for tok in tokens:
            if tok in SEPARATORS:
                if current:
                    commands.append(current)
                current = []
            else:
                current.append(tok)
        if current:
            commands.append(current)
    return commands


def _tool_of(cmd: List[str]) -> Optional[List[str]]:
    """If the command runs one of TOOLS, return [tool, args...] (args re-split if quoted)."""
    i = 0
    while i < len(cmd):
        tok = cmd[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
            i += 1
            continue
        name = tok.rsplit("/", 1)[-1]
        if name in WRAPPERS:
            i += 1
            # skip wrapper options/durations, e.g. `timeout 100`, `timeout -s KILL 60`
            while i < len(cmd) and (cmd[i].startswith("-") or re.match(r"^\d+[smhd]?$", cmd[i])):
                i += 1
            continue
        if name in TOOLS:
            args = cmd[i + 1:]
            # SWE-agent tool calls pass one quoted argument string: `ruff 'check a.py'`.
            if len(args) == 1 and " " in args[0]:
                try:
                    args = shlex.split(args[0])
                except ValueError:
                    args = args[0].split()
            return [name] + args
        return None
    return None


def tool_invocations(action: str) -> List[List[str]]:
    return [inv for cmd in _split_commands(action) if (inv := _tool_of(cmd))]


def changed_files(patch: str) -> List[str]:
    files = re.findall(r"^diff --git a/(\S+) b/(\S+)$", patch or "", flags=re.MULTILINE)
    return sorted({b for _, b in files})


def _flags(args: List[str]) -> List[str]:
    return [a.split("=", 1)[0] for a in args if a.startswith("--") and len(a) > 2]


def analyze_traj(path: Path) -> Dict[str, Any]:
    data = json.loads(path.read_text())
    steps = data.get("trajectory", [])
    info = data.get("info", {})
    submission = info.get("submission") or ""
    stats = info.get("model_stats") or {}
    patch_files = changed_files(submission)

    first: Dict[str, Optional[int]] = {t: None for t in TOOLS}
    counts = {t: 0 for t in TOOLS}
    rag_errors = 0
    rag_words: List[int] = []
    rag_queries: List[str] = []
    rag_obs_so_far = ""
    lint_calls: List[Dict[str, Any]] = []
    submit_idx: Optional[int] = None
    last_ruff_check_obs: Optional[str] = None
    flag_uses = 0
    flag_grounded = 0
    rag_first_semgrep_query: Optional[int] = None
    rag_first_ruff_query: Optional[int] = None

    for idx, step in enumerate(steps):
        action = step.get("action") or ""
        obs = step.get("observation") or ""
        if submit_idx is None and re.match(r"^\s*submit\b", action):
            submit_idx = idx
        invs = tool_invocations(action)
        tools_here = {inv[0] for inv in invs}
        for tool in tools_here:
            counts[tool] += 1
            if first[tool] is None:
                first[tool] = idx
        if "rag_tool" in tools_here:
            searches = [inv for inv in invs if inv[0] == "rag_tool"
                        and not RAG_INFO_FLAGS.intersection(" ".join(inv[1:]).split())]
            if rag_failed(obs, len(searches)):
                rag_errors += 1
            rag_words.append(len(obs.split()))
            for inv in invs:
                if inv[0] == "rag_tool":
                    q = " ".join(inv[1:])
                    rag_queries.append(q)
                    if rag_first_semgrep_query is None and "semgrep" in q.lower():
                        rag_first_semgrep_query = idx
                    if rag_first_ruff_query is None and "ruff" in q.lower():
                        rag_first_ruff_query = idx
        lint_invs = [inv for inv in invs if inv[0] in LINT_TOOLS]
        if lint_invs:
            if submit_idx is None and any(inv[0] == "ruff" and "check" in inv[1:2] for inv in lint_invs):
                last_ruff_check_obs = obs
            flags = [f for inv in lint_invs for f in _flags(inv[1:])]
            flag_uses += len(flags)
            flag_grounded += sum(1 for f in flags if f in rag_obs_so_far)
            args = [a for inv in lint_invs for a in inv[1:]]
            lint_calls.append({
                "step": idx,
                "cmd": " ; ".join(" ".join(inv) for inv in lint_invs),
                "usage_error": bool(USAGE_ERROR_RE.search(obs)),
                "timeout": bool(TIMEOUT_RE.search(obs)),
                "targets_patch": any(a.rstrip("/").endswith(f) or a == f for a in args for f in patch_files),
            })
        if "rag_tool" in tools_here:
            rag_obs_so_far += "\n" + obs

    # Streaks of "wrong" lint calls: usage error, or the same command as the previous call.
    wrong_loop_max = 0
    streak = 0
    repeats = 0
    prev_cmd = None
    for call in lint_calls:
        repeat = call["cmd"] == prev_cmd
        repeats += repeat
        streak = streak + 1 if (call["usage_error"] or repeat) else 0
        wrong_loop_max = max(wrong_loop_max, streak)
        prev_cmd = call["cmd"]

    usage_errors = sum(c["usage_error"] for c in lint_calls)
    rag_first = (
        first["rag_tool"] is not None
        and first["semgrep"] is not None
        and first["ruff"] is not None
        and first["rag_tool"] < first["semgrep"]
        and first["rag_tool"] < first["ruff"]
    )
    rag_first_strict = (
        rag_first
        and rag_first_semgrep_query is not None and rag_first_semgrep_query < first["semgrep"]
        and rag_first_ruff_query is not None and rag_first_ruff_query < first["ruff"]
    )
    starts = [first[t] for t in TOOLS if first[t] is not None]
    end = submit_idx if submit_idx is not None else len(steps)
    return {
        "instance": path.stem,
        "rag_calls": counts["rag_tool"],
        "semgrep_calls": counts["semgrep"],
        "ruff_calls": counts["ruff"],
        "rag_first": rag_first,
        "rag_first_strict": rag_first_strict,
        "rag_errors": rag_errors,
        "lint_calls": len(lint_calls),
        "lint_usage_errors": usage_errors,
        "lint_timeouts": sum(c["timeout"] for c in lint_calls),
        "lint_first_try_ok": round(1 - usage_errors / len(lint_calls), 3) if lint_calls else None,
        "wrong_loop_max": wrong_loop_max,
        "repeat_lint_cmds": repeats,
        "lint_targets_patch": sum(c["targets_patch"] for c in lint_calls),
        "final_ruff_clean": bool(last_ruff_check_obs and "All checks passed!" in last_ruff_check_obs),
        "lint_phase_steps": (end - min(starts)) if starts else None,
        "flag_grounding": round(flag_grounded / flag_uses, 3) if flag_uses else None,
        "rag_words": round(sum(rag_words) / len(rag_words), 1) if rag_words else None,
        "exit_status": info.get("exit_status"),
        "submitted": bool(submission.strip()),
        "cost": round(float(stats.get("instance_cost", 0.0)), 4),
        "tokens": int(stats.get("tokens_sent", 0)) + int(stats.get("tokens_received", 0)),
        "api_calls": int(stats.get("api_calls", 0)),
        "steps": len(steps),
        "rag_queries": rag_queries,
        "lint_commands": [c["cmd"] for c in lint_calls],
    }


def analyze_run(run_dir: Path) -> Dict[str, Any]:
    trajs = sorted(run_dir.glob("*/*.traj"))
    rows = [analyze_traj(t) for t in trajs]
    result = {"run": run_dir.name, "instances": rows}
    (run_dir / "traj_metrics.json").write_text(json.dumps(result, indent=2))
    return result


TABLE_COLS = ["instance", "exit_status", "rag_calls", "semgrep_calls", "ruff_calls", "rag_first",
              "rag_errors", "lint_usage_errors", "lint_timeouts", "wrong_loop_max",
              "repeat_lint_cmds", "final_ruff_clean", "flag_grounding", "rag_words", "cost",
              "api_calls"]


def main(argv: List[str]) -> int:
    runs = [Path(a) for a in argv if not a.startswith("--")]
    if not runs:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    results = [analyze_run(r) for r in runs]
    if "--json" in argv:
        print(json.dumps(results, indent=2))
        return 0
    for res in results:
        print(f"\n## {res['run']}\n")
        print("| " + " | ".join(TABLE_COLS) + " |")
        print("|" + "---|" * len(TABLE_COLS))
        for row in res["instances"]:
            print("| " + " | ".join(str(row.get(c)) for c in TABLE_COLS) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
