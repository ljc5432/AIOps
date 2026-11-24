"""知识库检索离线评测：top1/top3 命中率、MRR、无关问题拒答率。

用途：改动切块策略、嵌入模型、阈值参数后跑一遍，确认检索质量没有回退。
评测集：data/knowledge/eval/retrieval_qa.json（answerable + unanswerable 两类）。

运行（容器内）::

    docker exec deploy-backend-1 python /app/scripts/evaluate_retrieval.py

参数：--top-k 5；--fail-under 0.8 时 top1 命中率低于该值退出码为 1（可用于 CI）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND))

from aiops_platform.config import get_settings  # noqa: E402
from aiops_platform.modules.conversation.rag import filter_hits, is_relevant  # noqa: E402
from aiops_platform.modules.diagnosis.llm import MockLLM, get_llm  # noqa: E402
from aiops_platform.modules.knowledge.collection import get_qdrant_client  # noqa: E402
from aiops_platform.modules.knowledge.embeddings import get_embedder  # noqa: E402
from aiops_platform.modules.knowledge.store import QdrantVectorStore  # noqa: E402

EVAL_PATH = _BACKEND / "data" / "knowledge" / "eval" / "retrieval_qa.json"


def evaluate(pairs: list[dict], store, embedder, settings, top_k: int, judge=None) -> dict:
    rows: list[dict] = []
    for pair in pairs:
        hits = store.search(embedder.embed([pair["question"]])[0], top_k=top_k)
        kept = filter_hits(hits, settings)
        # LLM 相关性判定只对阈值放行的片段生效；判定失败时 is_relevant 返回 True（fail-open）
        judge_yes = True if judge is None or not kept else is_relevant(pair["question"], kept, judge)
        sources = [h.source for h in hits]
        expected = pair["expected_source"]
        top1 = hits[0] if hits else None
        if expected is None:
            rank = None
            passed = (not kept) or (judge is not None and not judge_yes)
        else:
            rank = next((i + 1 for i, s in enumerate(sources) if s == expected), None)
            passed = rank is not None and bool(kept) and judge_yes
        rows.append(
            {
                "id": pair["id"],
                "question": pair["question"],
                "type": pair["type"],
                "expected": expected,
                "top1": top1.source if top1 else None,
                "top1_score": round(top1.score, 4) if top1 else 0.0,
                "rank": rank,
                "kept": len(kept),
                "judge": judge_yes if judge is not None and kept else None,
                "passed": passed,
            }
        )

    answerable = [r for r in rows if r["expected"] is not None]
    negative = [r for r in rows if r["expected"] is None]
    summary = {
        "total": len(rows),
        "top1_accuracy": round(sum(r["rank"] == 1 for r in answerable) / len(answerable), 4) if answerable else 0.0,
        "top3_recall": round(sum(r["rank"] is not None and r["rank"] <= 3 for r in answerable) / len(answerable), 4)
        if answerable
        else 0.0,
        "mrr": round(sum(1 / r["rank"] for r in answerable if r["rank"]) / len(answerable), 4) if answerable else 0.0,
        "reject_rate": round(sum(r["passed"] for r in negative) / len(negative), 4) if negative else 0.0,
        "answerable_pass_rate": round(sum(r["passed"] for r in answerable) / len(answerable), 4)
        if answerable
        else 0.0,
        "avg_top1_score_answerable": round(sum(r["top1_score"] for r in answerable) / len(answerable), 4)
        if answerable
        else 0.0,
        "avg_top1_score_negative": round(sum(r["top1_score"] for r in negative) / len(negative), 4) if negative else 0.0,
        "judge_enabled": judge is not None,
        "passed": sum(r["passed"] for r in rows),
    }
    return {"summary": summary, "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--json", dest="json_path", default=None, help="把完整结果写入该路径")
    parser.add_argument("--fail-under", type=float, default=0.0, help="top1 命中率低于该值时退出码 1")
    parser.add_argument("--judge", action="store_true", help="启用 LLM 相关性判定（需配置 LLM_API_KEY）")
    args = parser.parse_args()

    data = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
    settings = get_settings()
    store = QdrantVectorStore(client=get_qdrant_client())
    embedder = get_embedder()
    judge = get_llm() if args.judge else None
    if judge is not None and isinstance(judge, MockLLM):
        print("[warn] 未配置 LLM_API_KEY，相关性判定将跳过（MockLLM）")
    result = evaluate(data["pairs"], store, embedder, settings, args.top_k, judge=judge)

    for r in result["rows"]:
        flag = "PASS" if r["passed"] else "FAIL"
        judge_tag = "" if r["judge"] is None else f" judge={'Y' if r['judge'] else 'N'}"
        print(
            f"{flag} {r['id']:<10} rank={r['rank']} score={r['top1_score']:.4f} "
            f"kept={r['kept']}{judge_tag} top1={r['top1']}\n     Q: {r['question']}"
        )
    s = result["summary"]
    print(
        f"\n[summary] n={s['total']} top1={s['top1_accuracy']:.2%} top3={s['top3_recall']:.2%} "
        f"MRR={s['mrr']:.3f} reject={s['reject_rate']:.2%} "
        f"answerable_pass={s['answerable_pass_rate']:.2%} "
        f"score(answerable/negative)={s['avg_top1_score_answerable']:.4f}/{s['avg_top1_score_negative']:.4f} "
        f"judge={'on' if s['judge_enabled'] else 'off'}"
    )
    if args.json_path:
        Path(args.json_path).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.fail_under and s["top1_accuracy"] < args.fail_under:
        print(f"[fail] top1 {s['top1_accuracy']:.2%} < {args.fail_under:.0%}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
