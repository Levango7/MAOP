# OS 沙箱：原生 Linux CLI 启动探测（2026-12-21）

> 结论：原生 Linux `opencode` 2.6.6 能在当前 `unshare` 沙箱中通过真实 CLI driver
> 启动；**完整模型任务未通过 OS 沙箱验收**，默认仍为 `readonly_workdir_shadow`。

## 探测

1. 在临时目录用 npm 安装原生 Linux binary 包
   `@opencode/cli-linux-x64@2.6.6`（未改仓库 `config/agents.yaml`，未提交 binary）。
2. 用真实 `maop.delegate.drivers._run_cli` + `sealed_scope`（user/mount/net/pid
   namespace、只读 root/workdir、tmpfs /tmp）执行：
   - `AgentConfig(cli=<native opencode binary>, cli_args="--version", driver="cli")`
   - 输出：`opencode v2.6.6`；exit code 0。
3. 对照：已安装的 `/mnt/e/dev-data/npm-global/kilo` 是 Windows interop 包装器；
   在 namespace 下 `kilo --version` 分别报 `UtilConnectUnix` / `node.exe: Invalid argument`。
   `sandbox_unavailable_reason(cli)` 现已在启动前拒绝这类 CLI。

## 为什么仍不切默认 / 不算端到端通过

- 完整任务需要模型 provider 网络与凭据；`os_sandbox_unshare` 设计为无外网，且
  `HOME=/tmp/home` 无既有凭据。此次只验证了原生真实 CLI 的启动，不是
  读 workdir → 完成任务 → 无写的完整通过。
- 本机 6 个已配置 read-only adapter 仍是 5 个 `/mnt/e` Windows interop 包装器 +
  缺失的 qwenpaw；`opencode` 的临时 Linux binary 未接入部署配置。
- 因此 `batch-os` 仍 wait 原生 Linux + provider/凭据策略的明确方案后再评估默认；
  不把启动探测冒充真实任务 dogfood。

## 复现（当前机器的临时安装）

```bash
mkdir -p /tmp/maop-opencode-linux
cd /tmp/maop-opencode-linux
npm install --no-save --ignore-scripts --no-audit --no-fund \
  @opencode/cli-linux-x64@2.6.6
# 将 node_modules 复制到 /opt（不要放在 /tmp 下，沙箱的 /tmp 会换成空 tmpfs）
# 然后在 py/ 下用 sealed_scope + _run_cli 执行该 binary 的 --version
```
