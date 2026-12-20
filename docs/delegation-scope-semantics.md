# 委托 scopes：准入声明与只读影子 enforcement

> 状态：2026-12-21。A 阶段（如实措辞）已落地；B 阶段按 adapter 声明
> `read_enforcement: readonly_workdir_shadow` 后，`read` 请求使用一次性只读影子
> workdir；仍不是 OS 级沙箱。

## 结论

`scopes`（`requested scopes`）首先仍是**请求权限声明**：准入时与 AgentCard 的
`subagents.<app>.scopes` 做子集校验，超出返回 403。

当一次执行里**每个节点都只请求 `read`**（例如 `["read"]`）时：

1. 准入必须通过 adapter 的 `read_enforcement` 声明。当前 `config/agents.yaml` 的
   6 个 subagent（kilo/cline/opencode/pi/codebuddy/qwenpaw）声明
   `readonly_workdir_shadow`；未声明的 adapter 会在准入阶段 403（fail-closed）。
2. 给出了显式 `workdir`：把 workdir 复制到一次性临时目录，去掉写权限位，让外部 CLI
   只在副本里运行，结束后删除副本。原 workdir 不会被写。
3. 没给显式 `workdir`：不继承进程 cwd，而是在一个**空的只读临时 workdir** 中运行；
   想读项目内容必须显式 provide `workdir`。
4. 显式 workdir 不存在：409 fail-closed。

`run.policy`（`gate: "scope"`）每次执行都会记录 decision：
`enforced_readonly_workspace_copy`、`enforced_readonly_empty_workspace`、
`admission_only`（含 write/exec 等其它 scope）或 `deny_enforcement_unavailable`。

其余情况仍然只是准入声明，不会限制外部 CLI：

- `scopes` 含 `write`、`exec`、`network` 或多于一项；
- 任何未通过上面判定进入影子的执行。

## 明确不构成 OS 沙箱

- 不限制网络访问、环境变量、继承到的凭据、子进程树或命令执行；
- 不阻止外部 CLI 用绝对路径/`..` 访问副本之外的宿主文件（它不是容器/namespace）；
- 只保护“原 workdir 不被写入”和“无 workdir 时不用 cwd”这一条协作边界；
  **不要用它抵御恶意 CLI**；
- 以 root 运行时，副本内的写权限位可能不阻止写入（写到副本后被丢弃，原目录仍不变）；
- Windows 的 chmod 语义弱于 POSIX；跨平台保证是“副本丢弃、源目录不变”，不是“写一定抛 EACCES”。

## B 阶段验收标准对照

1. “每个 adapter 明确 read-only 能力，不能实现者执行前 fail-closed” — **已做**
   （`SubagentCard.read_enforcement`；未声明的 6 个之外 adapter 对 read-only 请求 403；
   这不是 OS 隔离能力，只是本影子机制能力）。
2. “至少一个 workdir/环境/网络/文件边界 enforcement，端到端证明 read 时原文件
   不被写” — **已做**：`test_scope_enforcement.py` API 探针验证原 workdir 不变。
3. “`run.policy` 记录实际 enforcement 结果” — **已做**：gate=`scope` 的 decision
   区分 enforced / admission-only / denied。

在这些条件全部满足前，`scopes` 不是完整的安全控制；它只提供一条只读 workdir
边界，其余仍只是委托准入契约的一部分。网络、凭据和绝对路径隔离仍未做。
