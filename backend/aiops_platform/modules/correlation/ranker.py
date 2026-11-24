"""M4 根因候选排序（纯函数，确定性可复现，AC11/NFR6）。

打分公式（每个加项都对应 evidence 中的一项，保证可解释）：

    score = 10 * depended_by_ratio       # 反向可达的异常实体数 / 异常实体总数
          +  3 * propagates_to_ratio     # 正向可达的异常实体数 / 异常实体总数
          +  1 * onset_bonus             # 最早时间点 +3，其后 +2 / +1，再后 0（同时间点共享加分）
          +  2 * normalized_anomaly_score  # 原始 z-score 的对数归一化 0..1
          +  6 * persistence_ratio       # 该实体异常窗口数 / 单实体最多异常窗口数
          +  2 * has_early_alert         # 在最早异常 onset 之前/之时存在告警事件

证据权重设计动机：
- 拓扑计数改为**比例**（除以本次异常实体总数）。否则大范围故障时所有实体可达数趋近全集，
  拓扑项退化为「谁在图上更靠上」，不同故障会排出相同候选（TT loss / TT disk 同时排
  ts-station-service 即为该退化）。
- 正向传播权重（3）低于反向依赖（10）：根因通常被多个异常上游依赖，而它自身不一定异常地
  依赖很多下游；但仍保留正向前缀，使中游根因（如 checkoutservice）不会输给末端叶子。
- persistence_ratio 是真实故障与瞬时抖动的关键区分：注入故障通常在根因实体持续多个窗口异常，
  而继发异常多为零星单点。
- 原始分使用检测器输出的 raw_score（未饱和 z-score）做 log1p 归一化，并对 log 值做 p90 缩尾
  （winsorize）后除以缩尾后的最大值：单个极端离群值（如网络丢包造成的 1e12）不再把其余实体
  压到接近 0。若旧运行缺少 raw_score，回退为 anomaly_score 的归一化，保证向后兼容。

降级行为：
- 无图（adjacency 为空）→ 拓扑两项为 0，退化为时间 + 分数 + 持续性 + 事件（AC6）。
- 无异常点 → 返回空列表（AC7）。
- 无告警事件（alert_events 为空）→ 不生成 event 证据，不虚构（AC5）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from .correlator import depended_by, transitive_reachable
from .events import AlertEvent, AnomalyPoint

# 视为「早期告警」的严重级别（EventRecord.severity 大写匹配）
_ALERT_SEVERITIES = {"ALERT", "ERROR", "CRITICAL", "WARN", "FATAL"}

# 打分权重（见模块文档；加项与 evidence 一一对应）
_W_DEPENDED_BY_COUNT = 10.0
_W_PROPAGATES_TO_COUNT = 3.0
_W_ONSET_BONUS = 1.0
_W_NORMALIZED_ANOMALY_SCORE = 2.0
_W_PERSISTENCE = 6.0
_W_EARLY_ALERT = 2.0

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


def _entity_aggregates(
    points: list[AnomalyPoint],
) -> tuple[dict[str, float], dict[str, object], dict[str, object], dict[str, int], dict[str, float]]:
    """按 entity 聚合：max anomaly_score、earliest onset、异常窗口数、max raw_score。"""
    max_score: dict[str, float] = {}
    onset: dict[str, object] = {}
    refs: dict[str, object] = {}
    windows: dict[str, int] = {}
    max_raw: dict[str, float] = {}
    for p in points:
        e = p.entity_id
        s = p.anomaly_score or 0.0
        if e not in max_score or s > max_score[e]:
            max_score[e] = s
        if e not in onset or p.start_time < onset[e]:  # type: ignore[operator]
            onset[e] = p.start_time
        if e not in refs and p.source_refs and p.source_refs.get("metrics_used"):
            refs[e] = p.source_refs.get("metrics_used")
        windows[e] = windows.get(e, 0) + 1
        raw = (p.source_refs or {}).get("raw_score")
        if raw is not None and (e not in max_raw or float(raw) > max_raw[e]):
            max_raw[e] = float(raw)
    return max_score, onset, refs, windows, max_raw


def _quantile(values: list[float], q: float) -> float:
    """线性插值分位数（q∈[0,1]），用于对 log(raw) 做缩尾。"""
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    frac = pos - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def _normalized_raw_scores(max_raw: dict[str, float]) -> dict[str, float]:
    """把各实体的 max raw_score 归一化到 0..1。

    log1p 压缩量纲后按 p90 缩尾（winsorize）再除以缩尾最大值：
    极端离群值被截断到 p90，避免它抬高分母、把其它实体的分数压到接近 0。
    """
    if not max_raw:
        return {}
    log_raw = {e: math.log1p(v) for e, v in max_raw.items()}
    cap = _quantile(list(log_raw.values()), 0.90)
    capped = {e: min(v, cap) for e, v in log_raw.items()}
    denom = max(capped.values())
    if denom <= 0:
        return {e: 0.0 for e in log_raw}
    return {e: v / denom for e, v in capped.items()}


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

    entity_max_score, entity_onset, entity_metrics_ref, entity_windows, entity_max_raw = (
        _entity_aggregates(points)
    )
    n_anomalous = len(anomalous)
    global_max = max(entity_max_score.values()) or 1.0
    raw_norm = _normalized_raw_scores(entity_max_raw)
    max_windows = max(entity_windows.values()) if entity_windows else 1
    earliest_onset = min(entity_onset.values())  # type: ignore[arg-type]

    # onset 排名：按「不同时间点」密集排名，1 = 最早。
    # 不能按 (onset, entity_id) 打破并列：entity_id 是随机生成的，同分钟异常会随机分到不同 bonus，
    # 导致同一数据集重复运行排名抖动（core_scenario 四个实体同为 10:05 即触发过）。
    distinct_onsets = sorted(set(entity_onset.values()))  # type: ignore[arg-type]
    rank_of_onset = {t: i + 1 for i, t in enumerate(distinct_onsets)}
    onset_rank = {e: rank_of_onset[entity_onset[e]] for e in entity_onset}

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
        # 正向可达：先取完整可达集，再与异常实体求交并去掉自身
        desc_count = len((transitive_reachable(adj, e) & anomalous) - {e}) if adj else 0
        # 拓扑计数除以异常实体总数：避免异常范围扩大时所有可达数趋近全集而失去区分度
        db_ratio = db_count / n_anomalous if n_anomalous else 0.0
        desc_ratio = desc_count / n_anomalous if n_anomalous else 0.0
        bonus = max(0, 4 - onset_rank.get(e, 99))
        raw_value = entity_max_raw.get(e)
        if e in raw_norm:
            # 用未饱和的原始 z-score 拉开差距；anomaly_score 已被 z/(1+z) 压缩。
            # p90 缩尾防止极端离群值抬高分母，把其余实体的贡献压到接近 0。
            norm = raw_norm[e]
        else:
            norm = entity_max_score.get(e, 0.0) / global_max if global_max else 0.0
        persist = entity_windows.get(e, 0) / max_windows if max_windows else 0.0
        early = 1 if e in early_entities else 0
        score = (
            _W_DEPENDED_BY_COUNT * db_ratio
            + _W_PROPAGATES_TO_COUNT * desc_ratio
            + _W_ONSET_BONUS * bonus
            + _W_NORMALIZED_ANOMALY_SCORE * norm
            + _W_PERSISTENCE * persist
            + _W_EARLY_ALERT * early
        )

        evidence: list[dict] = []
        # 指标证据（必有，满足 AC5「至少一项拓扑或指标依据」）
        if raw_value is not None:
            metric_summary = (
                f"max anomaly_score={entity_max_score.get(e, 0.0):.4f}, "
                f"raw_score={raw_value:.4f} (p90-winsorized log-normalized {norm:.3f})"
            )
        else:
            metric_summary = (
                f"max anomaly_score={entity_max_score.get(e, 0.0):.4f} "
                f"(normalized {norm:.3f} vs run max {global_max:.4f})"
            )
        evidence.append(
            {
                "type": "metric",
                "summary": metric_summary,
                "ref": entity_metrics_ref.get(e),
            }
        )
        # 持续性证据：真实注入故障通常在根因实体持续多个窗口异常
        evidence.append(
            {
                "type": "persistence",
                "summary": (
                    f"anomalous_windows={entity_windows.get(e, 0)}/{max_windows} "
                    f"(ratio {persist:.3f})"
                ),
                "ref": None,
            }
        )
        # 拓扑证据（仅当存在图快照时）
        if adj:
            evidence.append(
                {
                    "type": "topology",
                    "summary": (
                        f"depended_by={db_count} anomalous entities "
                        f"(ratio {db_ratio:.3f}); "
                        f"propagates_to={desc_count} anomalous entities "
                        f"(ratio {desc_ratio:.3f})"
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
