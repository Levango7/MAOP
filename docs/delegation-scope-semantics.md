# 委托 scopes 的当前语义（仅准入声明）

> 状态：2026-12-20。用户确认先“如实改名”，再按 adapter 分批做强制执行。

## 结论

委托里的 `scopes`（`requested scopes`）**只是请求权限声明**。它在准入时与
AgentCard 的 `subagents.<app>.scopes` 做子集校验；超出声明会返回 403。
**它不是运行时权限**：不会限制外部 CLI 实际能读取/写入的文件、网络访问、
命令执行或继承到的凭据。

## 实际会做什么

- 单笔 `/api/engine/delegate` 与 DAG 的每个节点，在进入账本前由
  `_validate_delegatee()` 校验请求 scopes 是 subagent 声明范围的子集；不合法则 403。
- 请求 scopes 为空时默认需要人工审批；可通过 `approval_required=true` 或 CLI
  `--approval` 显式要求审批。
- scopes 与审批决定会写入 `delegation_ledger` 与 `run.policy`/生命周期事件，
  便于追溯。

## 不会做什么

- 不会把外部进程变成只读，也不会限制 `workdir`、`env`、网络或子进程树。
  实际驱动仍是 `create_subprocess_exec(..., cwd=workdir, env=...)`；
  默认环境继承（`MAOP_ENV_STRICT=0`）。
- 不会改变 `WorkflowStep` 的执行能力，也不会改变 AgentCard 的“能力标签”
  含义。
- 不会阻止具有宿主权限的目标应用执行其自身逻辑。

## 文档与 UI 的措辞

- API 字段仍叫 `scopes`（兼容既有客户端），OpenAPI 描述与 CLI `--scopes` 帮助
  已标注 “requested scopes; admission check only”。
- Dashboard 的委托页、新建 DAG 表单与列标题改为“请求权限声明（仅准入）”，
  并显示不限制实际执行的提示。
- 历史变更日志中“scope 强制”等表述仅指上述准入校验；本文件是当前语义正本。

## 下一阶段（B）的验收标准（尚未实现）

只有满足以下条件，文档/UI 才可以去掉“admission only”：

1. 为每个 adapter 明确 read-only 能力（例如只读 CLI 模式/沙箱/profile），
   不能实现该 scope 的 adapter 必须在执行前 fail-closed 拒绝；
2. `workdir` 白名单、环境变量白名单、网络开关与文件边界至少有一个落地 enforcement
   点，并有端到端探针测试证明“请求 read 时写文件会被拒或无权限”；
3. `run.policy` 记录实际 enforcement 结果（而不仅是准入子集校验）。

在这些条件满足前，`scopes` 不是安全控制，只是委托准入契约的一部分。
