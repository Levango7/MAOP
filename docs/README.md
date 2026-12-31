# MAOP 文档中心

> **MAOP** (Multi-Agent Orchestration Platform) — 个人版，免费开源
> **MAOS** (Multi-Agent Orchestration Suite) — 企业版，需 License

欢迎来到 MAOP 文档中心。本索引入口页按类别组织全部文档，帮助您快速定位所需内容。

**导航提示：** 若您是首次使用，建议从"快速入门"起步；若需了解系统架构，请查阅"架构设计"；运维人员请直接跳转"部署运维"。

---

## 第1章 快速入门

| 文档 | 说明 |
|------|------|
| [用户指南](./user-guide.md) | MAOP 入门与操作手册，覆盖安装、配置、Agent 管理、记忆系统等核心功能 |
| [API 示例](./api-examples.md) | 常见用例的 curl / Python 示例，含认证、Agent 调用、记忆检索等场景 |
| [API 参考](./api-reference.md) | 完整 HTTP 与 WebSocket 端点规格（v5.2.0），2026-09-29 按代码重算 482 个 `/api` 端点（Personal；企业版 554，口径见文内"端点计数"节），供集成方与运维人员查阅 |

---

## 第2章 架构设计

| 文档 | 说明 |
|------|------|
| [技术白皮书](./technical-whitepaper.md) | MAOP 架构、设计目标、多租户隔离、合规性、可观测性技术白皮书 |
| [Nexus 统一编排平台 HLD](./Nexus统一编排平台_HLD.md) | 五层架构（交互层→网关层→编排层→能力节点层→事件/可观测层）高层设计 |
| [Nexus 交付流水线 LLD](./Nexus交付流水线_LLD.md) | 需求→编码→审查→构建→测试→部署→压测→回归 8 阶段交付流水线低层设计 |
| [数据库 Schema](./database-schema.md) | 数据库表结构参考（130 张表，2026-09-29 重算；当前记录 53 张） |
| [设计规范](./DESIGN_RULES.md) | Dashboard 权威设计规范 — 色彩体系、组件契约、交互模式 |
| [v6 产品蓝图](./product-v6-blueprint.md) | Run-first 定位、首公里契约、目标 IA、架构收敛与 M0–M3 里程碑（2026-10-20） |
| [产品整合方案](./product-consolidation.md) | 产品定位（外部 CLI agent 的编排与治理层）+ 资产盘点 + 留/删/补/改处置台账与执行顺序 |
| [委托 scopes 语义](./delegation-scope-semantics.md) | 准入子集校验 + read 的 adapter 声明 / 临时只读影子 workdir；不是 OS 沙箱（2026-12-21） |
| [治理执行面矩阵](./governance-enforcement-matrix.md) | 各入口 × 权限/scopes/审批/预算/env/actor/防篡改链/租户/配额，逐格 enforced/recorded/missing（2026-12-21） |
| [治理动作级 RBAC](./governance-action-rbac.md) | 委托 submit/approve/reject/cancel/read、DAG 与 stats 的独立动作枚举和 viewer/operator/admin 映射（2026-12-21） |
| [治理 drill：可复现离线验收](./audits/governance-drill.md) | 一条命令复核 7 个治理场景；确定性 stub，**不是**外部 CLI 真实 dogfood（2026-12-21） |
| [真实 dogfood 样本 2026-12-21](./audits/real-dogfood-2026-12-21.md) | 独立 ledger 的 1 笔真实 opencode 只读 completed（14s，artifact 与 token 一致）；不是多场景覆盖 |
| [真实治理分支 2026-12-21](./audits/real-branches-2026-12-21.md) | 真实路由/状态机 6 分支，含 tenant（内存 registry fixture）与 budget（真实 CostTracker SQLite + Dispatcher 门）；非生产负载证据 |
| [OS 沙箱原生 CLI 启动探测 2026-12-21](./audits/os-sandbox-2026-12-21.md) | 原生 Linux opencode 在 sealed_scope 下 `--version` 成功；完整模型任务仍未通过，默认仍 shadow |
| [治理 v1 治理聚焦 profile](./governance-v1-product-profile.md) | 默认 governance 侧栏；旧记忆/市场/演化 UI 与 API 可逆下线（API 默认 410）；回滚需 `VITE_MAOP_NAV_PROFILE=full` + `MAOP_LEGACY_SURFACES_ENABLED=1`；代码/数据保留，见 [ADR-032](./adr/032-governance-surface-freeze-and-os-sandbox-boundary.md)（2026-12-21） |
| [RBAC 有效角色](./rbac-effective-roles.md) | 有效角色 = 凭证基础角色 ∪ RBAC grants；撤 grant 不收回基础角色（2026-12-20） |
| [产品设计 RFC-001](./product-design-rfc-001.md) | MAOP 控制台从"功能仓库"到"工作台"的产品设计演进方案（A/B/C 三迭代已实施，见文末实施结果） |
| [接口盘点报告](./_盘点_MAOP_OpsMesh_Interaction.md) | MAOP × OpsMesh × Interaction 三项目接口盘点，含 API 端点/鉴权/事件总线 |
| [架构决策记录](./adr/README.md) | ADR 001–032，含双版架构、HA 设计、Python 主引擎、安全加固、治理层定位（ADR-031）与治理聚焦冻结（ADR-032）等关键决策 |

