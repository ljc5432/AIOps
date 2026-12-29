"""Publish only aggregate, synthetic acceptance evidence (never raw logs/requests)."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def memory_bytes(value):
    match = re.fullmatch(r"([0-9.]+)([A-Za-z]+)", value.strip())
    if not match:
        raise ValueError("Unsupported Docker memory unit")
    units = {"B": 1, "kB": 1000, "MB": 1000**2, "GB": 1000**3,
             "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}
    return round(float(match[1]) * units[match[2]])


def summarize(path):
    document = json.loads(path.read_text(encoding="utf-8"))
    if "monitoring" not in document:
        raise ValueError("Acceptance did not complete; retain it as diagnostic evidence")
    if document.get("code_changed"):
        raise ValueError("Source changed during acceptance")
    peaks = {}
    for sample in document["monitoring"]["samples"]:
        for service, values in sample["resources"].items():
            peak = peaks.setdefault(service, {"cpu_percent_sampled_max": 0, "memory_bytes_sampled_max": 0})
            peak["cpu_percent_sampled_max"] = max(peak["cpu_percent_sampled_max"], float(values["cpu_percent"].rstrip("%")))
            peak["memory_bytes_sampled_max"] = max(peak["memory_bytes_sampled_max"], memory_bytes(values["memory"].split(" / ")[0]))
    loads = {}
    for name, value in document["results"].items():
        if "summary" not in value:
            continue
        raw = json.loads((path.parent / name / "result.json").read_text(encoding="utf-8"))
        if raw["code_changed_during_run"] or raw["code"]["application_sha256"] != document["code"]["application_sha256"]:
            raise ValueError("Workload code mismatch")
        loads[name] = {"passed": value["passed"], "summary": value["summary"],
                       "recorded_at_utc": raw["recorded_at_utc"],
                       "workload": raw["workload"], "workload_sha256": raw["workload_sha256"],
                       "data_files": raw["data_files"], "initial_state": raw["initial_state"],
                       "setup_excluded_from_workload": raw["setup_excluded_from_workload"],
                       "raw_result_sha256": hashlib.sha256((path.parent / name / "result.json").read_bytes()).hexdigest()}
        if "read_probe" in value:
            loads[name]["read_probe"] = value["read_probe"]
    return {
        "schema_version": 1, "synthetic_only": True, "passed": document["passed"],
        "contract": document["contract"], "code_changed": document["code_changed"],
        "source_hash_convention": "relative path + Python source bytes, CRLF normalized to LF",
        "code": document["code"], "runtime": document["runtime"],
        "containers": document["containers_before"], "containers_after": document["containers_after"],
        "worker_pools": document["worker_pools"], "database_settings": document["database_settings"],
        "database_before": document["database_before"], "database_after": document["database_after"],
        "monitoring": {"sample_count": len(document["monitoring"]["samples"]), "errors": document["monitoring"]["errors"],
                       "resource_peaks": peaks},
        "functional": document["results"].get("functional"), "loads": loads,
        "faults": document["results"].get("faults"), "final_task_metrics": document["final_task_metrics"],
        "acceptance_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acceptance", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = summarize(args.acceptance)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        output.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"passed": result["passed"], "workloads": len(result["loads"]),
                      "resource_sample_count": result["monitoring"]["sample_count"]}))


if __name__ == "__main__":
    main()
