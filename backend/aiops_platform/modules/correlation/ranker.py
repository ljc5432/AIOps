"""M4 根因候选排序（纯函数，确定性可复现，AC11/NFR6）。

打分公式（每个加项都对应 evidence 中的一项，保证可解释）：

    score = 10 * depended_by_count        # 反向（被依赖）传递可达的异常实体数
          +  5 * is_sink                  # 无指向其他异常实体的出边 → 传播末端
          +  onset_bonus                  # 最早发生 +3，其后 +2 / +1，再后 0
          +  normalized_anomaly_score     # 0..1（按本次运行最大异常分数归一化）
          +  2 * has_early_alert          # 在最早异常 onset 之前/之时存在告警事件

设计动机（core_scenario）：根因 payment-db 位于影响路径末端，被 payment-service /
order-service / api-gateway 传递依赖（depended_by=3，最高），无出边（is_sink=1），
且异常最早发生并伴随早期告警 → 综合分最高，排第 1（AC8 / TR2.7）。

降级行为：
- 无图（adjacency 为空）→ depended_by_count=0、is_sink=0，退化为时间 + 分数 + 事件（AC6）。
- 无异常点 → 返回空列表（AC7）。
- 无告警事件（alert_events 为空）→ 不生成 event 证据，不虚构（AC5）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .correlator import depended_by, is_sink_toward
from .events import AlertEvent, AnomalyPoint

# 视为「早期告警」的严重级别（EventRecord.severity 大写匹配）
_ALERT_SEVERITIES = {"ALERT", "ERROR", "CRITICAL", "WARN", "FATAL"}

# FR7：候选标注为「根因候选」，不得表述为已确认真实根因
_UNCERTAINTY = (
    "根因候选，非已确认真实根因；排序基于指标异常分数、拓扑依赖位置与时间先后，"
    "未引入因果推断模型。"
)


@dataclass
class Candidate:
    """排序后的根因候选（rcc_ 的内存形态，持久化由 tasks/correlation 负责）。"""

    entity_id: str
    rank: int
    score: float
    evidence: list[dict] = field(default_factory=list)
    uncertainty: str = _UNCERTAINTY


def _entity_aggregates(points: list[AnomalyPoint]) -> tuple[dict[str, float], dict[str, object]]:
    """按 entity 聚合：max anomaly_score 与 earliest onset。"""
    max_score: dict[str, float] = {}
    onset: dict[str, object] = {}
    refs: dict[str, object] = {}
    for p in points:
        e = p.entity_id
        s = p.anomaly_score or 0.0
        if e not in max_score or s > max_score[e]:
            max_score[e] = s
        if e not in onset or p.start_time < onset[e]:  # type: ignore[operator]
            onset[e] = p.start_time
        if e not in refs and p.source_refs and p.source_refs.get("metrics_used"):
            refs[e] = p.source_refs.get("metrics_used")
    return max_score, onset, refs  # type: ignore[return-value]


def rank_candidates(
    points: list[AnomalyPoint],
    adjacency: dict[str, set[str]] | None = None,
    alert_events: list[AlertEvent] | None = None,
) -> list[Candidate]:
    """对异常实体打分排序，返回 rank 从 1 连续递增的候选列表。"""
    if not points:
        return []

    adj = adjacency or {}
    anomalous = {p.entity_id for p in points}

    entity_max_score, entity_onset, entity_metrics_ref = _entity_aggregates(points)
    global_max = max(entity_max_score.values()) or 1.0
    earliest_onset = min(entity_onset.values())  # type: ignore[arg-type]

    # onset 排名：1 = 最早；同 onset 按 entity_id 升序，保证确定性
    onset_sorted = sorted(entity_onset.keys(), key=lambda e: (entity_onset[e], e))  # type: ignore[arg-type]
    onset_rank = {e: i + 1 for i, e in enumerate(onset_sorted)}

    # 早期告警实体：在 earliest_onset 之前/之时存在告警事件
    early_entities: set[str] = set()
    if alert_events:
        for a in alert_events:
            sev = (a.severity or "").upper()
            if sev in _ALERT_SEVERITIES and a.event_time <= earliest_onset:  # type: ignore[operator]
                early_entities.add(a.entity_id)

    scored: list[tuple[str, float, list[dict]]] = []
    for e in anomalous:
        db_set = depended_by(adj, e) if adj else set()
        db_count = sum(1 for x in db_set if x in anomalous)
        sink = 1 if is_sink_toward(adj, e, anomalous) else 0
        bonus = max(0, 4 - onset_rank.get(e, 99))
        norm = entity_max_score.get(e, 0.0) / global_max if global_max else 0.0
        early = 1 if e in early_entities else 0
        score = 10 * db_count + 5 * sink + bonus + norm + 2 * early

        evidence: list[dict] = []
        # 指标证据（必有，满足 AC5「至少一项拓扑或指标依据」）
        evidence.append(
            {
                "type": "metric",
                "summary": (
                    f"max anomaly_score={entity_max_score.get(e, 0.0):.4f} "
                    f"(normalized {norm:.3f} vs run max {global_max:.4f})"
                ),
                "ref": entity_metrics_ref.get(e),
            }
        )
        # 拓扑证据（仅当存在图快照时）
        if adj:
            evidence.append(
                {
                    "type": "topology",
                    "summary": (
                        f"depended_by={db_count} anomalous entities "
                        f"(transitive reverse reach); is_sink={bool(sink)}"
                    ),
                    "ref": None,
                }
            )
        # 事件证据（仅当真实存在早期告警时，不虚构）
        if early:
            evidence.append(
                {
                    "type": "event",
                    "summary": "early ALERT/ERROR at or before the earliest anomaly onset",
                    "ref": None,
                }
            )
        # 时间证据（必有，对应 onset_bonus，使每个打分加项都有一条 evidence，AC11 严格 1:1）
        evidence.append(
            {
                "type": "time",
                "summary": f"onset_rank={onset_rank.get(e)} (1=earliest), onset_bonus={bonus}",
                "ref": None,
            }
        )
        scored.append((e, score, evidence))

    # 确定性排序：分数降序，同分按 entity_id 升序（NFR6）
    scored.sort(key=lambda x: (-x[1], x[0]))
    return [
        Candidate(
            entity_id=e,
            rank=i + 1,
            score=round(s, 6),
            evidence=ev,
            uncertainty=_UNCERTAINTY,
        )
        for i, (e, s, ev) in enumerate(scored)
    ]
