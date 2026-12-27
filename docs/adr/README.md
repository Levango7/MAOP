# MAOP Architecture Decision Records

| ADR | 标题 | 状态 |
|-----|------|------|
| [001](001-python-yaml-bridge.md) | Python YAML 桥接替代手写正则解析 | Accepted (2026-07-10) |
| [002](002-server-merge-orchestrator-deprecation.md) | Server 合并 & Orchestrator 废弃 | Accepted (2026-07-10) |
| [003](003-mock-fallback-removal.md) | Dashboard 假数据兜底清除 | Accepted (2026-07-10) |
| [004](004-security-hardening.md) | 安全加固（CmdDriver 全转义 + 标识符白名单） | Accepted (2026-07-10) |
| [005](005-powershell-retention.md) | 保留 PowerShell 核心引擎，Dashboard 可迁 Python | Superseded by ADR-009 (2026-07-15) |
| [006](006-sse-removal-sync-architecture.md) | Dashboard SSE 删除 & 同步架构保持 | Superseded (2026-07-21) — see "Supersession" section at the bottom. |
| [007](007-cache-warmup-fix.md) | Dashboard 缓存持久化 & Warm-Cache 修复 | Accepted (2026-07-10) |
| [008](008-dual-arch-scheduling-audit.md) | MAOP 双版本架构 & 调度流程审计 | Accepted (2026-07-10) |
| [009](009-python-primary-engine.md) | Python 主引擎 — 基于实证的架构转向 | Accepted (2026-07-15). Supersedes ADR-005 |
| [010](010-bugfix-batch.md) | Batch Bugfix — Critical/High/Medium Priority | Accepted (2026-07-15) |
| [011](011-state-unification.md) | P0-3 状态源真统一（队列/人工队列单一真源） | Accepted (2026-08-05) |
| [012](012-routing-refactor.md) | 配置化路由重构评估（仅设计/不执行） | Deferred (P2) |
| [013](013-agent-llm-direct-cli-fallback.md) | Agent 机制 — LLM 直连主路径 + CLI 降级保留（双路径并存） | Accepted (2026-07-22) — Phase F 决策记录。 |
| [014](014-ha-single-instance-status.md) | HA 单实例状态（Phase 3.2 基线） | Superseded by ADR-015 (2026-07-25) |
| [015](015-distributed-ha-redis-lease.md) | 分布式 HA Redis 租约 + Fencing Token | Accepted (2026-07-25) |
| [016](016-dual-edition-architecture.md) | 双版架构（Personal / Enterprise） | Active (2026-07-25) |
| [017](017-dual-repo-isolation.md) | 双仓库物理隔离 | Active (2026-08-20) |
| [018](018-swallowed-exception-handling.md) | 吞异常处理规范化 + HookManager 单例重置 | Accepted (2026-09-02) |
| [019](019-module-singleton-testability.md) | 模块级单例的可测性问题（MAOP_DATA_DIR 切换下路径固化） | Accepted (2026-09-02) |
| [020](020-evolution-loop-safety-boundary.md) | 自演化闭环的安全边界（EvolutionLoop Safety Boundary） | Proposed (Stub, 2026-09-06) — Phase 2 评审填充 |
| [021](021-dual-wheel-authorization.md) | 双 Wheel 授权模型（D2 决策） | Accepted (2026-08-27) |
| [022](022-multimodal-memory-store.md) | 多模态记忆的存储空间与检索架构（F2-02 落地选型） | Accepted (2026-10-12) — 两轮独立审核 |
| [023](023-quality-gates-silent-exceptions-and-file-size.md) | 静默异常与文件规模的常态化门禁（复评处置） | Accepted (2026-10-12) |
| [029](029-llm-cost-optimization.md) | LLM 成本优化（F3-05） | Proposed |
| [030](030-visual-builder-f302.md) | Workflow 可视化构建器（F3-02）骨架 | Proposed |
| [031](031-governance-layer-positioning.md) | 产品定位 — 外部 CLI agent 的编排与治理层（不提供 agent 运行时） | Accepted (2026-12-01). Supersedes ADR-013（部分保留） |
| [032](032-governance-surface-freeze-and-os-sandbox-boundary.md) | 治理聚焦面的可逆冻结与 OS 沙箱边界 | Accepted (2026-12-21) |

## 编号说明

- **024–028** 从未落盘：它们只在 [HLD 三阶段](../hld-three-phase-roadmap.md) 的 ADR 规划表里登记为 *Proposed*（Plan 质量评估 / Marketplace 沙箱 / PG RLS / Federation 隐私 / LLM 路由降级）；2026-12-21 治理聚焦（ADR-032）后相关主题已冻结。
- **022** 目录内曾有两份文件：本表列的 ADR 正文 `022-multimodal-memory-store.md`；另一份同前缀 022 的配套实施方案（非 ADR）已于 2026-12-27 移至 [docs/multimodal-batch1-plan.md](../multimodal-batch1-plan.md)。
- 本表的完整性由 `py/scripts/check_adr_index.py`（CI `docs-gate`）强制：文件↔索引双向一致、编号唯一、空缺编号须在此说明、`docs/README.md` 的 ADR 范围须与最大编号一致。
