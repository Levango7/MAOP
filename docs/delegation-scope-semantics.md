# 委托 scopes：准入声明、只读影子与可选 OS 沙箱

> 状态：2026-12-21。默认 `read_enforcement: readonly_workdir_shadow` 给 `read`
> 请求一次性只读影子 workdir。另有**可选** `read_enforcement: os_sandbox_unshare`
> （Linux user/mount/net/pid namespaces）。当前六个 subagent 仍默认 shadow，
> 需要逐 adapter 显式改成 OS 沙箱。

## 结论

`scopes`（`requested scopes`）首先仍是**请求权限声明**：准入时与 AgentCard 的
`subagents.<app>.scopes` 做子集校验，超出返回 403。

当一次执行里**每个节点都只请求 `read`**（例如 `["read"]`）时：

1. 准入必须通过 adapter 的 `read_enforcement` 声明。允许值为
   `readonly_workdir_shadow` 与 `os_sandbox_unshare`；当前 6 个 subagent
   （kilo/cline/opencode/pi/codebuddy/qwenpaw）声明 `readonly_workdir_shadow`。
   其它值/未声明的 adapter 在准入阶段 403（fail-closed）。
2. 给出了显式 `workdir`：把 workdir 复制到一次性临时目录，去掉写权限位，让外部 CLI
   只在副本里运行，结束后删除副本。原 workdir 不会被写。
3. 没给显式 `workdir`：不继承进程 cwd，而是在一个**空的只读临时 workdir** 中运行；
   想读项目内容必须显式 provide `workdir`。
4. 显式 workdir 不存在：409 fail-closed。

`run.policy`（`gate: "scope"`）每次执行都会记录 decision：
`enforced_readonly_workspace_copy`、`enforced_readonly_empty_workspace`、
`enforced_os_sandbox_unshare_copy`、`enforced_os_sandbox_unshare_empty`、
`admission_only`（含 write/exec 等其它 scope）或 `deny_enforcement_unavailable`。

其余情况仍然只是准入声明，不会限制外部 CLI：

- `scopes` 含 `write`、`exec`、`network` 或多于一项；
- 任何未通过上面判定进入影子的执行。

## 可选 `os_sandbox_unshare`（Linux）

把 `read_enforcement` 显式设为 `os_sandbox_unshare` 后，执行阶段把上面的只读影子
workdir 再包进：

- 新的 user + mount + PID + network namespaces（`unshare --user --map-root-user
  --mount --net --pid --fork --mount-proc`）；
- 影子 workdir 以只读 bind mount 暴露在私有 tmpfs 上，**根文件系统 remount 只读**；
- `/tmp` 换成 tmpfs（`HOME=/tmp/home`、`TMPDIR=/tmp`）供临时缓存；
- 没有外部网络栈。

**可用性 fail-closed**：非 Linux、找不到 `unshare` 或内核不允许 user namespaces 时，
CLI driver 返回非零错误；不会悄悄退回 shadow。只支持 `driver: cli`，其它 driver
在 sealed context 中返回 `-2`。

**WSL interop 预检**：Windows 安装的 CLI 常位于 `/mnt/<drive>/...`（本机
kilo/cline/opencode/pi/codebuddy 全部如此；qwenpaw 未找到）。这类 Windows interop
entrypoint 无法在 Linux namespace 中启动。`sandbox_unavailable_reason(cli)` 与
`wrap_cli_command` 现在会**提前 fail-closed**并提示改用原生 Linux CLI 或
`readonly_workdir_shadow`，不会悄悄降级，也不会等 CLI 子进程抛难读的
`UtilConnectUnix` / `node.exe: Invalid argument`。因此本机六个 adapter 仍默认
shadow；只有部署方在原生 Linux CLI 上验证通过后，才可把对应 subagent 的
`read_enforcement` 改为 `os_sandbox_unshare`。

验证：`test_scope_sandbox.py` 用真实子进程证明 workspace 写失败、根文件系统写失败、
临时 `/tmp` 可写、外网连接失败，以及 driver 确实把命令包进 sealed context。

## 边界

- **默认 shadow 不是 OS 沙箱**：不限制网络、环境、凭据、子进程或绝对路径访问；
  只保护“原 workdir 不被写入”和“无 workdir 时不用 cwd”。以 root 或 Windows 跑时
  chmod 语义较弱，但仍只写一次性副本；**不要用默认 shadow 抵御恶意 CLI**。
- **`os_sandbox_unshare` 也不是对恶意内核级攻击的保证**：根文件系统只读、无网络，
  但宿主文件仍可读（绝对路径仍在可见的只读 root 里），没有隐藏进程/凭据；
  它是操作系统 namespace 边界，不是机密性隔离或完整容器。
- 真实 CLI (kilo/cline/opencode/pi/codebuddy/qwenpaw) 尚未逐个在 OS 沙箱中完成
  真实任务 dogfood；本机 6 个 adapter 没有原生 Linux 安装（5 个 `/mnt/e` interop
  包装器 + qwenpaw 缺失）。实测 `kilo --version` 在现有 Linux namespace 下分别报
  `UtilConnectUnix`（隐藏 /run）或 `node.exe: Invalid argument`（换 mount parent），
  因此**不宣称真实 CLI 已通过**；默认继续 shadow，并对 Windows interop CLI 提前
  fail-closed。后续需在原生 Linux 安装环境完成 CLI 启动 + workdir 读取 + 无写 +
  网络边界验证后再评估切换默认。
- 2026-12-21 **原生 Linux CLI 启动探测**：临时安装 `@opencode/cli-linux-x64@2.6.6`
   的 native binary，经真实 `_run_cli` + `sealed_scope`（user/mount/net/pid
   namespace）执行 `--version` → exit 0，输出 `opencode v2.6.6`。这只证明**原生
   real CLI 能在 sealed namespace 中启动**；完整模型任务尚未在该沙箱通过，因为
   沙箱无外网且 `HOME=/tmp/home` 无 provider 凭据（需要凭据/网络的 adapter 不能
   假装能在当前隔离下完成任务）。adapter 配置仍保持 shadow；此探测不是切换默认的
   依据，也不是端到端任务成功。

## B 阶段验收标准对照

1. “每个 adapter 明确 read-only 能力，不能实现者执行前 fail-closed” — **已做**
   （`SubagentCard.read_enforcement`；未声明的 adapter 对 read-only 请求 403）。
2. “至少一个 workdir/环境/网络/文件边界 enforcement，端到端证明 read 时原文件
   不被写” — **已做**：`test_scope_enforcement.py` API 探针验证 shadow；
   `test_scope_sandbox.py` 额外证明可选 OS 沙箱的只读 root/workdir 与无网络。
3. “`run.policy` 记录实际 enforcement 结果” — **已做**：gate=`scope` 的 decision
   区分 shadow/OS sandbox / admission-only / denied。

默认 shadow、`scopes` 非 read、旧 DAG 与 bridge 仍是准入声明的一部分；它们不是
完整安全控制。
