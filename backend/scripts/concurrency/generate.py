"""Generate deterministic, synthetic metrics accepted by /api/datasets/upload."""
import argparse
import csv
import hashlib
import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

SIZES = {"smoke": (3, 20), "small": (10, 120), "medium": (30, 600), "large": (100, 1200)}
METRICS = (("request_latency_p95_ms", "ms", 100, 4),
           ("cpu_usage_pct", "%", 35, 2), ("error_rate_pct", "%", 0.3, 0.05))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def generate(output: Path, sizes: list[str], seed: int = 20261227) -> dict:
    """Output is byte-for-byte stable; existing files are never overwritten."""
    if output.exists() and any(output.iterdir()):
        raise ValueError("output directory must be empty (use a new directory)")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {"schema_version": 1, "generator_version": 1, "seed": seed,
                "synthetic": True, "interval_seconds": 10, "datasets": {}}
    start = datetime(2026, 1, 15, 10, tzinfo=timezone.utc)
    for size in sizes:
        services, points = SIZES[size]
        rng = random.Random(f"{seed}:{size}")
        begin, end = int(points * 0.6), int(points * 0.75)
        path = output / f"metrics-{size}.csv"
        anomalous = 0
        with path.open("w", encoding="utf-8", newline="") as target:
            writer = csv.writer(target, lineterminator="\n")
            writer.writerow(["timestamp", "service_id", "metric_name", "metric_value", "unit"])
            for tick in range(points):
                ts = (start + timedelta(seconds=tick * 10)).isoformat().replace("+00:00", "Z")
                for service in range(services):
                    for index, (name, unit, base, noise) in enumerate(METRICS):
                        value = base + service * base * 0.003 + math.sin(tick / 12) * noise
                        value += rng.uniform(-noise, noise)
                        fault = (service == 0 and begin <= tick < end) or (
                            service == 1 and index == 0 and begin + 1 <= tick < end + 1)
                        if fault:
                            value += (800, 50, 8)[index]
                            anomalous += 1
                        writer.writerow([ts, f"bench-svc-{service:03d}", name, f"{value:.6f}", unit])
        truth = output / f"expected-{size}.json"
        truth.write_text(json.dumps({
            "synthetic": True, "root_service": "bench-svc-000",
            "root_fault_ticks": [begin, end], "propagated_latency_service": "bench-svc-001",
            "propagated_fault_ticks": [begin + 1, end + 1], "end_exclusive": True,
            "anomalous_rows": anomalous,
            "note": "Generation labels only; detector accuracy is not asserted by this benchmark.",
        }, indent=2) + "\n", encoding="utf-8")
        manifest["datasets"][size] = {
            "file": path.name, "sha256": sha256(path), "bytes": path.stat().st_size,
            "rows": services * points * len(METRICS), "services": services,
            "points_per_series": points, "metrics_per_service": len(METRICS),
            "truth_file": truth.name, "truth_sha256": sha256(truth),
        }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sizes", nargs="+", choices=list(SIZES), default=["smoke", "small", "medium"])
    parser.add_argument("--seed", type=int, default=20261227)
    args = parser.parse_args()
    print(json.dumps(generate(args.output, args.sizes, args.seed), indent=2))


if __name__ == "__main__":
    main()
