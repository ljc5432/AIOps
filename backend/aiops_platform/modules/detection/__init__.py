"""M3 异常检测引擎：统一检测器接口、注册表与检测实现。"""
from .base import (
    BaseDetector,
    DetectionResultRow,
    DetectorRegistry,
    FeatureBlock,
    load_detectors,
    registry,
)

__all__ = [
    "BaseDetector",
    "DetectionResultRow",
    "DetectorRegistry",
    "FeatureBlock",
    "load_detectors",
    "registry",
]
