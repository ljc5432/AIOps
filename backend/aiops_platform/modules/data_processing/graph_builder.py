"""按需图构建：从 TopologyRelation + Entity 派生服务拓扑图快照。

无拓扑关系时返回 None（→ GRAPH_NOT_APPLICABLE），不报错。
"""
from sqlalchemy.orm import Session

from ...db.session import persist

from ...db.models_data import GraphEdge, GraphNode, GraphSnapshot, TopologyRelation
from ...core.enums import GraphType

BUILDER_VERSION = "stage1-v1"


def build_service_topology(
    db: Session,
    dataset_version_id: str,
    window_start=None,
    window_end=None,
) -> GraphSnapshot | None:
    relations = (
        db.query(TopologyRelation)
        .filter(TopologyRelation.dataset_version_id == dataset_version_id)
        .all()
    )
    if not relations:
        return None

    snapshot = GraphSnapshot(
        graph_type=GraphType.SERVICE_TOPOLOGY.value,
        dataset_version_id=dataset_version_id,
        window_start=window_start,
        window_end=window_end,
        node_count=0,
        edge_count=0,
        builder_version=BUILDER_VERSION,
        directed=True,
    )
    db.add(snapshot)
    db.flush()

    entity_ids: list[str] = []
    seen: set[str] = set()
    for rel in relations:
        for eid in (rel.source_entity_id, rel.target_entity_id):
            if eid and eid not in seen:
                seen.add(eid)
                entity_ids.append(eid)
                db.add(GraphNode(
                    graph_snapshot_id=snapshot.graph_snapshot_id,
                    node_type="ENTITY",
                    entity_id=eid,
                ))
    for rel in relations:
        db.add(GraphEdge(
            graph_snapshot_id=snapshot.graph_snapshot_id,
            source_node_id=rel.source_entity_id,
            target_node_id=rel.target_entity_id,
            edge_type=rel.relation_type,
            relation_id=rel.relation_id,
        ))
    snapshot.node_count = len(entity_ids)
    snapshot.edge_count = len(relations)
    persist(db)
    db.refresh(snapshot)
    return snapshot
