"""Compare runs only when workload, synthetic data and declared runtime match."""
import argparse
import json
from pathlib import Path


def compare(before, after):
    mismatches = [key for key in ("workload_sha256", "data_files", "runtime", "client", "initial_state")
                  if before.get(key) != after.get(key)]
    if before["code"]["runner_sha256"] != after["code"]["runner_sha256"]:
        mismatches.append("runner_sha256")
    if before["runtime"]["mode"] != "mysql-redis-celery":
        mismatches.append("non-distributed-smoke")
    if before.get("code_changed_during_run") or after.get("code_changed_during_run"):
        mismatches.append("code_changed_during_run")
    lines = ["# AIOps before / after", "", "Comparability: " + (
        "metadata matches; confirm identical hardware, container limits and starting database size."
        if not mismatches else "NOT comparable: " + ", ".join(mismatches)), "",
        "| Measure | Before | After | Change |", "| --- | ---: | ---: | ---: |"]
    for key in ("accepted_responses_per_load_s", "succeeded_tasks_per_total_s", "outstanding_at_cutoff",
                "uncertain_submission_outcomes", "client_skipped"):
        a, b = before["summary"][key], after["summary"][key]
        delta = f"{(b / a - 1) * 100:+.1f}%" if not mismatches and a else "n/a"
        lines.append(f"| {key} | {a:.3f} | {b:.3f} | {delta} |")
    for key in ("queue_wait", "execution", "server_end_to_end"):
        a = before["summary"]["task_timings_ms"][key]["p95"]
        b = after["summary"]["task_timings_ms"][key]["p95"]
        delta = f"{(b / a - 1) * 100:+.1f}%" if not mismatches and a and b is not None else "n/a"
        lines.append(f"| {key} p95 ms | {a} | {b} | {delta} |")
    lines += ["", "Rates use their stated load/total observation windows. "
              "Check error counts and unfinished tasks before interpreting latency changes. "
              "Matching metadata does not prove equivalent hardware or a capacity improvement.", ""]
    return "\n".join(lines), not mismatches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report, comparable = compare(json.loads(args.before.read_text(encoding="utf-8")),
                                 json.loads(args.after.read_text(encoding="utf-8")))
    with args.output.open("x", encoding="utf-8") as target:
        target.write(report)
    raise SystemExit(0 if comparable else 2)


if __name__ == "__main__":
    main()
