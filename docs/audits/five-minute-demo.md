# MAOP 五分钟 demo：从零到第一笔可审计委托

> 2026-12-14。所有命令在本机真实跑过；耗时来自 2026-12-12 dogfood 实测。
> 目标：证明「治理链不是叙事」——5 分钟内可看到委托、审批、授权链、产物归属。

## 一键（推荐）

```bash
# 需 dashboard 已在跑（见 §1）
scripts/demo-delegation.sh --approve   # 审批链：submit → approve → 审计结果
scripts/demo-delegation.sh             # 直接执行（scopes 非空，无需审批）

BASE_URL=http://127.0.0.1:9079 ADAPTER=opencode TASK="Reply with exactly: DEMO-OK" \
  scripts/demo-delegation.sh --approve # 全参数可覆盖；PYTHON= 覆盖解释器路径
```

脚本**真实调用 API（非 mock）**，输出委托 id / status / artifact / usage / cost。
2026-12-15 实测（审批链）：`pending_approval → approve → completed`，artifact hash
落链、usage 如实为空（opencode 无 usage 出口）。

## 0. 前置（一次性）

- Python 3.10+；Node 18+（仅源码安装/构建 dashboard 时需要，PyPI 包自带预构建 dashboard）

```bash
pip install maop-orchestrator[dev]   # 或源码安装
maop init                            # 创建 ~/.maop（默认配置 + 预构建 dashboard）
```

## 1. 起服务（~10 秒）

```bash
MAOP_AUTH=0 MAOP_OWNER_MODE=1 maop start --port 9079
curl -s http://127.0.0.1:9079/api/health
# → {"status":"ok","version":"5.7.0","edition":"personal",...,"active_agents":15}
```

> `MAOP_AUTH=0 MAOP_OWNER_MODE=1` 仅本机回环的免登录 owner 模式；生产请配置 `MAOP_JWT_SECRET`。

## 2. 确认一个免费 adapter

`config/agents.yaml` 的 16 条目中，本机实测可用：**opencode**（免费模型，单任务 5–30s，偶有 429 重试）。

```bash
opencode run "Reply with exactly: HELLO"    # 先验 CLI 本身（~2s）
```

## 3. 派第一笔委托（审批链路，~5 秒）

```bash
maop delegate submit --app opencode --task "Reply with exactly: DEMO-OK"
# → {"status":"pending_approval","delegation_id":"..."}   ← scopes 为空 ⇒ 默认进审批
maop delegate show <delegation_id>      # 授权链 root→leaf、状态机
maop delegate approve <delegation_id>   # 批准并执行（CAS：并发批准唯一赢家，败者 409）
```

直接执行路径（有 scopes、无需审批）：

```bash
maop delegate submit --app opencode --task "Reply with exactly: DEMO-OK" --scopes read
```

## 4. 看成本与审计（~1 秒）

```bash
maop delegate show <delegation_id>
# status: completed / artifact_id: <hash> / artifact_owner: opencode
# cost: 未计价（模型未登记定价） 或 cost: $0.000146
```

dashboard：`http://127.0.0.1:9079` → 侧栏「治理」组 → **委托链** → 详情
（规格 / 授权链 / 生命周期事件 / DAG 节点 / 租户 / 用量 / 成本）。

## 真实耗时（2026-12-12 实测）

| 环节 | 耗时 |
|---|---|
| server 启动到健康 | ~10s |
| 直接执行委托（scopes 非空） | 5.4s / 17.1s / 25.1s（opencode 免费模型 429 重试波动） |
| 审批 CAS 竞争 | 毫秒级（8 线程压测恰好 1 胜） |
| 完整链落链（completed + artifact hash） | 17.1s |

## 边界（诚实）

- 首图上传 inline 加载 CLIP：启动预热默认**关闭**（2026-12-12 导入死锁热修，见 CHANGELOG）。
- usage 为空时成本显示「未计价」——不编造 $0。
- DAG 的 usage 为整单聚合；逐节点成本需 per-step usage 协议，暂不支持。
- 跨项目委托（外部应用接入）暂缓。
