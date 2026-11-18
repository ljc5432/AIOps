"""M6 报告生成：确定性组装事实/证据（保证来源可追溯、无伪造），LLM 仅生成推断叙述。

关键约束（AC-7 / AC-8 / AC-9 / AC-10）：
- phenomena / candidates / evidence / facts 完全由工具返回确定性生成 → 报告事实 ⊆ 工具返回集；
- evidence 仅收录 available 且带 ref_id 的条目 → 无悬空引用；
- unavailable 数据源单独列出，不进入 evidence，不伪造内容；
- LLM 仅生成 reasoning 文本，prompt 明确禁止补充证据外的实体/数值。
"""
from __future__ import annotations

import json

from .llm import LLMClient

AC7_FIELDS = ["phenomena", "candidates", "evidence", "reasoning", "uncertainty", "to_confirm"]


def _evidence_summary(evidence) -> str:
    """把候选 evidence 列表压成摘要文本；兼容 dict（取 summary）与历史字符串条目，
    避免真实 ranker 产出的 dict evidence 导致 join 崩溃。"""
    parts = []
    for e in (evidence or []):
        if isinstance(e, dict):
            parts.append(str(e.get("summary") or ""))
        else:
            parts.append(str(e))
    return "; ".join(parts)[:200]


def compose_report(
    correlation_run_id: str,
    context: dict,
    knowledge_items: list[dict],
    evidence: list[dict],
    unavailable_sources: list[dict],
    facts: list[dict],
    markers: list[str],
    llm: LLMClient,
) -> dict:
    """组装结构化诊断报告（AC-7 六类字段齐全）。"""
    events = context.get("events", [])
    cands = context.get("candidates", [])

    phenomena = [
        {
            "event_id": e["anomaly_event_id"],
            "entities": e.get("participant_names") or e.get("participant_entities") or [],
            "severity": e.get("severity"),
            "window": f"{e.get('event_start')} ~ {e.get('event_end')}",
        }
        for e in events
    ]
    candidates = [
        {
            "rank": c["rank"],
            "score": c["score"],
            "entity_id": c["entity_id"],
            "entity_name": c.get("entity_name"),
            "evidence_summary": _evidence_summary(c.get("evidence")),
            "uncertainty": c.get("uncertainty"),
        }
        for c in cands
    ]

    # 证据：仅含 available 且带可解析 ref 的条目（无悬空引用，AC-8 / TR-5.2）
    evidence_out = [
        {
            "ref_type": ev["ref_type"],
            "ref_id": ev["ref_id"],
            "summary": ev.get("summary", ""),
            "available": True,
        }
        for ev in evidence
        if ev.get("available") and ev.get("ref_id")
    ]

    prompt = _build_prompt(candidates, evidence_out, unavailable_sources, knowledge_items)
    reasoning = llm.complete(prompt)

    uncertainty = "本报告为基于现有证据的候选根因推断，非已确认真实根因。"
    if unavailable_sources:
        names = ", ".join(u.get("tool", "") for u in unavailable_sources)
        uncertainty += f" 缺失数据源：{names}，证据完整性受限。"

    to_confirm: list[str] = []
    if candidates:
        top = candidates[0]
        to_confirm.append(f"确认 {top.get('entity_name') or top.get('entity_id')} 是否为真实根因")
    for u in unavailable_sources:
        to_confirm.append(f"获取并分析{u.get('tool')}数据以进一步验证")
    if not knowledge_items:
        to_confirm.append("补充相关故障知识库文档以提升诊断准确性")

    business_result_code = None
    if "NO_RELEVANT_KNOWLEDGE" in markers:
        business_result_code = "NO_RELEVANT_KNOWLEDGE"
    elif "INSUFFICIENT_EVIDENCE" in markers:
        business_result_code = "INSUFFICIENT_EVIDENCE"

    return {
        "correlation_run_id": correlation_run_id,
        "phenomena": phenomena,           # ① 异常现象
        "candidates": candidates,         # ② 候选根因（排名/分数）
        "evidence": evidence_out,         # ③ 支持证据（每条 ref_type+ref_id）
        "reasoning": reasoning,           # ④ 推断过程
        "uncertainty": uncertainty,       # ⑤ 不确定性说明
        "to_confirm": to_confirm,         # ⑥ 待确认事项
        "facts": facts,
        "unavailable_sources": unavailable_sources,
        "knowledge": knowledge_items,
        "markers": markers,
        "business_result_code": business_result_code,
    }


