"""DelegationSpec — 委托规格（治理控制平面的唯一产物）。

MAOP 的角色是「编译规格、审批、追溯」，不是「执行工具」。DelegationSpec 是
控制平面编译出的结构化委托：谁（delegator）请求什么权限（requested scopes）委托谁
（delegatee_app + delegatee_subagent）做什么事（task），需要审批时先过
human_proxy 审批流，批准后才把规格交给目标应用的运行时（CLI/IPC/API）。

与 WorkflowStep 的区别：WorkflowStep 是「执行指令」（agent/task/depends_on），
DelegationSpec 是「治理规格」——多了 delegator（来源应用）、scopes（请求权限声明，仅准入）、
approval_required（审批门）、parent_delegation_id（委托链父节点）四个治理字段。
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class DelegationSpec(BaseModel):
    """一次跨应用委托的完整规格（BeeSpec 的 MAOP 落地）。"""

    delegation_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    delegator: str = "external"  # 来源应用（zcode/interaction/modulo/外部调用方）
    delegatee_app: str = ""      # 目标分布式应用（kilo/cline/opencode/...）
    delegatee_subagent: str = ""  # 目标 subagent（空 = 应用默认执行面）
    task: str = ""
    # 请求权限声明：只在准入时与 AgentCard 做子集校验；不构成运行时文件/网络权限。
    scopes: list[str] = Field(default_factory=list, description="requested scopes; admission check; read-only scopes use a disposable read-only shadow workdir")
    approval_required: bool = False  # 需要 human_proxy 审批后才可派发
    timeout: int = Field(default=300, ge=1)
    depends_on: list[str] = Field(default_factory=list)
    parent_delegation_id: str = ""  # 委托链父节点（空 = 根委托）
    workdir: str = ""
    trace_id: str = ""
    # 多步委托 DAG：同一 DAG 的所有节点共享 dag_id；node_id 是 DAG 内的
    # 节点名（供 depends_on / 模板 {{node_id}} 引用）。单步委托两者均为空。
    dag_id: str = ""
    node_id: str = ""
    # 幂等键：非空时同键的重复提交返回已有委托（不重复登记/执行）。
    idempotency_key: str = ""

    def requires_approval(self) -> bool:
        """是否需要 human_proxy 审批（显式声明或 scopes 为空时的保守默认）。

        请求 scopes 为空表示「未声明请求权限范围」——跨应用委托默认需要审批；
        声明了请求 scopes 且未显式要求审批的直接派发（仍只是准入声明，
        不代表外部 CLI 被限制在该范围内执行）。
        """
        return self.approval_required or not self.scopes


__all__ = ["DelegationSpec"]
