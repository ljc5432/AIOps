"""批量跑 held-out case 的完整链路：导入 → 图构建 → 检测 → 关联。

通过 HTTP 调用真实 API（非直连数据库），保证验证的是线上同一条链路。
任务异步执行，脚本按 task/run 的终态轮询。

用法（容器内，backend 与 worker 已运行）：
    python scripts/run_holdout_eval.py \
        --cases re2ob_productcatalogservice_mem_1 re2ss_orders_delay_1 \
        --case-root /docs/aiops_test_assets_v1/datasets/rcaeval \
        --out /tmp/holdout_map.json
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

TIMEOUT_S = 600
POLL_S = 2
FINAL_STATES = {"SUCCEEDED", "FAILED", "CANCELLED"}


class Api:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.token = ""

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp) if resp.length != 0 else {}
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{method} {path} -> {exc.code}: {exc.read().decode()[:300]}") from exc

    def login(self, username: str, password: str) -> None:
        resp = self.call("POST", "/api/auth/login", {"username": username, "password": password})
        self.token = resp["access_token"]

    def wait_task(self, task_id: str) -> dict:
        deadline = time.time() + TIMEOUT_S
        while time.time() < deadline:
            task = self.call("GET", f"/api/tasks/{task_id}")
            if task["status"] in FINAL_STATES:
                if task["status"] != "SUCCEEDED":
                    raise RuntimeError(f"task {task_id} {task['status']}: {task.get('error_summary')}")
                return task
            time.sleep(POLL_S)
        raise TimeoutError(f"task {task_id} 超过 {TIMEOUT_S}s 未完成")


def _latest(api: Api, path: str, match: str, value: str, field: str) -> str:
    """检测/关联接口返回 TaskRunOut，run id 需从最新列表里按外键匹配取得。"""
    items = api.call("GET", f"{path}?limit=20").get("items", [])
    for item in items:
        if item.get(match) == value:
            return item[field]
    raise RuntimeError(f"{path} 中找不到 {match}={value} 的记录")


def run_case(api: Api, case: str, case_root: Path) -> dict:
    case_dir = case_root / case
    dataset_name = f"holdout_{case}"

    # 真值（root_cause_service / fault / inject_time）必须显式传给 API：
    # 导入任务只认 input_refs.case_meta，不会自行读取 case_dir/case_meta.json。
    case_meta = json.loads((case_dir / "case_meta.json").read_text(encoding="utf-8"))

    created = api.call(
        "POST",
        "/api/datasets",
        {
            "dataset_name": dataset_name,
            "version": "holdout",
            "preset_scenario": "rcaeval",
            "case_dir": str(case_dir),
            "case_meta": case_meta,
            "auto_ingest": True,
        },
    )
    dsv = created["dataset"]["dataset_version_id"]
    api.wait_task(created["task"]["task_id"])
    print(f"[{case}] 导入完成 dsv={dsv}")

    graph = api.call("POST", "/api/tasks", {"task_type": "GRAPH_BUILD", "input": {"dataset_version_id": dsv}})
    api.wait_task(graph["task_id"])
    print(f"[{case}] 图构建完成")

    det_task = api.call("POST", "/api/detection/runs", {"dataset_version_id": dsv})
    api.wait_task(det_task["task_id"])
    det_run_id = _latest(api, "/api/detection/runs", "dataset_version_id", dsv, "detection_run_id")
    print(f"[{case}] 检测完成 det={det_run_id}")

    corr_task = api.call("POST", "/api/correlation/runs", {"detection_run_id": det_run_id})
    api.wait_task(corr_task["task_id"])
    corr_run_id = _latest(
        api, "/api/correlation/runs", "detection_run_id", det_run_id, "correlation_run_id"
    )
    print(f"[{case}] 关联完成 corr={corr_run_id}")

    return {
        "case": case,
        "dataset_version_id": dsv,
        "detection_run_id": det_run_id,
        "correlation_run_id": corr_run_id,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="admin123")
    parser.add_argument("--case-root", required=True)
    parser.add_argument("--cases", nargs="+", required=True)
    parser.add_argument("--out", default="/tmp/holdout_map.json")
    args = parser.parse_args()

    api = Api(args.base_url)
    api.login(args.username, args.password)

    results = [run_case(api, case, Path(args.case_root)) for case in args.cases]
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"结果已写入 {args.out}（{len(results)} 个 case）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
