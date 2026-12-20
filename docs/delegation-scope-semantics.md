# 委托 scopes：准入声明与只读工作区影子

> 状态：2026-12-21。A 阶段（如实措辞）已落地；B 阶段先实现一个可测试的
> **workdir 只读影子副本** enforcement 点，仍未提供 OS 级沙箱。

## 结论

委托里的 `scopes`（`requested scopes`）首先仍是**请求权限声明**：准入时与
AgentCard 的 `subagents.<app>.scopes` 做子集校验，超出返回 403。

当一次执行里**每个节点都只请求 `read`**（例如 `["read"]`）且提供了非空的显式
`workdir` 时，执行器会：

1. 把该 workdir 复制到一次性临时目录；
2. 去掉副本的写权限位（POSIX 上 root 仍可写文件，Windows 权限位语义较弱）；
3. 让外部 CLI 只在该副本中运行；
4. 执行结束（成功/失败/取消）后把副本删除。

因此**原始 workdir 不会被这次执行写入**；CLI 在副本里的写入随副本丢弃。该判定
对单笔委托与 DAG（全部节点）都适用，见 `scope_enforcement.run_with_scope_enforcement`。

其余情况仍然只是准入声明，不会限制外部 CLI：

- `scopes` 含 `write`、`exec`、`network` 或多于一项；
- 没有显式 `workdir`；
- 请求 `read` 但 workdir 不存在（此时返回 409，**fail-closed**）；
- 任何未通过上面判定进入影子的执行。

每次执行都会写一条 `run.policy`（`gate: "scope"`），decision 是
`enforced_readonly_workspace_copy`、`admission_only`、`admission_only_no_workdir`
或 `deny_enforcement_unavailable`，便于区分实际 enforcement 与仅准入。

## 明确不构成 OS 沙箱

- 不限制网络访问、环境变量、继承到的凭据、子进程树或命令执行；
- 不阻止外部 CLI 用绝对路径/`..` 访问副本之外的宿主文件（它不是容器/namespace）；
- 只保护“原 workdir 不被写入”这一条协作边界；**不要用它抵御恶意 CLI**；
- 未为每个 adapter 建 read-only 能力档案；尚未实现按 adapter fail-closed。
- `scopes` 字段名未改（兼容既有客户端）；OpenAPI 描述、CLI help、UI 提示与
  `README` 已更新为上述真实语义，不再写“admission only 完全不限制”。

## B 阶段验收标准对照

1. “每个 adapter 明确 read-only 能力，不能实现者执行前 fail-closed” — **未做**；
   当前是通用 workdir 影子，不区分 adapter。
2. “至少一个 workdir/环境/网络/文件边界 enforcement，端到端证明 read 时原文件
   不被写” — **已做**：`test_scope_enforcement.py` 的 API 探针验证原 workdir 不变。
3. “`run.policy` 记录实际 enforcement 结果” — **已做**：gate=`scope` 的 decision
   标明 enforced / admission-only / denied。

在这些条件全部满足前，`scopes` 不是完整的安全控制；它只提供一条只读 workdir
边界，其余仍只是委托准入契约的一部分。
