"""Stage 6 Task 2：诊断报告导出端点 + Markdown 渲染（AC-6 / TR-2.1 / TR-2.2）。

离线：sqlite 内存库 + Celery eager；复用 test_stage4_diagnosis_api 的 seed/fixture
构造一条带 report 的真实 DiagnosisRun，验证导出内容与详情 report 逐字段一致。
"""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from aiops_platform.db.models_diagnosis import DiagnosisRun
from aiops_platform.db.session import get_session_factory
from aiops_platform.modules.diagnosis import render_report_markdown

# 复用 Stage 4 已验证的 seed + 内存 store/embedder/llm 注入夹具
from tests.test_stage4_diagnosis_api import _seed_correlation_run, diag_api  # noqa: F401


def _create_diagnosis_run_with_report(client: TestClient, crun_id: str) -> tuple[str, dict]:
    """通过真实诊断链路创建一条 DiagnosisRun，返回 (diagnosis_run_id, 详情 report)。"""
    r = client.post("/api/diagnosis/runs", json={"correlation_run_id": crun_id})
    assert r.status_code == 202, r.text
    task_id = r.json()["task_id"]

    db = get_session_factory()()
    try:
        dr = db.scalar(select(DiagnosisRun).where(DiagnosisRun.task_id == task_id))
    finally:
        db.close()
    assert dr is not None, "诊断成功后应落库 DiagnosisRun"
    diag_id = dr.diagnosis_run_id

    detail = client.get(f"/api/diagnosis/runs/{diag_id}")
    assert detail.status_code == 200, detail.text
    report = detail.json()["report"]
    assert report, "详情 report 应为非空"
    return diag_id, report


def _extract_last_json_block(text: str) -> dict:
    """从 Markdown 末尾提取最后一个 ```json ... ``` 代码块并解析。"""
    marker = "```json"
    start = text.rfind(marker)
    assert start != -1, "Markdown 末尾应含原始 JSON 数据块"
    body_start = text.index("\n", start) + 1
    end = text.index("```", body_start)
    return json.loads(text[body_start:end])


# ---------- 纯函数单元：覆盖字段 + 健壮性 ----------

def test_render_report_markdown_pure_function_coverage_and_robustness():
    sample = {
        "correlation_run_id": "crun_demo",
        "business_result_code": "INSUFFICIENT_EVIDENCE",
        "phenomena": [
            {"event_id": "evt_1", "entities": ["payment-db", "payment-service"], "severity": "HIGH", "window": "t0~t1"},
        ],
        "candidates": [
            {"rank": 1, "score": 0.92, "entity_id": "ent_x", "entity_name": "payment-db",
             "evidence_summary": "cpu 高", "uncertainty": "medium"},
        ],
        "evidence": [{"ref_type": "metric", "ref_id": "m1", "summary": "cpu 飙升", "available": True}],
        "reasoning": "推断文本",
        "uncertainty": "不确定性说明",
        "to_confirm": ["确认根因", "补数据"],
        "facts": [{"k": "v"}],
        "unavailable_sources": [{"tool": "logs", "reason": "无权限"}],
        "knowledge": [{"ref_id": "k1", "text": "runbook"}],
        "markers": ["INSUFFICIENT_EVIDENCE"],
    }
    md = render_report_markdown(sample)
    assert isinstance(md, str) and md
    # AC-7 六类字段标题均出现
    for label in ("异常现象", "候选根因", "支持证据", "推断过程", "不确定性说明", "待确认事项"):
        assert label in md, f"Markdown 缺字段区块: {label}"
    # 关键值均渲染进正文
    for val in ("crun_demo", "payment-db", "cpu 飙升", "推断文本", "确认根因", "runbook"):
        assert val in md, f"Markdown 缺值: {val}"
    # 末尾 JSON 块与原 report 逐字段一致
    assert _extract_last_json_block(md) == sample

    # 健壮性：None / 空 dict 不抛错
    assert isinstance(render_report_markdown(None), str)
    assert isinstance(render_report_markdown({}), str)


# ---------- TR-2.1：md / json 导出状态码、头、内容与详情 report 一致 ----------

def test_tr2_1_export_md_and_json_match_detail_report(diag_api):
    client, crun_id = diag_api
    diag_id, report = _create_diagnosis_run_with_report(client, crun_id)
    short = diag_id[-8:]

    # --- md（含默认无参时也是 md，见下条；这里显式传 md）---
    md = client.get(f"/api/diagnosis/runs/{diag_id}/export?format=md")
    assert md.status_code == 200, md.text
    assert md.headers["content-type"].startswith("text/markdown"), md.headers["content-type"]
    cd = md.headers["content-disposition"]
    assert "attachment" in cd
    assert short in cd and cd.endswith('.md"'), cd
    # 端点正文与纯函数输出完全一致（证明端点用的就是该纯函数）
    assert md.text == render_report_markdown(report)
    # 末尾 JSON 块与详情 report 逐字段一致
    assert _extract_last_json_block(md.text) == report

    # --- json ---
    js = client.get(f"/api/diagnosis/runs/{diag_id}/export?format=json")
    assert js.status_code == 200, js.text
    assert js.headers["content-type"].startswith("application/json"), js.headers["content-type"]
    cd_js = js.headers["content-disposition"]
    assert "attachment" in cd_js
    assert short in cd_js and cd_js.endswith('.json"'), cd_js
    # 内容与详情 report 完全一致（原 report JSON，不重算、不新增字段）
    assert js.json() == report


def test_tr2_1_default_format_is_markdown(diag_api):
    client, crun_id = diag_api
    diag_id, report = _create_diagnosis_run_with_report(client, crun_id)
    r = client.get(f"/api/diagnosis/runs/{diag_id}/export")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert r.text == render_report_markdown(report)


# ---------- TR-2.2：空 report → 409；run 不存在 → 404 ----------

def _insert_empty_report_run(correlation_run_id: str = "crun_dummy_for_export") -> str:
    db = get_session_factory()()
    try:
        dr = DiagnosisRun(
            correlation_run_id=correlation_run_id,
            status="SUCCEEDED",
            report=None,  # 模拟尚未生成报告
            tool_calls=[],
        )
        db.add(dr)
        db.commit()
        db.refresh(dr)
        return dr.diagnosis_run_id
    finally:
        db.close()


def test_tr2_2_empty_report_returns_409(diag_api):
    client, _ = diag_api
    diag_id = _insert_empty_report_run()

    for fmt in ("md", "json"):
        r = client.get(f"/api/diagnosis/runs/{diag_id}/export?format={fmt}")
        assert r.status_code == 409, (fmt, r.text)
        err = r.json()["error"]
        assert err["error_code"] == "DIAGNOSIS_REPORT_NOT_READY"
        assert err["error_category"] == "VALIDATION_ERROR"


def test_tr2_2_nonexistent_run_returns_404(diag_api):
    client, _ = diag_api
    for fmt in ("md", "json"):
        r = client.get(f"/api/diagnosis/runs/diag_does_not_exist/export?format={fmt}")
        assert r.status_code == 404, (fmt, r.text)
        assert r.json()["error"]["error_code"] == "DIAGNOSIS_RUN_NOT_FOUND"


def test_export_invalid_format_returns_400(diag_api):
    client, crun_id = diag_api
    diag_id, _ = _create_diagnosis_run_with_report(client, crun_id)
    r = client.get(f"/api/diagnosis/runs/{diag_id}/export?format=pdf")
    assert r.status_code == 400, r.text
    assert r.json()["error"]["error_code"] == "INVALID_EXPORT_FORMAT"
