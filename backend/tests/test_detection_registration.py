"""Atomic cold registration and caller-transaction ownership regressions."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiops_platform.db.models_detection import Detector, DetectorVersion
from aiops_platform.modules.detection import registry


@pytest.fixture
def registration_engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'registration.sqlite'}")
    Detector.__table__.create(engine)
    DetectorVersion.__table__.create(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.mark.parametrize("missing_model", [Detector, DetectorVersion])
def test_concurrent_registration_reuses_one_version(registration_engine, missing_model):
    engine = registration_engine
    both_absent = Barrier(2, timeout=10)
    if missing_model is DetectorVersion:
        with Session(engine) as db:
            db.add(Detector(detector_key="statistical_zscore", name="already registered"))
            db.commit()

    class RegisterSession(Session):
        def scalar(self, statement, *args, **kwargs):
            value = super().scalar(statement, *args, **kwargs)
            if statement.column_descriptions[0].get("entity") is missing_model and value is None:
                both_absent.wait()
            return value

    def register(_):
        with RegisterSession(engine) as db:
            result = registry.get("statistical_zscore")().get_or_create_version(db)
            db.commit()
            return result

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(register, range(2)))
    assert results[0] == results[1]
    with Session(engine) as db:
        assert db.query(Detector).count() == db.query(DetectorVersion).count() == 1
        assert db.query(DetectorVersion).one().detector_id == db.query(Detector).one().detector_id


def test_registration_rolls_back_with_caller_work(registration_engine):
    engine = registration_engine
    with Session(engine) as db:
        db.add(Detector(detector_key="unrelated-pending-work", name="caller record"))
        result = registry.get("statistical_zscore")().get_or_create_version(db)
        assert result
        # Nothing was committed behind the caller's back, including new registration.
        with Session(engine) as observer:
            assert observer.query(Detector).count() == observer.query(DetectorVersion).count() == 0
        db.rollback()
    with Session(engine) as db:
        assert db.query(Detector).count() == db.query(DetectorVersion).count() == 0


def test_warm_registration_is_read_only_and_new_version_keeps_metadata(registration_engine):
    engine = registration_engine
    detector = registry.get("statistical_zscore")()
    with Session(engine) as db:
        original_id = detector.get_or_create_version(db)
        original_name = db.query(Detector).one().name
        original_config = db.query(DetectorVersion).one().default_config
        db.query(Detector).one().is_active = False
        db.commit()
    writes = []

    def record_write(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append(statement)

    event.listen(engine, "before_cursor_execute", record_write)
    try:
        with Session(engine) as db:
            detector.name = "changed class metadata"
            detector.default_config = {"new": "default"}
            assert detector.get_or_create_version(db) == original_id
            db.commit()
        assert not writes
    finally:
        event.remove(engine, "before_cursor_execute", record_write)
    with Session(engine) as db:
        detector.version = "regression-new-version"
        assert detector.get_or_create_version(db) != original_id
        db.commit()
        assert db.query(Detector).count() == 1 and db.query(DetectorVersion).count() == 2
        assert db.query(Detector).one().name == original_name
        assert db.query(Detector).one().is_active is False
        assert db.query(DetectorVersion).filter_by(detector_version_id=original_id).one().default_config == original_config


def test_registration_does_not_ignore_other_integrity_errors(registration_engine):
    detector = registry.get("statistical_zscore")()
    detector.default_config = {"test": True}
    with Session(registration_engine) as db:
        # An unrelated invalid pending row must not be silently discarded to recover registration.
        db.add(Detector(detector_key="invalid-unrelated-row", name=None))
        with pytest.raises(IntegrityError):
            detector.get_or_create_version(db)
        db.rollback()
    with Session(registration_engine) as db:
        assert db.query(Detector).count() == 0
