"""M4 拓扑关联（纯函数）：基于图快照边构建邻接，计算反向（被依赖）可达集合。

边的语义：source → target 表示 source 调用/依赖 target（caller → callee），
与 core_scenario 拓扑一致：api-gateway → order-service → payment-service → payment-db。
因此根因（被依赖方）位于传播路径末端，反向可达的异常实体越多，越可能是根因。

无图快照时调用方传入空邻接，所有拓扑项退化为 0，排序降级为时间 + 分数（AC6）。
"""
from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable


def build_adjacency(edges: Iterable[tuple[str | None, str | None]]) -> dict[str, set[str]]:
    """由 (source, target) 边列表构建正向邻接表 source -> set(target)。

    接受 GraphEdge 转换后的 (source_node_id, target_node_id) 元组；None 端点被忽略。
    """
    adj: dict[str, set[str]] = defaultdict(set)
    for source, target in edges:
        if source is None or target is None:
            continue
        adj[source].add(target)
    return adj


def reverse_adjacency(adj: dict[str, set[str]]) -> dict[str, set[str]]:
    """反向邻接：target -> set(source)，即「被谁依赖」。"""
    rev: dict[str, set[str]] = defaultdict(set)
    for source, targets in adj.items():
        for target in targets:
            rev[target].add(source)
    return rev


def transitive_reachable(adj: dict[str, set[str]], start: str) -> set[str]:
    """从 start 出发 BFS 的正向传递可达节点集合（含 start 自身）。

    遍历全图（不限于异常节点），对中间存在非异常节点的路径也鲁棒——
    先求完整可达集，再由调用方过滤异常节点。
    """
    visited: set[str] = {start}
    queue: deque[str] = deque([start])
    while queue:
        cur = queue.popleft()
        for nxt in adj.get(cur, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return visited


def depended_by(adj: dict[str, set[str]], entity: str) -> set[str]:
    """反向传递可达集合：entity 被哪些实体（传递）依赖（不含 entity 自身）。"""
    if not adj:
        return set()
    rev = reverse_adjacency(adj)
    reachable = transitive_reachable(rev, entity)
    reachable.discard(entity)
    return reachable


def is_sink_toward(adj: dict[str, set[str]], entity: str, target_set: set[str]) -> bool:
    """entity 是否没有任何指向 target_set 的出边（即对 target_set 而言是末端/汇点）。"""
    if not adj:
        return False
    return not any(t in target_set for t in adj.get(entity, ()))
