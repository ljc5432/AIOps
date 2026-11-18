"""M4 异常关联与根因候选分析（Stage 3）：纯函数领域逻辑。

模块边界：本包不依赖 Celery / DB，便于在无外部服务下单测。
- events：异常点 → 异常事件聚合。
- correlator：拓扑邻接与反向（被依赖）可达计算。
- ranker：根因候选确定性打分排序。
"""
from .correlator import build_adjacency, depended_by, is_sink_toward, reverse_adjacency
from .events import AlertEvent, AnomalyEvent, AnomalyPoint, organize_anomaly_events
from .ranker import Candidate, rank_candidates

__all__ = [
    "AlertEvent",
    "AnomalyEvent",
    "AnomalyPoint",
    "Candidate",
    "build_adjacency",
    "depended_by",
    "is_sink_toward",
    "organize_anomaly_events",
    "rank_candidates",
    "reverse_adjacency",
]
