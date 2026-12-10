"""委托成本换算：usage 快照 → USD（按 models.yaml 定价；None = 未计价）。

从 ``engine_router`` 抽出（文件规模门 800 行；定价换算属委托域而非路由职责，
路由只负责鉴权/租户过滤/响应组装）。

约定：
- 返回 None = **未计价**（usage 缺 model / 模型未登记 / 定价读取失败）——调用方
  必须显示「未计价」而不是 $0（$0 只表示定价为 0 的免费模型，两者不可混）。
- tokens 键兼容 usage_protocol 的真实键（prompt/completion）与旧展示键
  （input/output）。
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def usage_cost_usd(usage: dict[str, Any] | None) -> float | None:
    """按 models.yaml 定价把 usage 快照换算成 USD。"""
    if not usage:
        return None
    model_name = str(usage.get("model") or "")
    if not model_name:
        return None
    tokens_in = usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0
    tokens_out = usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0
    try:
        from maop.core.backends.db_utils import find_project_root
        from maop.model.registry import ModelRegistry

        registry = ModelRegistry(project_root=str(find_project_root()))
        model_def = registry.get_model(model_name)
    except (OSError, ValueError, ImportError) as exc:
        logger.warning("[delegation.pricing] 成本换算读取定价失败（按未计价处理）: %s", exc)
        return None
    if model_def is None:
        return None
    try:
        cost = (
            model_def.cost_per_1k_input * int(tokens_in) / 1000
            + model_def.cost_per_1k_output * int(tokens_out) / 1000
        )
    except (TypeError, ValueError) as exc:
        logger.warning("[delegation.pricing] 成本换算失败（按未计价处理）: %s", exc)
        return None
    return round(cost, 6)


__all__ = ["usage_cost_usd"]
