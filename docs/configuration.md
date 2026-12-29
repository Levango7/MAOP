# MAOP 环境变量配置说明

> 本文档是 MAOP 所有环境变量的权威参考。涵盖 `.env.example` 中已定义的变量以及代码中使用但未列入示例的变量。
>
> **配置加载优先级**：环境变量 > `.env` 文件 > 代码内默认值（`settings.py` 的 Field defaults）
>
> **最后更新**：2026-09-14 ｜ **对应版本**：v5.2.0

---

## 目录

- [1. 核心配置](#1-核心配置)
- [2. 安全与认证](#2-安全与认证)
- [3. TLS/HTTPS](#3-tlshttps)
- [4. 日志与监控](#4-日志与监控)
- [5. 数据库与存储](#5-数据库与存储)
- [6. 记忆系统](#6-记忆系统)
- [7. 缓存与队列后端](#7-缓存与队列后端)
- [8. Redis 配置](#8-redis-配置)
- [9. PostgreSQL 配置](#9-postgresql-配置)
- [10. Vault 配置](#10-vault-配置)
- [11. etcd 配置（企业版）](#11-etcd-配置企业版)
- [12. OpenTelemetry 配置](#12-opentelemetry-配置)
- [13. 限流与 CORS](#13-限流与-cors)
- [14. Dashboard 配置](#14-dashboard-配置)
- [15. Worker 与调度](#15-worker-与调度)
- [16. 预算与成本](#16-预算与成本)
- [17. 熔断器](#17-熔断器)
- [18. MCP 安全](#18-mcp-安全)
- [19. CSP 安全](#19-csp-安全)
- [20. SSO/SAML 配置（企业版）](#20-ssosaml-配置企业版)
- [21. License 与 CRL](#21-license-与-crl)
- [22. n8n 集成（企业版）](#22-n8n-集成企业版)
- [23. OmniRoute 网关](#23-omniroute-网关)
- [24. 版本与运行时](#24-版本与运行时)
- [25. Agent 与 LLM 默认配置](#25-agent-与-llm-默认配置)
- [26. 演化与自愈](#26-演化与自愈)
- [27. 沙箱与工具策略](#27-沙箱与工具策略)
- [28. 路由与模型选择](#28-路由与模型选择)
- [29. 超时配置](#29-超时配置)
- [30. 备份配置](#30-备份配置)
- [31. 告警通知](#31-告警通知)
- [32. 未文档化变量补充说明](#32-未文档化变量补充说明)
- [附录：生产环境检查清单](#附录生产环境检查清单)
- [多租户（企业版）现状与边界](#多租户企业版现状与边界)
- [验证门（`plan.gates`）](#验证门plangates)
- [派发权限门（`MAOP_PERMISSION_ENFORCE`）怎么真正打开](#派发权限门maop_permission_enforce怎么真正打开)

---

## 1. 核心配置

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_ENV` | `production` | 否 | 运行环境标识。影响认证默认策略、JWT 密钥校验、数据库 URL 校验等。设为 `dev`/`development`/`local`/`test` 时认证默认禁用；其他值（含未设置）默认启用认证 |
| `MAOP_PROJECT_NAME` | `MAOP` | 否 | 项目名称，用于日志和 UI 显示 |
| `MAOP_PORT` | `9079` | 否 | **已废弃**（v5.0.0）：使用 `MAOP_DASH_PORT`。仅作文档别名，v6.0.0 移除 |
| `MAOP_DASH_PORT` | `9079` | 否 | Dashboard 监听端口（`server.py` 和 `Dockerfile` 读取） |
| `MAOP_HOME` | `~/.maop` | 否 | wheel 安装的可写目录：`maop init` 写入 config/data/logs/dashboard，数据不进 site-packages |
| `MAOP_ROOT` | `/app` | 否 | 项目根目录路径（旧名，建议改用 `MAOP_ROOT_DIR`） |
| `MAOP_ROOT_DIR` | （空） | 否 | 运行根目录（优先于 `MAOP_ROOT`；空则依次探测源码检出与 `MAOP_HOME`） |
| `MAOP_DEBUG` | `0` | 否 | 调试模式开关。设为 `1`/`true`/`yes` 启用 |
| `MAOP_LOG_LEVEL` | `INFO` | 否 | 日志级别：`DEBUG`/`INFO`/`WARNING`/`ERROR`/`CRITICAL` |
| `MAOP_EDITION` | `auto` | 否 | 版本选择：`personal`（个人版）/`enterprise`（企业版）/`auto`（按 License 自动检测） |

## 2. 安全与认证

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_AUTH` | `1` | 否 | **已废弃**（v5.0.0）：使用 `MAOP_AUTH_ENABLED`。仍可读但触发 `DeprecationWarning`，v6.0.0 移除 |
| `MAOP_AUTH_ENABLED` | （见说明） | 否 | 认证启用开关。默认值由 `_default_auth_enabled()` 决定：仅 `dev`/`development`/`local`/`test` 环境默认禁用，其他一律启用 |
| `MAOP_AUTH_DISABLED_ADMIN` | `0` | 否 | 认证禁用时匿名用户角色。`0`=read 角色，`1`=admin 角色（本地开发工具需要写权限时设置） |
| `MAOP_AUTH_DB_PATH` | （空） | 否 | 认证数据库路径（空则默认 `data/auth.db`） |
| `MAOP_JWT_SECRET` | （空） | **生产必填** | JWT 签名密钥。生产环境必须设置 ≥32 字符随机字符串。生成：`python -c "import secrets; print(secrets.token_hex(32))"`。留空时非生产环境自动生成并持久化到 `data/jwt_secret` |
| `MAOP_JWT_TTL_S` | `7200` | 否 | JWT Token 有效期（秒），默认 2 小时。代码位置：`auth.py:76` |
| `MAOP_JWT_ALLOW_EPHEMERAL` | `1` | 否 | 允许临时 JWT 密钥（非生产环境自动生成时使用） |
| `MAOP_ADMIN_PASSWORD` | （空） | **生产必填** | 初始管理员密码。留空则自动生成随机密码并保存到 `data/.admin-password`。生产环境必须设置 ≥16 位随机强密码 |
| `MAOP_ADMIN_PASSWORD_FILE` | （空） | 否 | Docker secrets 标准支持。设置后从文件读取管理员密码，优先级高于 `MAOP_ADMIN_PASSWORD`。示例：`/run/secrets/maop_admin_password` |
| `MAOP_KEY` | （空） | 否 | API Key Vault 主密钥（Fernet 格式）。生产环境必填，用于 API Key 加解密 |
| `MAOP_KEY_FILE` | （空） | 否 | API Key Vault 密钥文件路径（替代 `MAOP_KEY`） |
| `MAOP_API_KEY` | （空） | 否 | 外部服务 API Key（部分适配器使用） |
| `MAOP_SECRET_KEY` | （空） | 否 | 通用密钥（部分安全模块使用） |
| `MAOP_CREDENTIAL_KEY` | （空） | 否 | 凭证加密密钥环境变量名引用（`credential_vault.py`） |
| `MAOP_TRUST_PROXY` | `0` | 否 | 信任 `X-Forwarded-For` 头。反代后端设为 `1`，默认 `0` 防止 IP 伪造 |
| `MAOP_HOOK_FAIL_MODE` | `raise` | 否 | Hook 失败模式：`raise`（抛异常）或 `log`（仅记录） |
| `MAOP_ALLOW_DESTRUCTIVE_DOWNGRADE` | `0` | 否 | 允许破坏性降级（数据迁移回退时使用） |

## 3. TLS/HTTPS

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_TLS` | `0` | 否 | **已废弃**（v5.0.0）：使用 `MAOP_TLS_ENABLED`，v6.0.0 移除 |
| `MAOP_TLS_ENABLED` | `0` | 否 | 启用 TLS 直连（uvicorn 单 worker 模式）。生产环境推荐使用 nginx 终结 TLS |
| `MAOP_TLS_CERT` | （空） | 否 | TLS 证书路径（短名，与 `MAOP_TLS_CERT_FILE` 等效） |
| `MAOP_TLS_KEY` | （空） | 否 | TLS 私钥路径（短名，与 `MAOP_TLS_KEY_FILE` 等效） |
| `MAOP_TLS_CERT_FILE` | （空） | 否 | TLS 证书路径（长名） |
| `MAOP_TLS_KEY_FILE` | （空） | 否 | TLS 私钥路径（长名） |
| `MAOP_TLS_MIN_VERSION` | `TLSv1_2` | 否 | 最低 TLS 版本：`TLSv1_2` 或 `TLSv1_3`（TLSv1/TLSv1_1 已拒绝） |
| `MAOP_TLS_ALLOW_DEPRECATED` | `0` | 否 | 允许不安全 TLS 版本（TLSv1/TLSv1_1）。仅用于遗留集成调试 |
| `MAOP_TLS_CERT_DIR` | `./certs/nginx` | 否 | nginx TLS 证书目录（bind mount，宿主机目录须存在） <!-- docs-gate: skip=环境变量的默认值是宿主机路径，不是仓库文件 --> |
| `MAOP_TLS_CERT_FILENAME` | `fullchain.pem` | 否 | 证书文件名（位于 `MAOP_TLS_CERT_DIR` 内） |
| `MAOP_TLS_KEY_FILENAME` | `privkey.pem` | 否 | 私钥文件名（位于 `MAOP_TLS_CERT_DIR` 内） |

## 4. 日志与监控

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_JSON_LOG` | `1` | 否 | JSON 结构化日志输出（适配 ELK/Loki/CloudWatch）。容器环境建议设为 `1` |
| `MAOP_JSON_LOG_FILE` | （空） | 否 | JSON 日志文件路径（空则输出到 stdout） |
| `MAOP_OTEL_ENABLED` | `0` | 否 | 启用 OpenTelemetry 分布式追踪 |
| `MAOP_METRICS_ENABLED` | `1` | 否 | 启用 Prometheus 指标采集 |
| `MAOP_METRICS_PATH` | `/api/metrics` | 否 | Prometheus 指标端点路径 |
| `MAOP_METRIC_MAX_CARDINALITY` | `1000` | 否 | 指标标签基数上限（防止高基数标签导致内存溢出） |

## 5. 数据库与存储

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_DATA_DIR` | （空） | 否 | 数据目录（空则默认 `root_dir/data`） |
| `MAOP_DB_PATH` | （空） | 否 | 主数据库路径（空则默认 `data_dir/maop.db`） |
| `MAOP_DB_PER_MODULE` | `0` | 否 | 按模块分库（每模块独立 SQLite 文件） |
| `MAOP_SQLITE_BUSY_TIMEOUT_MS` | `10000` | 否 | SQLite BUSY 超时（毫秒） |
| `MAOP_DB_BACKEND` | `sqlite` | 否 | 数据库后端选择（`db_utils.py` 读取）：`sqlite`/`postgres` |
| `MAOP_DB_URL` | （空） | 否 | SQLAlchemy URL（Alembic 迁移用，空则默认 SQLite） |
| `MAOP_DATABASE_URL` | （空） | 否 | 数据库连接 URL（覆盖默认值。生产环境必须设置带认证的连接串） |
| `MAOP_MIGRATION_BACKEND` | `sqlite` | 否 | 迁移后端：`sqlite` 或 `sql` |
| `MAOP_SQLITE_URL` | （空） | 否 | SQLite 数据库 URL（`sqlite_to_pg.py` 迁移工具用） |
| `MAOP_STORAGE_BACKEND` | `sqlite` | 否 | 存储后端（企业版）：`sqlite`/`postgres` |
| `MAOP_STORAGE_ALLOW_FALLBACK` | `0` | 否 | 允许存储后端降级到 SQLite |
| `MAOP_DB_PASSWORD` | （空） | 否 | 数据库密码（部分后端初始化使用） |

## 6. 记忆系统

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_MEMORY_DB_PATH` | （空） | 否 | 记忆数据库路径（空则默认 `data_dir/memory.db`） |
| `MAOP_MEMORY_PRUNE_TTL_DAYS` | `90` | 否 | 记忆条目 TTL（天），超期自动清理 |
| `MAOP_MEMORY_PRUNE_ON_STARTUP` | `0` | 否 | 启动时执行记忆清理 |
| `MAOP_WORKING_CACHE_MAX_SIZE` | `1000` | 否 | 工作记忆缓存最大条目数（`memory/manager.py:129`） |
| `MAOP_MULTIMODAL_BACKEND` | （空） | 否 | 多模态记忆空间后端：空=跟随 `MAOP_DB_BACKEND`；`sqlite`；`pg`/`postgresql`（pgvector≥0.5.0） |
| `MAOP_MULTIMODAL_PROVIDER` | （空） | 否 | 多模态嵌入 provider：空=自动（有 `[multimodal]` extra 且权重可用⇒真 CLIP，否则 hash 回退并记 warning）；`clip`=强制 CLIP（失败即报错）；`hash`=强制回退 |
| `MAOP_MULTIMODAL_AUTO_INDEX` | （空） | 否 | 聊天上传图片是否自动索引进多模态空间：空=自动（仅当 provider 是语义型 CLIP）；`1`=开；`0`=关。开启后上传 <10ms 返回，后台按批嵌入（ADR-022 D4），停机时 close+drain |

## 7. 缓存与队列后端

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_CACHE_BACKEND` | `memory` | 否 | 缓存后端：`memory`/`redis` |
| `MAOP_QUEUE_BACKEND` | `memory` | 否 | 队列后端：`memory`/`redis`/`rabbitmq` |
| `MAOP_KV_BACKEND` | `memory` | 否 | KV 存储后端：`memory`/`redis`/`etcd` |
| `MAOP_SECRET_BACKEND` | `local` | 否 | 密钥存储后端：`local`/`vault` |
| `MAOP_HA_BACKEND` | `memory` | 否 | 高可用后端（企业版专属）：`memory`/`redis`/`etcd` |
| `MAOP_CACHE_ALLOW_FALLBACK` | `0` | 否 | 允许缓存后端降级到内存 |
| `MAOP_QUEUE_ALLOW_FALLBACK` | `0` | 否 | 允许队列后端降级到内存 |
| `MAOP_KV_ALLOW_FALLBACK` | `0` | 否 | 允许 KV 后端降级到内存 |
| `MAOP_SECRET_ALLOW_FALLBACK` | `0` | 否 | 允许密钥后端降级到本地 |
| `MAOP_VECTOR_BACKEND` | （空） | 否 | 向量存储后端（`pg_backend.py` 使用） |
| `MAOP_REDIS_URL` | （空） | 否 | Redis 连接 URL（覆盖 host/port/password 分项配置） |
| `MAOP_RABBITMQ_URL` | （空） | 否 | RabbitMQ 连接 URL |
| `MAOP_PG_DSN` | （空） | 否 | PostgreSQL DSN 连接串 |

## 8. Redis 配置

> 启用方式：`docker compose --profile redis up -d`

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_REDIS_HOST` | `redis` | 否 | Redis 主机地址 |
| `MAOP_REDIS_PORT` | `6379` | 否 | Redis 端口 |
| `MAOP_REDIS_PASSWORD` | （空） | **启用 Redis 时必填** | Redis 密码。生产环境必须设置 ≥16 位随机强密码 |
| `MAOP_REDIS_DB` | `0` | 否 | Redis 数据库编号 |

## 9. PostgreSQL 配置

> 启用方式：`docker compose --profile postgres up -d`

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_PG_HOST` | `postgres` | 否 | PostgreSQL 主机地址 |
| `MAOP_PG_PORT` | `5432` | 否 | PostgreSQL 端口 |
| `MAOP_PG_DATABASE` | `maop` | 否 | 数据库名称 |
| `MAOP_PG_USER` | `maop` | 否 | 数据库用户名 |
| `MAOP_PG_PASSWORD` | `maop_dev` | **启用 PG 时必填** | 数据库密码。`maop_dev` 仅限本地开发，生产环境必须修改为 ≥16 位随机密码 |

## 10. Vault 配置

> 启用方式：`MAOP_SECRET_BACKEND=vault` + `docker compose --profile vault up -d`

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_VAULT_ADDR` | `http://vault:8200` | 否 | Vault 服务地址 |
| `MAOP_VAULT_TOKEN` | `dev-token` | 否 | Vault 访问令牌。`dev-token` 仅限本地开发 |
| `MAOP_VAULT_MOUNT` | `secret` | 否 | Vault KV 挂载路径 |
| `MAOP_VAULT_PATH` | `maop` | 否 | Vault 密钥路径前缀 |

## 11. etcd 配置（企业版）

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_ETCD_HOST` | （空） | 否 | etcd 主机地址 |
| `MAOP_ETCD_PORT` | `2379` | 否 | etcd 端口 |
| `MAOP_ETCD_NAMESPACE` | `maop` | 否 | etcd 命名空间前缀 |
| `MAOP_ETCD_USERNAME` | （空） | 否 | etcd 认证用户名。生产环境必须启用认证 |
| `MAOP_ETCD_PASSWORD` | （空） | 否 | etcd 认证密码。须与用户名成对提供 |
| `MAOP_ETCD_CA_CERT` | （空） | 否 | etcd CA 证书路径（TLS） |
| `MAOP_ETCD_CERT_KEY` | （空） | 否 | etcd 客户端 mTLS 私钥 |
| `MAOP_ETCD_CERT_CERT` | （空） | 否 | etcd 客户端 mTLS 证书 |

## 12. OpenTelemetry 配置

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_OTEL_ENDPOINT` | `http://otel-collector:4317` | 否 | OTLP Collector 端点 |
| `MAOP_OTEL_SERVICE_NAME` | `maop-dashboard` | 否 | 服务名称（用于追踪 span 标识） |
| `MAOP_OTEL_EXPORTER` | `otlp` | 否 | 导出器类型：`otlp`/`none` |

## 13. 限流与 CORS

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_RATE_LIMIT_ENABLED` | `1` | 否 | 启用限流 |
| `MAOP_RATE_LIMIT_RPS` | `30` | 否 | 每秒请求上限 |
| `MAOP_RATE_LIMIT_BURST` | `60` | 否 | 突发请求上限 |
| `MAOP_RATE_LIMIT` | （空） | 否 | 限流覆盖开关（测试用，设为 `0` 禁用） |
| `MAOP_CORS_ORIGINS` | `http://localhost:9079,...` | 否 | 允许的 CORS 源（逗号分隔） |
| `MAOP_APIKEY_RATE_WINDOW_S` | （空） | 否 | API Key 限流时间窗口（秒） |

## 14. Dashboard 配置

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_DASH_HOST` | `127.0.0.1` | 否 | 监听地址。容器部署须设为 `0.0.0.0`。安全默认仅本机访问 |
| `MAOP_DASH_WORKERS` | `1` | 否 | Uvicorn worker 数量。>1 时自动禁用后台任务 |
| `MAOP_WORKERS` | `4` | 否 | **已废弃**（v5.0.0）：使用 `MAOP_DASH_WORKERS`，v6.0.0 移除 |
| `MAOP_BACKGROUND_TASKS` | `1` | 否 | 启用每 worker 后台任务（备份、日志轮转、WS 推送）。多 worker 时自动禁用 |
| `MAOP_MULTIMODAL_WARMUP` | `0` | 否 | 启动预热多模态 provider。**默认关**——2026-12-12 实测预热线程导入链会与首次 engine 派发死锁（全部派发卡死），子进程预热方案落地前保持关闭 |
| `MAOP_DELEGATION_SWEEP_INTERVAL_S` | `60` | 否 | 委托账本 stale dispatched 清扫间隔（秒，最小 5）。执行器死亡后委托不会永远停在 dispatched |
| `MAOP_DELEGATION_SWEEP_GRACE_S` | `60` | 否 | 清扫宽限（秒）：`updated + timeout + grace` 已过仍 dispatched 即判执行器已死，收敛为 failed 并释放幂等键 |
| `MAOP_EXPOSE_DOCS` | （空） | 否 | 强制暴露 API 文档端点（`/api/docs`）。生产环境默认禁用 |
| `MAOP_AUTO_SCHED` | `0` | 否 | 自动调度开关 |
| `MAOP_LEGACY_SURFACES_ENABLED` | `0` | 否 | 旧记忆/检索、自演化、技能市场 API 的**回滚开关**（ADR-032）。默认 `0` 时这些 API 返回 410；`1` 恢复。同时需 `VITE_MAOP_NAV_PROFILE=full` 重建前端才恢复默认 UI |

## 15. Worker 与调度

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_WORKER_COUNT` | `4` | 否 | Worker 池大小（1–64） |
| `MAOP_DISPATCH_CONCURRENCY` | `10` | 否 | 最大并发调度数（1–100） |
| `MAOP_DISPATCH_RETRY_MAX` | `3` | 否 | 调度最大重试次数（0–10） |
| `MAOP_DISPATCH_RETRY_BASE_MS` | `500` | 否 | 调度重试基础延迟（毫秒，≥100） |

## 16. 预算与成本

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_BUDGET_DAILY_LIMIT_USD` | `0` | 否 | 日预算上限（USD）。0=无限额。也可在 Dashboard 运行时配置 |
| `MAOP_BUDGET_MONTHLY_LIMIT_USD` | `0` | 否 | 月预算上限（USD）。0=无限额 |
| `MAOP_BUDGET_ALERT_THRESHOLD` | `0.8` | 否 | 预算告警阈值（占限额比例，0–1） |
| `MAOP_BUDGET_DAILY_CALL_LIMIT` | `500` | 否 | 每日派发调用次数 starter cap；0=关闭该维度 |
| `MAOP_BUDGET_DAILY_WALL_SECONDS` | `14400` | 否 | 每日累计派发墙钟秒数 starter cap（4h）；0=关闭该维度 |
| `MAOP_BUDGET_UNPRICED_POLICY` | `deny` | 否 | 已设 USD 限额时，模型未登记价格：`deny`（默认拒绝）/`allow` |
| `MAOP_BUDGET_FAIL_CLOSED` | `0` | 否 | 预算检查自身异常时是否拒绝派发（默认 0=放行并记 bypass_error） |
| `MAOP_UNPRICED_CALL_COST_USD` | `0` | 否 | 未登记单价模型的兜底估算 USD/次；0=不估算。账本仍标 `priced=false`，不是真实账单 |
| `MAOP_PERSONAL_COST_CAP` | `0` | 否 | 个人版全局累计成本上限（USD）。达到阈值触发熔断。0=不限 |
| `MAOP_PERSONAL_COST_HARD` | `0` | 否 | 硬熔断开关。`0`=软熔断（拒绝新调用，运行中任务跑完），`1`=硬熔断（中断运行中任务） |

> 默认预算不是“完全无限”：调用次数/墙钟 starter caps 生效；USD 限额仍默认 0（不设 USD 上限）。
> 只要设了 USD 限额，未登记价格的模型默认拒绝（`budget_unpriced_policy=deny`）。调用/墙钟维度
> 来自 `cost_entries`（latency 由派发结果写入）的当日计数/累计时长，不是 USD 估算。
> 未计价调用不会进 USD 成本合计的真实花费；成本 API 的 `BudgetStatus.daily_calls_unpriced` 与
> 成本页预算卡会显示该缺口与今日 call/wall 用量（上限字段分别为 `daily_call_limit` /
> `daily_wall_limit_seconds`）。`daily_calls_priced` 是同日 priced=true 的条目数。
> 企业租户缓存重载：`MAOP_TENANT_RELOAD_TTL_S`（默认 30 秒；对 PG 后端与
> SQLite fallback 的 TenantManager 都生效，用于同机多 worker 的跨进程可见性）。

## 17. 熔断器

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_CB_FAILURE_THRESHOLD` | `5` | 否 | 触发熔断的失败次数阈值 |
| `MAOP_CB_RECOVERY_TIMEOUT_S` | `30` | 否 | 熔断恢复超时（秒） |

## 18. MCP 安全

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_MCP_STRICT_COMMAND_WHITELIST` | `1` | 否 | MCP stdio 传输严格命令白名单。生产环境必须为 `1`（禁用则关闭 RCE 保护） |
| `MAOP_PLUGIN_STRICT_CHECKSUM` | `1` | 否 | 插件校验和严格验证。`1`=fail-closed（不匹配则拒绝），`0`=仅本地开发 |

## 19. CSP 安全

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_CSP` | （空） | 否 | Content-Security-Policy 头内容（空则使用默认策略） |
| `MAOP_CSP_REPORT_ONLY` | `0` | 否 | CSP 仅报告模式（不阻止违规） |
| `MAOP_CSP_REPORT_URI` | （空） | 否 | CSP 违规报告端点 |
| `MAOP_CSP_CONNECT_SRC` | （空） | 否 | CSP `connect-src` 指令额外源 |

## 20. SSO/SAML 配置（企业版）

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_SSO_PROVIDER` | （空） | 否 | SSO 提供商类型：`oidc`/`saml` |
| `MAOP_SSO_CLIENT_ID` | （空） | 否 | SSO 客户端 ID |
| `MAOP_SSO_CLIENT_SECRET` | （空） | **启用 SSO 时必填** | SSO 客户端密钥。须 ≥32 位随机字符串 |
| `MAOP_SSO_AUTHORIZE_URL` | （空） | 否 | OIDC 授权端点 URL |
| `MAOP_SSO_TOKEN_URL` | （空） | 否 | OIDC Token 端点 URL |
| `MAOP_SSO_USERINFO_URL` | （空） | 否 | OIDC UserInfo 端点 URL |
| `MAOP_SSO_REDIRECT_URI` | （空） | 否 | SSO 回调 URI |
| `MAOP_SSO_SCOPES` | `openid profile email` | 否 | OIDC scopes（逗号分隔） |

## 21. License 与 CRL

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_LICENSE_KEY` | （空） | 否 | 企业版 License Key。也可保存到 `data/license.key` 文件 |
| `MAOP_LICENSE_MGR_PRIVATE_KEY` | （空） | 否 | License 管理器私钥路径（`licenses.py:68`，签发 License 用） |
| `MAOP_CRL_URL` | （空） | 否 | CRL（证书撤销列表）URL |
| `MAOP_CRL_CACHE_TTL_S` | `86400` | 否 | CRL 缓存 TTL（秒，默认 24 小时） |
| `MAOP_CRL_STRICT` | `0` | 否 | CRL 严格模式（撤销列表不可达时拒绝启动） |
| `MAOP_CRL_MAX_CACHE_AGE_S` | `604800` | 否 | CRL 最大缓存年龄（秒，默认 7 天） |

## 22. n8n 集成（企业版）

> 启用方式：`docker compose --profile n8n up -d`

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `N8N_BASE_URL` | `http://localhost:5678` | 否 | n8n 服务地址 |
| `N8N_USER` | `admin` | 否 | n8n 管理员用户名 |
| `N8N_PASSWORD` | `change-me-in-production` | **生产必填** | n8n 管理员密码。生产环境必须修改为 ≥16 位随机强密码 |
| `N8N_API_KEY` | （空） | **生产必填** | n8n API Key。须 ≥32 位随机密钥 |
| `N8N_WEBHOOK_SECRET` | （空） | 否 | n8n Webhook 签名密钥 |

## 23. OmniRoute 网关

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `OMNIROUTE_API_KEY` | `dummy` | 否 | OmniRoute API Key。本地网关（`http://localhost:20128`）免鉴权，设为 `dummy` 即可。远程接入须替换为真实密钥 |

## 24. 版本与运行时

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_VERSION` | （代码定义） | 否 | 版本号（通常从 `maop.__version__` 读取，一般无需手动设置） |
| `MAOP_RUNTIME` | （空） | 否 | 运行时标识（部分监控指标使用） |
| `DOC_PIPELINE_ROOT` | （空） | 否 | doc-pipeline 项目路径 |

## 25. Agent 与 LLM 默认配置

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_DEFAULT_AGENT` | `codex` | 否 | 默认 Agent 名称（`maop_plan.py:30`，Plan 阶段使用） |
| `MAOP_LLM_DEFAULT_AGENT` | `MAOP` | 否 | Chat 界面默认 Agent 名称（`chat.py:46`） |
| `MAOP_LLM_DEFAULT_MODEL` | （空） | 否 | Chat 界面默认模型名称（`chat.py:47`） |
| `MAOP_ACTIVE_AGENTS` | （空） | 否 | 活跃 Agent 数量指标（监控用） |

## 26. 演化与自愈

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_EVOLUTION_LOOP_ENABLED` | （空） | 否 | 演化循环开关。设为 `1`/`true`/`yes`/`on` 启用（`evolve_insights.py:332`） |
| `MAOP_EVOLVE_LLM_SUGGEST` | （空） | 否 | 演化 LLM 建议开关 |

## 27. 沙箱与工具策略

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_SANDBOX_DIR` | （空） | 否 | 沙箱隔离目录路径 |
| `MAOP_SANDBOX_ENV_FILE` | （空） | 否 | 沙箱环境变量文件路径 |
| `MAOP_TOOL_POLICY_CONFIG` | （空） | 否 | 工具策略配置文件路径 |
| `MAOP_TOOL_POLICY_MODE` | （空） | 否 | 工具策略模式 |
| `MAOP_QUOTA_MIDDLEWARE` | `1` | 否 | 企业版配额中间件开关。**默认 `1`（启用）**；设为 `0` 会完全关闭配额强制（配额检查不再生效）。生产环境请勿设为 `0`。注意：仅在 `maop.enterprise` 可导入且 license 激活时该中间件才真正挂载，否则静默跳过。 |

## 28. 路由与模型选择

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_ROUTE_DECISION_MODE` | （空） | 否 | 路由决策模式 |
| `MAOP_MODEL_SELECTION_LOAD_AWARE` | （空） | 否 | 模型选择负载感知开关 |
| `MAOP_TASK_DEADLINE_SECONDS` | （空） | 否 | 任务截止时间（秒） |
| `MAOP_DRY_RUN_ENFORCE` | `0` | 否 | 强制 deploy/pipeline/fileops 路由声明 dry-run（`plan.dry_run=True`），使 "dry-run" gate 真正校验执行结果信号。默认 no-op；**fail-closed**——当前执行器不产出 dry-run 信号，开启后这三条路由任务会卡在 verify。路由表无 "deploy" 键，实际只影响 pipeline/fileops |
| `MAOP_PERMISSION_ENFORCE` | `1` | 否 | 在每个 `Dispatcher.dispatch` 之前跑 `PermissionManager` + `agent.pre_dispatch` 钩子（三个真实入口 CLI run / dashboard DAG / chat 回退共享同一条门，见 `py/maop/core/security/dispatch_gate.py`）。默认 `1` = 门生效（ADR-031 治理默认生效）。**无匹配规则时判定 `allow` + `run.policy` 记账**（隐性放行可见）；显式 `deny` 规则拒绝，显式 `ask` 规则建人工审批并按拒绝处理（退出码 126）。判定 fail-closed：deny / ask / 检查异常一律拒绝。设 `0` 为逃生舱，回到旧的"门关闭=直接放行"行为 |

## 29. 超时配置

> P3-B-04: 集中式超时配置（`settings.py` 中定义）

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_SUBPROCESS_TIMEOUT_S` | `10` | 否 | 子进程调用超时（秒） |
| `MAOP_HTTP_TIMEOUT_S` | `30` | 否 | HTTP 请求超时（秒） |
| `MAOP_UPGRADE_TIMEOUT_S` | `120` | 否 | 升级操作超时（秒） |
| `MAOP_TASK_WAIT_TIMEOUT_S` | `300` | 否 | 任务等待超时（秒） |

## 30. 备份配置

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `MAOP_BACKUP_INTERVAL` | `3600` | 否 | 备份间隔（秒） |
| `MAOP_BACKUP_DIR` | （空） | 否 | 备份目录路径（`db_backup.py:97`，空则使用默认 `data/backups`） |
| `MAOP_BACKUP_S3_BUCKET` | （空） | 否 | S3 备份桶名。设置后启用 S3 上传（off-box 备份） |
| `MAOP_BACKUP_S3_PREFIX` | `backups/` | 否 | S3 备份路径前缀 |
| `MAOP_BACKUP_S3_REGION` | （空） | 否 | S3 区域 |
| `MAOP_BACKUP_S3_ENDPOINT` | （空） | 否 | S3 端点（兼容 MinIO 等） |
| `MAOP_BACKUP_KEEP_LOCAL` | `0` | 否 | S3 上传后是否保留本地副本 |
| `MAOP_LOGROTATE_INTERVAL` | `3600` | 否 | 日志轮转间隔（秒） |

## 31. 告警通知

> 启用方式：`docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile monitoring up -d`

| 变量名 | 默认值 | 必填 | 说明 |
|--------|--------|------|------|
| `WEBHOOK_URL` | `http://maop-app:9079/api/alerts/webhook` | 否 | AlertManager Webhook 接收端点 |
| `ALERTS_WEBHOOK_SECRET` | （空） | 否 | 告警 Webhook 签名密钥（`alerts.py:61`，用于验证 AlertManager 请求） |
| `ALERT_EMAIL_TO` | `admin@example.com` | 否 | 告警邮件收件人 |
| `ALERT_EMAIL_FROM` | `alertmanager@example.com` | 否 | 告警邮件发件人 |
| `SMTP_HOST` | `localhost:587` | 否 | SMTP 服务器地址 |
| `SMTP_USER` | （空） | 否 | SMTP 认证用户名 |
| `SMTP_PASSWORD` | （空） | 否 | SMTP 认证密码 |
| `SMTP_AUTH_SECRET` | （空） | 否 | SMTP AUTH SECRET |
| `SMTP_AUTH_IDENTITY` | （空） | 否 | SMTP AUTH IDENTITY |
| `SLACK_WEBHOOK_URL` | （空） | 否 | Slack Webhook URL（空则禁用 Slack 告警） |
| `SLACK_CHANNEL` | `#alerts` | 否 | Slack 告警频道 |
| `GRAFANA_PASSWORD` | `change-me-in-production` | **生产必填** | Grafana 管理员密码。生产环境必须修改 |

---

## 32. 未文档化变量补充说明

以下变量在代码中使用但未列入 `.env.example`，属于内部或高级配置：

### 32.1 运行时指标变量（只读，勿手动设置）

以下变量名是 Prometheus 指标标签，由代码自动生成，**不应手动设置**：

- `MAOP_DELEGATIONS_TOTAL` / `MAOP_DELEGATIONS_SUCCESS` / `MAOP_DELEGATIONS_FAILED` / `MAOP_DELEGATION_DURATION`
- `MAOP_MCP_CALLS_TOTAL` / `MAOP_MCP_CALL_DURATION_SECONDS` / `MAOP_MCP_CALL_ERRORS_TOTAL` 等 MCP 指标
- `MAOP_MCP_CACHE_HIT_TOTAL` / `MAOP_MCP_CACHE_MISS_TOTAL` / `MAOP_MCP_CACHE_EVICTION_TOTAL`
- `MAOP_MCP_CONCURRENT_ACTIVE` / `MAOP_MCP_SERVERS_CONNECTED` / `MAOP_MCP_RATE_LIMITED_TOTAL`
- `MAOP_MEMORY_ENTRIES` / `MAOP_PRIORITY_QUEUE_SIZE` / `MAOP_QUEUE_PENDING`
- `MAOP_TASK_PREEMPTION_TOTAL` / `MAOP_TASK_SLA_VIOLATION_TOTAL` / `MAOP_TASK_PRIORITY_DISTRIBUTION`
- `MAOP_ROUTING_DECISION_TOTAL` / `MAOP_ROUTING_DECISION_DURATION_MS`
- `MAOP_STICKY_SESSION_HIT` / `MAOP_STICKY_SESSION_MISS` / `MAOP_STICKY_SESSION_ACTIVE`
- `MAOP_CIRCUIT_BREAKER_STATE` / `MAOP_PRIORITY_WAIT_HISTOGRAMS`
- `MAOP_MODEL_SELECTION_QUOTA_REJECTED` / `MAOP_TASK_SLA_TIER_DISTRIBUTION`

### 32.2 内部测试/兼容变量

- `MAOP_ROOT_DIR_VAR` / `MAOP_ROOT_LEGACY_VAR` — 根目录环境变量兼容性测试用
- `MAOP_TLS_ENABLED_VAR` / `MAOP_TLS_LEGACY_VAR` — TLS 环境变量兼容性测试用
- `MAOP_KEY_` — API Key 前缀匹配测试用
- `MAOP_BUDGET_` — 预算前缀匹配测试用
- `MAOP_SANDBOX_` — 沙箱前缀匹配测试用
- `MAOP_TASK_PLACEHOLDER` — 任务占位符测试用
- `MAOP_BACKEND_QUEUE` — 后端队列测试用

---

## 附录：生产环境检查清单

部署生产环境前，逐项确认以下变量已正确设置：

### 必须修改的变量

- [ ] `MAOP_ENV=production`
- [ ] `MAOP_JWT_SECRET` — 设置 ≥32 字符随机密钥
- [ ] `MAOP_ADMIN_PASSWORD` 或 `MAOP_ADMIN_PASSWORD_FILE` — 设置 ≥16 位随机强密码
- [ ] `MAOP_DASH_HOST=0.0.0.0` — 容器部署须改为 `0.0.0.0`
- [ ] `MAOP_CORS_ORIGINS` — 设置为实际前端域名

### 条件必填（按启用的后端）

- [ ] `MAOP_PG_PASSWORD` — 启用 PostgreSQL 时必须修改（禁止 `maop_dev`）
- [ ] `MAOP_REDIS_PASSWORD` — 启用 Redis 时必须设置 ≥16 位随机密码
- [ ] `MAOP_KEY` 或 `MAOP_KEY_FILE` — API Key Vault 主密钥
- [ ] `MAOP_DATABASE_URL` — 生产环境必须设置带认证的连接串
- [ ] `GRAFANA_PASSWORD` — 启用监控时必须修改
- [ ] `N8N_PASSWORD` / `N8N_API_KEY` — 启用 n8n 时必须设置
- [ ] `MAOP_SSO_CLIENT_SECRET` — 启用 SSO 时必须设置 ≥32 位随机密钥
- [ ] `MAOP_VAULT_TOKEN` — 启用 Vault 时必须替换 `dev-token`

### 安全加固

- [ ] `MAOP_MCP_STRICT_COMMAND_WHITELIST=1` — MCP 命令白名单（默认已启用）
- [ ] `MAOP_PLUGIN_STRICT_CHECKSUM=1` — 插件校验和验证（默认已启用）
- [ ] `MAOP_TRUST_PROXY=1` — 反代后端须设置
- [ ] `MAOP_TLS_ALLOW_DEPRECATED=0` — 禁止不安全 TLS（默认已启用）
- [ ] `MAOP_AUTH_DISABLED_ADMIN=0` — 禁止匿名 admin（默认已启用）
- [ ] `MAOP_LEGACY_SCOPES_REQUIRED=1` — 旧 DAG / bridge 必须显式提供 `scopes`（**2026-12-28 起默认 `1`**；省略在 Engine / Dispatcher 之前直接 400，不执行）。只有迁移/排障时设 `0` 才恢复兼容路径：省略时记 `run.policy(decision=legacy_unscoped)` + `[governance.scope] legacy_unscoped` WARNING，并计入 `delegation_scorecard.py`（全局口径）。本地可得记分牌在翻转前为 `0`；只要求声明，不是完整运行时沙箱或旧 DAG 审批。
- [ ] `MAOP_GOVERNANCE_OWNER_ONLY=1` — 可选对象级读可见性（**2026-12-29 默认 `0` 关闭**）：开启后 viewer/operator 对委托列表、详情+chain、DAG 查询与 stats 只读 `requested_by == 认证 actor` 的记录，空 actor/owner 不可见，不可见详情/DAG 返回 404；admin/superadmin 全量。默认 off 仍租户内全可见；不改提交/审批/取消权限，不等价于全端点租户隔离。
- [ ] `MAOP_TENANT_ACL_ENFORCE=1` — 可选租户级 agent/model ACL（**2026-12-29 默认 `0` 关闭**）：开启且企业 `TENANT_ISOLATION` 时，Dispatcher 在 driver 前按当前 `tenant_context()` 读取企业 Tenant 的 `metadata.allowed_agents` / `metadata.allowed_models`（缺省或空列表 = 不限制；非空白名单外的 agent/model 拒绝；空 tenant、未登记租户、非法策略、非空 model 名单但模型无法解析均 fail-closed）。策略用管理员 `PUT /api/tenant/{tenant_id}/policy` 写入；不改配额，不等价全端点隔离。
- [ ] `MAOP_TENANT_QUOTA_ENFORCE=1` — 可选租户调度配额（**2026-12-29 默认 `0` 关闭**）：开启且企业 `TENANT_ISOLATION` 时，Dispatcher 在所有前门通过后、driver 前对当前 `tenant_context()` 的现有 `QuotaManager` 资源 `dispatches` 原子 `consume`（检查+计数）；无配额记录/hard_limit=0 = 不限但仍计数，达硬限 exit 126 + `run.policy(gate=tenant_quota)`；空 tenant context / 配额层异常 fail-closed。用既有 `/api/quotas` 设置 `resource="dispatches"`（daily/total）。

### 推荐配置

- [ ] `MAOP_JSON_LOG=1` — JSON 结构化日志
- [ ] `MAOP_OTEL_ENABLED=1` — 启用分布式追踪
- [ ] `MAOP_BACKUP_S3_BUCKET` — 配置 off-box 备份
- [ ] `MAOP_PERSONAL_COST_CAP` — 设置成本上限护栏

## 多租户（企业版）现状与边界

**这一节是事实陈述，不是路线图。** 2026-10-05 实测核对，目的是避免「以为隔离了、其实没有」的误判。

### 已隔离

请求侧的租户身份来自 **JWT claim** → 认证中间件写入 `request.state.tenant_id`
（`py/maop/core/security/middleware/_auth.py`）。读它的入口已收口到**唯一实现**
`py/maop/core/tenant/context.py`：

- `tenant_id_from_request(request)` —— 软读，缺省空串（单租户/个人版）；
- `require_tenant_id(request)` —— 缺失即 403（合规/审计这类「没租户就没法正确回答」的接口）。

各租户路由（notifications / memory / feedback / data / rbac / compliance /
agent_versions 等）据此过滤查询结果；`TenantManager` 另提供 `TenantRLS` /
`scoped_select` / `scoped_insert` 做行级约束。**身份绝不从 body/query 取**
（调用方能随便声明自己属于哪个租户，这是 G-07 修过的越权口子）。

### **未**隔离（编排链）

以下都在 `maop run` / dashboard DAG / chat 三条真实派发入口的路径上，目前**不分租户**：

| 组件 | 位置 | 现状 |
|---|---|---|
| 负载均衡统计 | `_global_lb`（`core/routing/load_balancer.py:567`） | 进程级单例，各租户共享 |
| 路由评分 | RouteScorer `_instance`（`core/routing/route_scorer.py:465`） | 同上 |
| 熔断器状态 | `core/reliability/circuit_breaker.py` | 按 agent 分键，**不按租户**；落 `data/maop.db` |
| 数据文件 | `get_db_path()`（`core/backends/db_utils.py`） | 由 `MAOP_DATA_DIR` 决定，全局单一 |
| agent/model 访问控制 | —— | `TenantManager.check_agent_access` / `check_model_access` **在派发链上一次都没被调用** |
| 资源配额 | —— | 同上（`check_resource_quota` 无生产调用方） |

**含义**：多租户部署下，A 租户把某个 agent 打到熔断会连带影响 B 租户；路由决策会受他租户
负载影响；`TenantManager` 里配的「某租户不许用某 agent」目前**拦不住** `maop run`。

### 已有的「缝」

`py/maop/core/tenant/context.py` 的 `tenant_context(tenant_id)` 提供显式作用域，把租户身份
带进非请求代码（如派发链）：`with tenant_context(tid): await dispatcher.dispatch(...)`。
它是为后续接线预留的**唯一**注入点；写这段时它还没有任何执行路径在用 ——
2026-10-27 起 `POST /api/dag/execute` 已用它把身份带进编排链，见下一小节。

**2026-10-06 更正一处我自己给轻了的估计**：原先写"补齐需动三处"，其中第 ① 处
（"派发漏斗里读 `current_tenant()` 并调 `TenantManager`"）听起来像加一个开关就行，
实测**不是** —— dashboard 的 DAG 执行路径上**根本没有租户身份**：

| 层 | 位置 | 实测 |
|---|---|---|
| 路由入口 | `py/maop/dashboard/routers/dag.py`（`execute_dag` 端点） | 该文件 `tenant` 出现次数 **0** |
| 服务层 | `py/maop/dashboard/services/execution_service.py::execute_dag` | 签名里没有租户参数，文件 `tenant` 出现次数 **0** |
| 步骤执行器 | 同文件 `_default_step_executor` → `dispatcher.dispatch(...)` | 拿不到租户身份 |
| 漏斗 | `Dispatcher.dispatch()` | 只能从 `current_tenant()` 取，而上面三层没人设过 |

所以在漏斗里加 `MAOP_TENANT_ENFORCE` 开关，做出来会是一个**开了也拦不住任何东西的空开关**
（没有身份可读 ⇒ 要么恒放行、要么恒拒绝）。真做需要四步 + 一个尚未定的策略：

1. `routers/dag.py` 从 `require_tenant_id(request)` 取身份并下传；
2. `execution_service.execute_dag()` 签名加租户参数并传给步骤执行器；
3. `_default_step_executor` 用 `tenant_context(tid)` 包住 `dispatch`；
4. 漏斗里调 `check_agent_access`（opt-in 开关、fail-closed）；
5. **待定策略**：开启状态下"没有租户身份"的派发算什么 —— 个人版 `maop run` 与 chat 回退
   都没有租户身份，判拒会把个人版打死，判放行则多租户下等于没门。这个选择需要产品决定。

因此本项**没有**随批 I 落代码：宁可留一个明确的未接线事实，也不要一个看起来已启用的假门禁。
其余两项（② 熔断器/LB 状态键加租户前缀、③ 数据路径按租户分域）仍是独立的更大改动。

### 2026-10-27：第 ①②③ 步已在 dashboard DAG 入口落地，④⑤ 仍未做

上表那四行"实测拿不到身份"现在**对 `POST /api/dag/execute` 不再成立**：

| 步 | 现状 |
|---|---|
| ① 路由取身份 | `routers/dag.py` 走 `core/tenant/context.py` 的唯一入口，**只读 `request.state`**（步骤 ① 原文写的是 `require_tenant_id`，即缺租户就 403 —— 那等于替第 ⑤ 步做了决定，会把个人版/认证关闭的 admin 一律打死，故改用软读 `tenant_id_from_request`） |
| ② 服务层签名 | `execution_service.execute_dag(*, nodes, edges, tenant_id="")`，keyword-only、默认空串，既有调用点零改动 |
| ③ 作用域覆盖 | `tenant_context(tenant_id)` 包住 `Engine.run(...)`，因此步骤执行器与 `Dispatcher.dispatch` 都读得到 `current_tenant()`。刻意**不**把 `tenant_id` 塞进模板 `context` 字典 —— 那会让一个叫 `tenant_id` 的 DAG 变量被静默覆盖 |
| ④ 漏斗里的 `check_agent_access` | **未做**。企业版 `TenantManager` 压根没有这个方法（它只有 `check_quota` / `get_usage` / CRUD），而 core 版那个读的是 `data/maop.db` 的 `tenants` 表，与仪表盘的 PG 注册表**不是同一个数据源**。照原计划接上，得到的是"按一个没人写的表来放行/拦截"的门 |
| ⑤ 无身份时的策略 | 本次入口采取**分档**而非全局开关：无身份 = 不管（个人版/认证关闭本来就没有租户边界）；有身份且登记表非空 = 未登记即拒、`suspended`/`terminated` 即拒；登记表为空 = 不管（否则打死所有没接租户库的部署）。2026-11-10 产品裁决：同一分档语义**同样适用于 `maop run` 与 chat 两条入口**（无身份 = 第一档放行；接线由 owner 做第 ①②③ 步工程活，策略本身不再待定） |

响应体随之多了 `tenant_id`（见 `docs/API_CHANGELOG.md`）。契约由
`py/tests/test_dag_tenant_attribution.py` 钉住，其中一条专门盯"G-07 越权口子不许重新打开"：
断言请求模型**结构上**带不了租户声明（加字段或改 `extra="allow"` 都会判红），
而不只是断言"当前传进去不生效"—— 后者是零射程的，因为 pydantic 默认丢弃 extras
时那条 mutation 本来就是惰性的。

### 2026-12-26：chat 与 `maop run` 入口补上租户生命周期门

> 口径更正：本节 2026-10-27 记载的「无身份 / 空登记表放行」是当时版本；后续
> `a57dec61` 已把企业 `TENANT_ISOLATION` 开启时的语义改为 **fail-closed**
> （空身份、空登记表、未登记、`suspended`/`terminated` 均拒绝），个人版 /
> 租户能力不可用仍放行。当前判定以 `tenant_service.execution_block_reason` 与
> [治理执行面矩阵](governance-enforcement-matrix.md) 为准。

本次只给两条此前没有接门的真实派发入口补 **租户生命周期门 + `tenant_context` 透传**：

- **Dashboard chat**：`POST /api/chat`（JSON 与 `stream=true`）和 `POST /api/chat/stream`
  在构造 ChatEngine / 读取记忆 / 调 LLM 之前调用 `execution_block_reason`；被拒返回
  HTTP 403。身份只从 `request.state.tenant_id` 经 `tenant_id_from_request` 读取，
  `ChatRequestBody` 不增加租户字段，请求体伪造不生效。
- **CLI `maop run`**：新增 `--tenant-id <id>` 显式输入，在 `MaopLoop` 构造 / run 前
  执行同一判定；被拒打印 `[BLOCK] tenant gate: ...` 并退出 1。放行时以
  `tenant_context(tenant_id)` 包住 loop 执行。operator 在 `spec.tenant` 非空时把
  它作为 `--tenant-id` 传给 `maop run`；为空保持旧命令形状。
- **边界**：本批只钉生命周期门；per-agent/model ACL 已于 2026-12-29 以默认关闭的 opt-in 补上（见下节）。仍不做资源配额、按租户隔离的负载均衡 / 路由评分 / 熔断器 / 数据文件，也不等于“所有端点 tenant isolation”。

### 2026-12-29：可选租户 agent/model ACL 接线

`MAOP_TENANT_ACL_ENFORCE=1`（默认 `0`）开启且企业版 `TENANT_ISOLATION` 可用时，中央
`Dispatcher` 在进入 driver 前按 `tenant_context()` 对应企业 Tenant 的
`metadata.allowed_agents` / `metadata.allowed_models` 做检查并写 `run.policy(gate=tenant_acl,
decision=deny)`；拒绝退出码 `126`。白名单缺省或空列表 = 不限制；非空白名单外的
agent/model 拒绝；空 tenant、tenant registry 不可用、未登记租户、非法策略值，以及
**非空 model 白名单但本次无法解析出非空 model** 都按 fail-closed 拒绝。`model` 取
`_effective_model.model_name`，否则 `config.model`；外部 CLI 自选模型若无法被 MAOP
解析，可能被拒绝，这是显式 opt-in 的保守语义，不代表能核验 CLI 自报模型。

策略存既有企业 Tenant 的 metadata（不新增表、不改 MAOS signed 文件），由管理员接口
`PUT /api/tenant/{tenant_id}/policy`（受 `require_admin` + `TENANT_ISOLATION` 守卫）设置：
`{"allowed_agents": ["kilo"], "allowed_models": ["m1"]}`；字段 `null`/缺省表示不改该字段，
空列表 `[]` 表示清除该维度限制。`run_with_scope_enforcement` 现在设置并恢复
`tenant_context`，所以 engine 的单委托 / DAG 路径也能被该中央门看到。

边界：不替代全端点 tenant isolation/RLS；配额、资源用量、按租户的 LB/路由/熔断器/
数据文件仍不在本批。个人版或 `TENANT_ISOLATION` 未启用时该开关不生效。回归见
`test_tenant_agent_model_acl.py`。

### 2026-12-29：可选租户调度配额（QuotaManager · dispatches）

`MAOP_TENANT_QUOTA_ENFORCE=1`（默认 `0`）开启且企业 `TENANT_ISOLATION` 可用时，
中央 `Dispatcher.dispatch` 会在所有前置门通过后、`_dispatch_impl` / driver 之前，
对当前 `tenant_context()` 调用既有 `billing_service.consume_quota(tenant_id,
resource="dispatches", amount=1)`。这是 `maop.enterprise.quota.QuotaManager` 的
**原子检查+计数**（单条条件 UPDATE），不是 `Tenant.quota.max_*` / core
`TenantManager.check_resource_quota` 的影子字段，也不读取 core 的另一套 SQLite。
`dispatches` 是独立资源，不复用 HTTP `QuotaMiddleware` 已扣的 `api_calls`，避免重复计数。

管理员在既有 `/api/quotas` 为租户设置 `resource="dispatches"`：`hard_limit=0` 或无配额
记录 = 不限制，但仍累计 `dispatches.used`；`period` 可用 `daily` / `total`；超过
`hard_limit` 返回退出码 `126` 的 DispatchResult 并写 `run.policy(gate=tenant_quota,
decision=deny)`，不进入 `_dispatch_impl`/driver、不计 agent 性能。没有 tenant context
或配额层异常按 fail-closed；个人版 / `TENANT_ISOLATION` 未启用或开关关闭时 no-op。
一次顶层 `dispatch()` 只 consume 一次；内部 failover 不重复扣 `dispatches`；driver 执行
失败不退款（与 HTTP 配额 middleware 的扣减口径一致）。配额用量在 `/api/quotas` 的
usage 查询可见，`/api/tenant/{id}/usage` 的 TenantUsage 不承载该计数。

边界：仍不做并发槽位、agent 数、存储等其它资源配额，不做按租户 LB/路由/熔断器/
数据文件，不替代全端点 tenant isolation/RLS，不改前端、不发布版本。回归见
`test_tenant_dispatch_quota.py`。

---

## 验证门（`plan.gates`）

Verify 阶段按 plan 里声明的 `gates` 列表逐条执行。内置门（`py/maop/maop_verify.py`
的 `GATE_REGISTRY`）：

| 门 | 看什么 | 说明 |
|---|---|---|
| `exit_code` | 退出码 | 默认门之一 |
| `output` | stdout 非空 | 默认门之一 |
| `content-safety` | stdout 正则 | 基础密钥/凭据泄漏检查 |
| `syntax-check` | stdout 正则 | 常见语法错误特征 |
| `lint` | stdout 正则 | `E###` / `F###` / `W###` 特征 |
| `dry-run` | plan 声明 + 执行结果信号 | 契约校验门，不是 dry-run 执行器；见 `MAOP_DRY_RUN_ENFORCE` |
| `schema` | `plan.expected_schema` | 结构化输出字段与类型 |
| `expected_files` | **磁盘**（`workdir` 下的产物） | 2026-10-05 新增，见下 |

### `expected_files`：唯一一个看磁盘的门

在此之前**没有任何门看过磁盘** —— 其余七个全部只看退出码与 stdout 正则，于是
「验证通过」的真实含义只是「进程退出 0 且打印了点什么」，agent 一个文件都没产出也算通过。

声明方式（**不声明就不跑**，对既有 plan 零行为变化）：

```json
{
  "gates": ["exit_code", "expected_files"],
  "expected_files": [
    "out/report.md",
    {"path": "out/data.json", "min_bytes": 1024},
    {"path": "out", "kind": "dir"}
  ]
}
```

- 相对路径按 `workdir` 解析；**必须落在 `workdir` 内**（`../`、绝对路径、符号链接逃逸
  一律判失败 —— 声明可能由 LLM 产出，放行等于让 plan 去探测宿主文件系统）。
- `min_bytes` 用来拦「写个空文件交差」；`kind` 取 `file`（默认）或 `dir`。
- 声明了却没给 `workdir`、或声明格式不合法，一律 fail-closed。

**注意**：内置的 plan/路由目前**不会自动声明** `expected_files`（各路由该产出什么文件是
产品决定）—— 要用它得在 plan 里显式写上，或由自定义 planner 产出。

---

## 派发权限门（`MAOP_PERMISSION_ENFORCE`）

门本身已经接在唯一漏斗 `Dispatcher.dispatch()` 上（`py/maop/core/security/dispatch_gate.py`），
CLI run / dashboard DAG / chat 流式回退三个入口共享同一次检查。默认 `1` 时门**生效**
（ADR-031 治理默认生效）；设 `0` 是逃生舱，回到旧的"门关闭=直接放行"行为。

**无匹配规则时的判定是 `allow` + `run.policy` 记账**（`py/maop/core/security/permission.py`
的 `check()` 末行兜底，默认 `default_decision="allow"`），所以默认开启**不会**把第一批派发
全拒——隐性放行在审计里可见（`implicit=True`）。规则用于**收紧**：显式 `deny` 拒绝，
显式 `ask` 建人工审批并按拒绝处理（退出码 126）。判定 fail-closed：deny / ask / 检查异常一律拒绝。

规则只有运营入口，没有 CLI —— dashboard API（需 admin/superadmin 角色，见
`py/maop/core/security/middleware/_auth.py` 的 `require_admin()`）：

```bash
curl -X POST http://<host>/api/permission/rules \
  -H "Authorization: Bearer <admin-jwt>" -H "Content-Type: application/json" \
  -d '{"agent":"claude","action":"code.generate","decision":"deny","reason":"禁止生成","priority":100}'
```

字段与语义（模型在 `py/maop/dashboard/routers/permission.py` 的 `RuleCreate`）：

| 字段 | 说明 |
|---|---|
| `agent` | agent 名，支持 `fnmatch` 通配（`*`、`?`、`[...]`） |
| `action` | **是派发时的 `routing_key`，不是 agent 名**；门取的是 `routing_key or "execute"`。要限制默认路径就写 `"execute"` 或 `*` |
| `decision` | `allow` / `deny` / `ask` |
| `priority` | 数值大的先匹配（SQL 按 `priority DESC` 排序后取第一条命中） |

落库位置：`get_db_path("permission")`。默认（`MAOP_DB_PER_MODULE=0`）时规则写在统一 SQLite 库的
`permission_rules` 表里；`=1` 时才按模块拆成独立库文件 —— 查规则前先确认自己在哪种模式。

企业版可在 `PermissionManager` 构造时把 `default_decision` 设为 `ask`/`deny`
（严格语义 opt-in）；个人版默认 `allow`。

确认规则真命中：

```bash
curl -H "Authorization: Bearer <admin-jwt>" \
  "http://<host>/api/permission/check?agent=claude&action=code.generate"
```

若还依赖 `pre_dispatch` 钩子做二次否决，确认钩子异常也是 fail-closed ——
门把"检查崩溃"等同于"拒绝"，不会放行。

---

> **注意**：`.env.example` 是环境变量示例的单一事实来源（single source of truth）。本文档是对其的补充和扩展说明。如发现变量不一致，请以 `.env.example` 和 `py/maop/config/settings.py` 为准并提交 issue。
>
> **相关文档**：[部署指南](./deployment.md) ｜ [用户指南](./user-guide.md) ｜ [故障排查](./troubleshooting.md)
