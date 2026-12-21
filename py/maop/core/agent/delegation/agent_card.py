"""AgentCard — 分布式 Agent 应用的能力目录（应用 → subagent 路由）。

每套分布式 Agent 应用（zcode/codex/claude/qoder/dsh/kilo/cline/...）注册为
一张 Agent Card：应用名、运行时接入口（cli/ipc/api）、其 subagent 列表
（id、能力标签、成本档、是否免费、健康状态）。MAOP 按**能力**把委托路由到
「某应用的某个 subagent」，而不是「某可执行名」。

从 agents.yaml 加载：顶层 `subagents:` 段声明各应用的 subagent；未声明的
应用退化为单默认 subagent（id="default"，capabilities 取该应用的声明）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class SubagentCard(BaseModel):
    """一个 subagent 的能力声明。

    ``capabilities``（能做什么：codegen/search/review）与 ``scopes``（请求
    权限声明：read/write/exec/network）是两回事：前者是能力标签，后者是
    **准入声明**。委托的 requested scopes 必须是这里的子集，否则在准入时拒绝；
    该子集校验本身不是运行时权限；只请求 ``read`` 时，adapter 必须声明
    ``read_enforcement=readonly_workdir_shadow``，执行会在一次性只读影子中运行
    （显式 workdir 复制；否则空临时目录）。其余情况仍不是 OS 沙箱。未声明 scopes
    时默认 ``["read"]``，它与只读影子是两件事。
    """

    id: str
    capabilities: list[str] = Field(default_factory=list)
    scopes: list[str] = Field(default_factory=lambda: ["read"])
    read_enforcement: str = Field(
        default="admission_only",
        pattern="^(admission_only|readonly_workdir_shadow|os_sandbox_unshare)$",
        description="How read-only scopes are enforced; adapters without readonly_workdir_shadow reject read-only requests",
    )
    cost_tier: str = "free"  # free / low / high
    free: bool = True
    healthy: bool = True


class AgentCard(BaseModel):
    """一套分布式 Agent 应用的能力卡。"""

    name: str
    runtime: str = "cli"  # cli / ipc / api
    cli: str = ""         # runtime=cli 时的可执行名
    subagents: list[SubagentCard] = Field(default_factory=list)

    def find_subagent(self, subagent_id: str) -> SubagentCard | None:
        """按 id 找 subagent；空 id 返回默认（第一个）。"""
        if not self.subagents:
            return None
        if not subagent_id:
            return self.subagents[0]
        for s in self.subagents:
            if s.id == subagent_id:
                return s
        return None


def load_agent_cards(agents_yaml_path: str) -> dict[str, AgentCard]:
    """从 agents.yaml 加载 Agent Card 目录。

    `subagents:` 段声明各应用的 subagent 列表；未声明的应用退化为
    单默认 subagent（capabilities 取该应用的 capabilities 声明）。
    """
    data = yaml.safe_load(Path(agents_yaml_path).read_text(encoding="utf-8")) or {}
    declared: dict[str, list[dict[str, Any]]] = data.get("subagents", {}) or {}
    cards: dict[str, AgentCard] = {}
    for name, cfg in (data.get("agents", {}) or {}).items():
        if not isinstance(cfg, dict):
            continue
        raw_subs = declared.get(name) or []
        subagents = [
            SubagentCard(
                id=str(s.get("id", "default")),
                capabilities=list(s.get("capabilities", [])),
                scopes=list(s.get("scopes", ["read"])),
                read_enforcement=str(s.get("read_enforcement", "admission_only")),
                cost_tier=str(s.get("cost_tier", "free")),
                free=bool(s.get("free", True)),
                healthy=bool(s.get("healthy", True)),
            )
            for s in raw_subs
        ]
        if not subagents:
            subagents = [SubagentCard(
                id="default",
                capabilities=list(cfg.get("capabilities", [])),
                scopes=["read"],  # 未声明 scopes 的应用只作 ["read"] 准入声明（非只读沙箱）
                free=True,
            )]
        cards[name] = AgentCard(
            name=name,
            runtime=str(cfg.get("runtime", "cli")),
            cli=str(cfg.get("cli", "")),
            subagents=subagents,
        )
    return cards


__all__ = ["AgentCard", "SubagentCard", "load_agent_cards"]