### 战略文档的权威顺序（2026-12-12 落文）

同一主题存在多份战略文档时，按以下顺序取权威口径（ADR-031 曾指出"五份并行互不引用"，本表收口）：

| 顺序 | 文档 | 职权 |
|---|---|---|
| 1 | [ROADMAP](../ROADMAP.md) | **范围与验收标准正本**——各版本节的内容/验收以 ROADMAP 为准 |
| 2 | [ADR-031](./adr/031-governance-layer-positioning.md) | **产品定位正本**——外部 CLI agent 的编排与治理层，不提供 agent 运行时 |
| 3 | [PRD 三阶段](./prd-three-phase-roadmap.md) / [HLD 三阶段](./hld-three-phase-roadmap.md) | 阶段路线与高层设计（背景与方向；具体范围回落到 ROADMAP） |
| 4 | [investment-plan-2026Q4](./investment-plan-2026Q4.md) | 施工记录 / 优先级建议（ROADMAP v5.2.x 段已将其降级为施工记录） |
| 5 | [v6 产品蓝图](./product-v6-blueprint.md) | 历史参考（2026-10-20 的 Run-first 设想；与 ADR-031 冲突处以 ADR-031 为准） |

---

## 第3章 部署运维

| 文档 | 说明 |
|------|------|
| [部署指南](./deployment.md) | 全部署方式覆盖：Docker Compose、Kubernetes（Operator/Helm）、裸机（PM2/systemd）、TLS、监控、升级回滚 |
| [发布灰度与回滚预案](./release-rollback.md) | PyPI 库形态下的 rc tag 灰度通道、晋级判据、量化回滚触发条件与三条回滚路径 |
| [试运行清单](./trial-run-checklist.md) | v5.10.0 起试运行阶段：启动前置、观察项与口径、2026-12-31 首跑 4 笔真委托实证、2027-01-11 复查 gate（2026-12-31） |
| [环境变量配置](./configuration.md) | 全部环境变量权威参考（100+ 变量），含默认值、必填标注、生产检查清单 |
| [运维手册](./runbook.md) | 生产环境运维 Runbook — PG 故障切换、备份恢复、监控告警 |
| [故障排查](./troubleshooting.md) | 系统化故障排查手册，含诊断工具、常见问题与解决流程 |
| [容量规划](./capacity-planning.md) | 各组件资源需求基准、小/中/大/超大部署配置、扩缩容策略 |
| [性能基准](./performance-benchmarks.md) | 性能基准数据、API 延迟分级、资源使用基线、调优指南 |
| [SLA](./sla.md) | 服务等级协议 — 可用性 SLO、违约补偿条款 |
| [支持政策](./support-policy.md) | 三级支持体系（社区/标准/企业）、响应 SLA、生命周期 |
| [服务条款](./terms-of-service.md) | 双版许可条款、用户义务、责任限制 |
| [隐私政策](./privacy-policy.md) | 数据收集与处理政策（PIPL/GDPR/CCPA 合规） |
| [数据处理协议 (DPA)](./dpa.md) | 企业版托管服务数据处理协议 — 子处理者、跨境传输、安全事件 |
| [贡献者许可协议 (CLA)](./cla.md) | 贡献者知识产权安排与许可授予 |

---

## 第4章 开发指南

| 文档 | 说明 |
|------|------|
| [贡献指南](./contributing.md) | 开发环境搭建、CI/CD 流程、代码规范、发布流程 |
| [CI 门禁与触发面](./ci-gates.md) | 哪些检查一定跑、哪些会跳过、如何分辨"跳过了"与"根本没跑"；容器作业只在 trunk push 跑的坑与前端覆盖率下限 |
| [分支策略](./BRANCH_STRATEGY.md) | Trunk-based 开发模型 — master/develop/feature/fix/hotfix/release |
| [前端设计规范](./frontend-style-guide.md) | Vue 3 前端交互/视觉规范 — ListPageLayout、FilterBar、chartTokens |
| [API 参考](./api-reference.md) | 完整 HTTP/WebSocket 端点规格，供前端开发与集成联调使用 |

