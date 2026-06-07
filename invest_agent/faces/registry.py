"""五面注册表：key -> FaceModule 单例。

各面随阶段逐步解锁：在此显式登记已实现的面。编排器只依赖本表，
不直接 import 具体面，便于增量上线与替换实现。
"""
from __future__ import annotations

from invest_agent.faces.base import FaceModule

# 标准面 key（顺序即报告默认呈现顺序）
FACE_FUNDAMENTAL = "fundamental"
FACE_EVENT = "event"
FACE_SENTIMENT = "sentiment"
FACE_CAPITAL = "capital"
FACE_TECHNICAL = "technical"

FACE_ORDER = [
    FACE_FUNDAMENTAL,
    FACE_EVENT,
    FACE_SENTIMENT,
    FACE_CAPITAL,
    FACE_TECHNICAL,
]

FACE_TITLES = {
    FACE_FUNDAMENTAL: "基本面",
    FACE_EVENT: "题材面",
    FACE_SENTIMENT: "情绪面",
    FACE_CAPITAL: "资金面",
    FACE_TECHNICAL: "技术面",
}

_REGISTRY: dict[str, FaceModule] = {}


def register_face(face: FaceModule) -> FaceModule:
    _REGISTRY[face.key] = face
    return face


def get_face(key: str) -> FaceModule | None:
    _ensure_loaded()
    return _REGISTRY.get(key)

def available_faces() -> list[str]:
    _ensure_loaded()
    return [k for k in FACE_ORDER if k in _REGISTRY] + [
        k for k in _REGISTRY if k not in FACE_ORDER
    ]


_loaded = False


def _ensure_loaded() -> None:
    """惰性加载已实现的面（随阶段增长）。缺失模块静默跳过，保证增量可用。"""
    global _loaded
    if _loaded:
        return
    _loaded = True
    _try_register("invest_agent.faces.fundamental", "FundamentalFace")
    _try_register("invest_agent.faces.event", "EventFace")
    _try_register("invest_agent.faces.sentiment", "SentimentFace")
    _try_register("invest_agent.faces.capital", "CapitalFace")
    _try_register("invest_agent.faces.technical", "TechnicalFace")


def _try_register(module_path: str, class_name: str) -> None:
    try:
        import importlib

        mod = importlib.import_module(module_path)
        cls = getattr(mod, class_name)
        register_face(cls())
    except Exception:  # noqa: BLE001  尚未实现/依赖缺失则跳过
        return
