"""M6 LangGraph 诊断主流程（单图）：上下文加载 → 知识检索 → 证据收集 → 报告生成。

约束（AC-7..AC-10）：
- 只读消费 M3/M4 产物，不写检测/关联表（不回归）；
- 报告事实仅来自工具/知识返回，LLM 不补充证据外实体/数值；
- logs/traces 数据缺失返回 unavailable 标记，不伪造、不抛错。
"""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from ..knowledge import Embedder, VectorStore
from . import tools as T
from .llm import LLMClient
from .report import compose_report


class DiagnosisState(TypedDict, total=False):
    correlation_run_id: str
    context: dict
    knowledge_items: list[dict]
    evidence: list[dict]
    unavailable_sources: list[dict]
    facts: list[dict]
    markers: list[str]
    tool_calls: list[dict]
    report: dict | None
    business_result_code: str | None
    error: str | None


def _initial_state(correlation_run_id: str) -> dict:
    return {
        "correlation_run_id": correlation_run_id,
        "context": {},
        "knowledge_items": [],
        "evidence": [],
        "unavailable_sources": [],
        "facts": [],
        "markers": [],
        "tool_calls": [],
        "report": None,
        "business_result_code": None,
        "error": None,
    }


def _record_call(result: dict) -> dict:
    return {
        "tool": result.get("tool"),
        "available": result.get("available"),
        "item_count": len(result.get("items") or []),
        "reason": result.get("reason"),
    }


def _ev(ref_type: str, ref_id: Any, summary: str) -> dict:
    return {"ref_type": ref_type, "ref_id": ref_id, "summary": summary, "available": True}


def build_diagnosis_graph(db: Session, store: VectorStore, llm: LLMClient, embedder: Embedder):
    """构造诊断图：闭包捕获 db/store/llm/embedder，避免非可序列化对象进入 state。"""

    def load_context(state: DiagnosisState) -> dict:
        ctx = T.get_correlation_context(state["correlation_run_id"], db)
        if not ctx.get("available"):
            return {"error": ctx.get("reason"), "context": ctx}
        return {"context": ctx}

    def retrieve_knowledge(state: DiagnosisState) -> dict:
        ctx = state.get("context") or {}
        markers = list(state.get("markers") or [])
        tool_calls = list(state.get("tool_calls") or [])
        if not ctx.get("available"):
            return {"knowledge_items": [], "markers": markers + ["NO_RELEVANT_KNOWLEDGE"], "tool_calls": tool_calls}
        cands = ctx.get("candidates") or []
        names = [c.get("entity_name") or c.get("entity_id") for c in cands[:3]]
        query = " ".join([n for n in names if n]) or "故障根因"
        result = T.search_knowledge(query, store, embedder, top_k=5)
        items = result["items"]
        if not items:
            markers = markers + ["NO_RELEVANT_KNOWLEDGE"]
        return {"knowledge_items": items, "markers": markers, "tool_calls": tool_calls + [_record_call(result)]}

    def gather_evidence(state: DiagnosisState) -> dict:
        ctx = state.get("context") or {}
        tool_calls = list(state.get("tool_calls") or [])
        evidence: list[dict] = []
        unavailable: list[dict] = []
        facts: list[dict] = []
        dsv_id = ctx.get("dataset_version_id")

        # 检测结果
        det = T.get_detection_results(state["correlation_run_id"], db)
        tool_calls.append(_record_call(det))
        for it in det["items"]:
            evidence.append(_ev("detection_result", it["ref_id"], f"{it.get('entity_name')} 异常分数 {it.get('anomaly_score')}"))
            facts.append({
                "entity_id": it.get("entity_id"), "entity_name": it.get("entity_name"),
                "fact": f"检测异常分数={it.get('anomaly_score')}",
                "ref_type": "detection_result", "ref_id": it["ref_id"],
            })

        # 指标
        met = T.get_metrics(dsv_id, db)
        tool_calls.append(_record_call(met))
        for it in met["items"][:20]:
            evidence.append(_ev("metric_record", it["ref_id"], f"{it.get('entity_name')} {it.get('metric_name')}={it.get('metric_value')}"))
            facts.append({
                "entity_id": it.get("entity_id"), "entity_name": it.get("entity_name"),
                "fact": f"{it.get('metric_name')}={it.get('metric_value')}",
                "ref_type": "metric_record", "ref_id": it["ref_id"],
            })

        # 拓扑
        topo = T.get_topology(dsv_id, db)
        tool_calls.append(_record_call(topo))
        for it in topo["items"][:30]:
            evidence.append(_ev("graph_edge", it["ref_id"], f"{it.get('source')}->{it.get('target')} ({it.get('edge_type')})"))

        # 知识（retrieve 节点已检索，此处仅补证据记录，不重复检索）
        for it in state.get("knowledge_items") or []:
            evidence.append(_ev("knowledge", it["ref_id"], (it.get("text") or "")[:80]))

        # 日志 / trace：缺失 → unavailable，绝不伪造
        for fn in (T.get_logs, T.get_traces):
            res = fn(dsv_id, db)
            tool_calls.append(_record_call(res))
            if not res["available"]:
                unavailable.append({"tool": res["tool"], "reason": res["reason"]})
            else:
                for it in res["items"][:20]:
                    snippet = it.get("body") or it.get("operation_name") or ""
                    evidence.append(_ev(it["ref_type"], it["ref_id"], f"{res['tool']}: {str(snippet)[:60]}"))

        markers = list(state.get("markers") or [])
        if not evidence:
            markers = markers + ["INSUFFICIENT_EVIDENCE"]

        return {
            "evidence": evidence,
            "unavailable_sources": unavailable,
            "facts": facts,
            "tool_calls": tool_calls,
            "markers": markers,
        }

    def generate_report(state: DiagnosisState) -> dict:
        if state.get("error"):
            return {"report": None, "business_result_code": "INSUFFICIENT_EVIDENCE"}
        report = compose_report(
            correlation_run_id=state["correlation_run_id"],
            context=state.get("context") or {},
            knowledge_items=state.get("knowledge_items") or [],
            evidence=state.get("evidence") or [],
            unavailable_sources=state.get("unavailable_sources") or [],
            facts=state.get("facts") or [],
            markers=state.get("markers") or [],
            llm=llm,
        )
        return {"report": report, "business_result_code": report.get("business_result_code")}

    builder = StateGraph(DiagnosisState)
    builder.add_node("load_context", load_context)
    builder.add_node("retrieve_knowledge", retrieve_knowledge)
    builder.add_node("gather_evidence", gather_evidence)
    builder.add_node("generate_report", generate_report)
    builder.add_edge(START, "load_context")
    builder.add_edge("load_context", "retrieve_knowledge")
    builder.add_edge("retrieve_knowledge", "gather_evidence")
    builder.add_edge("gather_evidence", "generate_report")
    builder.add_edge("generate_report", END)
    return builder.compile()


def run_diagnosis(
    correlation_run_id: str,
    db: Session,
    store: VectorStore,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
) -> dict:
    """执行一次诊断，返回最终 state（含 report / tool_calls / markers）。"""
    if llm is None:
        from .llm import get_llm
        llm = get_llm()
    if embedder is None:
        from ..knowledge import get_embedder
        embedder = get_embedder()
    graph = build_diagnosis_graph(db, store, llm, embedder)
    return graph.invoke(_initial_state(correlation_run_id))