---

## 第5章 变更路线图

| 文档 | 说明 |
|------|------|
| [v5.0.0 发布说明](./release-5.0.0.md) | v5.0.0 major release — 不兼容变更、Phase 5b 发布/性能/合规修复 |
| [v5.0.0 迁移指南](./migration-5.0.md) | v4.5.0 → v5.0.0 全部不兼容变更与迁移步骤 |
| [API 变更日志](./API_CHANGELOG.md) | REST API 与 WebSocket API 版本变更记录（v4.4.0–v4.4.1） |
| [v5.1.0 修复计划书](./remediation-plan-v5.1.0.md) | CI/CD、依赖安全、预算守卫、死代码、文档、部署等系统性问题修复方案 |
| [三阶段演进 PRD](./prd-three-phase-roadmap.md) | 21 个月三阶段路线图产品需求文档 — 阶段一已完成、阶段二/三待启动 |
| [三阶段演进 HLD](./hld-three-phase-roadmap.md) | 三阶段路线图高层设计 — 分布式执行/智能增强/生态平台化架构设计 |
| [平台化演进](./platform-evolution.md) | Model Management、Control Plane、Contract Testing 三大支柱演进 |
| [Agent 自演化指南](./evolution-guide.md) | OBSERVE→HEAL→SUGGEST→EVALUATE→APPLY→VALIDATE→CONSOLIDATE 七段闭环 |
| [插件迁移指南](./plugin-migration.md) | delegate.ps1（switch-case）→ delegate-plugin.ps1（配置驱动）迁移步骤 |

---

## 第6章 专题指南

| 文档 | 说明 |
|------|------|
| [集成指南](./integration-guide.md) | API/Webhook/SSO/LDAP 集成总览，含认证、Agent 调用、Webhook 接收 |
| [LDAP 集成指南](./ldap-integration-guide.md) | OpenLDAP / Microsoft AD 用户认证与同步配置 |
| [SSO 集成 PRD](./prd-sso-integration.md) | OIDC + SAML 2.0 对接 Keycloak / Azure AD 产品需求文档 |
| [SAML SSO 配置指南](./enterprise/saml-sso-guide.md) | SAML 2.0 SP-initiated SSO 配置（Azure AD / Okta / ADFS） |
| [License 签发指南](./enterprise/license-issuance-guide.md) | Ed25519 签名 License 签发流程、密钥管理、客户交付（商业机密） |
| [License CRL 撤销指南](./enterprise/license-crl-guide.md) | License 在线撤销列表配置与工作原理 |
| [混淆与防破解加固](./enterprise/obfuscation-guide.md) | 企业版六层防破解深度防御模型与 PyArmor 混淆配置 |
| [OmniRoute 集成](./integrations/omniroute.md) | 160+ LLM 提供商统一网关集成 — Provider 路径 + MCP Server 路径 |
| [n8n 集成](./integrations/n8n.md) | 400+ 外部触发器/SaaS 工作流自动化集成（企业版专属） |

---

## 第7章 归档

历史文档归档于 [archive/](./archive/README.md) 目录，包含：

| 子目录 | 用途 |
|--------|------|
| `audits/` | 历史审查报告、综合分析、版本评估报告 |
| `plans/` | 历史计划文档、路线图、重构计划、执行清单 |
| `fixes/` | 修复方案、执行计划、技术债务治理 |
| `merge-plans/` | 合并计划、可行性报告、补丁测试合并方案 |

> **注意：** 归档文档仅作历史参考与追溯之用，不作为当前项目状态或架构决策的依据。当前权威文档以上述第1–6章所列为准。

### 旧版本审计/审核报告（保留但已废弃）

以下文档存在于 `docs/` 根目录但**已被 v2 版本取代**，文件头部已加 SUPERSEDED 标注，仅作历史脉络保留：

| 已废弃文档 | 取代版本 |
|-----------|---------|
| [audit-report-corrected.md](./audit-report-corrected.md) | [audit-report-corrected-v2.md](./audit-report-corrected-v2.md) |
| [design-review-report.md](./design-review-report.md) | [design-review-report-v2.md](./design-review-report-v2.md) |

---

*文档索引维护：MAOP 团队 ｜ 最后更新：2026-09-29*
