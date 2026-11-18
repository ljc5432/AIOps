"""实体解析：外部标识 → 内部 ent_ ID，带批量缓存。

source_id 作用域内 (source_id, external_entity_id) 唯一映射到内部实体；
无 inventory 时按外部 id 自动创建 SERVICE 实体。
"""
from sqlalchemy.orm import Session

from ...core.enums import EntityType
from ...db.models_data import Entity, EntityMapping


class EntityResolver:
    def __init__(self, db: Session, dataset_version_id: str, source_id: str):
        self.db = db
        self.dataset_version_id = dataset_version_id
        self.source_id = source_id
        self._cache: dict[str, str] = {}

    def _lookup(self, external_id: str) -> str | None:
        m = (
            self.db.query(EntityMapping)
            .filter_by(source_id=self.source_id, external_entity_id=external_id)
            .first()
        )
        return m.entity_id if m else None

    def resolve(self, external_id, external_type: str | None = None, attrs: dict | None = None) -> str | None:
        if external_id is None:
            return None
        key = str(external_id)
        if key in self._cache:
            return self._cache[key]
        found = self._lookup(key)
        if found:
            self._cache[key] = found
            return found
        ent = Entity(
            entity_type=external_type or EntityType.SERVICE.value,
            entity_name=key,
            dataset_version_id=self.dataset_version_id,
            metadata_json=attrs or {},
        )
        self.db.add(ent)
        self.db.flush()
        mp = EntityMapping(
            entity_id=ent.entity_id,
            source_id=self.source_id,
            external_entity_id=key,
            external_entity_type=external_type or EntityType.SERVICE.value,
        )
        self.db.add(mp)
        self.db.flush()
        self._cache[key] = ent.entity_id
        return ent.entity_id

    def register(
        self,
        external_id: str,
        entity_type: str,
        entity_name: str | None = None,
        instance_id: str | None = None,
        host_id: str | None = None,
        attrs: dict | None = None,
    ) -> str:
        """从 inventory 预注册实体（幂等）。"""
        key = str(external_id)
        found = self._lookup(key)
        if found:
            self._cache[key] = found
            return found
        ent = Entity(
            entity_type=entity_type or EntityType.SERVICE.value,
            entity_name=entity_name or key,
            instance_id=instance_id,
            host_id=host_id,
            dataset_version_id=self.dataset_version_id,
            metadata_json=attrs or {},
        )
        self.db.add(ent)
        self.db.flush()
        mp = EntityMapping(
            entity_id=ent.entity_id,
            source_id=self.source_id,
            external_entity_id=key,
            external_entity_type=entity_type,
        )
        self.db.add(mp)
        self.db.flush()
        self._cache[key] = ent.entity_id
        return ent.entity_id