def _build_prompt(candidates: list[dict], evidence: list[dict], unavailable: list[dict], knowledge: list[dict]) -> str:
    lines = ["请基于以下证据生成一段不超过 200 字的根因推断，仅使用证据中出现的实体与数值："]
    if candidates:
        top = candidates[0]
        lines.append(f"- 候选根因(排名1): {top.get('entity_name') or top.get('entity_id')}, score={top.get('score')}")
    for ev in evidence[:8]:
        lines.append(f"- 证据[{ev['ref_type']}/{ev['ref_id']}]: {ev.get('summary', '')}")
    for u in unavailable:
        lines.append(f"- 缺失数据源: {u.get('tool')}（{u.get('reason')}）")
    for k in knowledge[:3]:
        lines.append(f"- 知识片段[{k.get('ref_id')}]: {(k.get('text') or '')[:60]}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 报告导出渲染（Stage 6 Task 2 / AC-6 / NFR-4）
# ---------------------------------------------------------------------------
# 纯函数：输入为已持久化的 DiagnosisRun.report（dict），输出结构化 Markdown。
# 约束：不调用 LLM、不重算、不新增/篡改字段；为保证与原 report 逐字段一致，
# 末尾附原始 JSON 数据块（sort_keys=True，可被测试解析比对）。


def _md_cell(value: object) -> str:
    """把任意值转成可安全放入 Markdown 表格单元格的字符串。"""
    if value is None:
        return ""
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _md_list(value: object) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return _md_cell(value)


def render_report_markdown(report: dict | None) -> str:
    """把已存储的诊断报告渲染为结构化 Markdown（纯函数）。

    渲染覆盖 AC-7 六类字段（phenomena/candidates/evidence/reasoning/
    uncertainty/to_confirm）及 facts/unavailable_sources/knowledge/markers/
    business_result_code/correlation_run_id 等辅助字段；末尾附原始 JSON
    以保证内容与服务端 report 逐字段一致（NFR-4）。
    """
    report = report or {}
    lines: list[str] = []

    lines.append("# 智能诊断报告")
    lines.append("")
    lines.append(f"- **关联运行 (correlation_run_id)**: {_md_cell(report.get('correlation_run_id'))}")
    if report.get("business_result_code"):
        lines.append(f"- **业务结果码**: {_md_cell(report.get('business_result_code'))}")
    markers = report.get("markers") or []
    if markers:
        lines.append(f"- **标记 (markers)**: {_md_list(markers)}")
    lines.append("")

    # ① 异常现象
    lines.append("## ① 异常现象 (phenomena)")
    phenomena = report.get("phenomena") or []
    if phenomena:
        lines.append("| 事件 ID | 实体 | 严重度 | 时间窗 |")
        lines.append("|---|---|---|---|")
        for p in phenomena:
            if isinstance(p, dict):
                lines.append(
                    "| {eid} | {ent} | {sev} | {win} |".format(
                        eid=_md_cell(p.get("event_id")),
                        ent=_md_list(p.get("entities")),
                        sev=_md_cell(p.get("severity")),
                        win=_md_cell(p.get("window")),
                    )
                )
            else:
                lines.append(f"- {_md_cell(p)}")
    else:
        lines.append("_无_")
    lines.append("")

    # ② 候选根因
    lines.append("## ② 候选根因 (candidates)")
    cands = report.get("candidates") or []
    if cands:
        lines.append("| 排名 | 实体 | 分数 | 不确定性 | 证据摘要 |")
        lines.append("|---|---|---|---|---|")
        for c in cands:
            if isinstance(c, dict):
                lines.append(
                    "| {rank} | {name} | {score} | {unc} | {ev} |".format(
                        rank=_md_cell(c.get("rank")),
                        name=_md_cell(c.get("entity_name") or c.get("entity_id")),
                        score=_md_cell(c.get("score")),
                        unc=_md_cell(c.get("uncertainty")),
                        ev=_md_cell(c.get("evidence_summary")),
                    )
                )
            else:
                lines.append(f"- {_md_cell(c)}")
    else:
        lines.append("_无_")
    lines.append("")

    # ③ 支持证据
    lines.append("## ③ 支持证据 (evidence)")
    evs = report.get("evidence") or []
    if evs:
        for ev in evs:
            if isinstance(ev, dict):
                lines.append(
                    f"- [{_md_cell(ev.get('ref_type'))}/{_md_cell(ev.get('ref_id'))}] "
                    f"{_md_cell(ev.get('summary'))}"
                )
            else:
                lines.append(f"- {_md_cell(ev)}")
    else:
        lines.append("_无_")
    lines.append("")

    # ④ 推断过程
    lines.append("## ④ 推断过程 (reasoning)")
    lines.append(report.get("reasoning") or "_无_")
    lines.append("")

    # ⑤ 不确定性
    lines.append("## ⑤ 不确定性说明 (uncertainty)")
    lines.append(report.get("uncertainty") or "_无_")
    lines.append("")

    # ⑥ 待确认事项
    lines.append("## ⑥ 待确认事项 (to_confirm)")
    to_confirm = report.get("to_confirm") or []
    if to_confirm:
        for t in to_confirm:
            lines.append(f"- {_md_cell(t)}")
    else:
        lines.append("_无_")
    lines.append("")

    # 事实记录
    lines.append("## 事实记录 (facts)")
    facts = report.get("facts") or []
    if facts:
        lines.append("```json")
        lines.append(json.dumps(facts, ensure_ascii=False, indent=2))
        lines.append("```")
    else:
        lines.append("_无_")
    lines.append("")

    # 不可用数据源
    lines.append("## 不可用数据源 (unavailable_sources)")
    unavail = report.get("unavailable_sources") or []
    if unavail:
        for u in unavail:
            if isinstance(u, dict):
                lines.append(f"- {_md_cell(u.get('tool'))}: {_md_cell(u.get('reason'))}")
            else:
                lines.append(f"- {_md_cell(u)}")
    else:
        lines.append("_无_")
    lines.append("")

    # 知识片段
    lines.append("## 知识片段 (knowledge)")
    know = report.get("knowledge") or []
    if know:
        for k in know:
            if isinstance(k, dict):
                lines.append(f"- [{_md_cell(k.get('ref_id'))}] {_md_cell(k.get('text'))}")
            else:
                lines.append(f"- {_md_cell(k)}")
    else:
        lines.append("_无_")
    lines.append("")

    # 附录：原始 JSON —— 保证与服务端 report 逐字段一致（可被测试解析比对）
    lines.append("## 原始报告数据 (JSON)")
    lines.append("```json")
    lines.append(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    lines.append("```")

    return "\n".join(lines) + "\n"
