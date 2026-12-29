"""MAOP Settings - Pydantic Settings model for strong-typed configuration.

Loads from (高优先先赢):
  1. Environment variables (MAOP_ prefix)
  2. .env file in project root
  3. Field defaults declared in this module

注意：不存在 config/settings.yaml 这一层 —— 本模块只用 Pydantic Settings
的 env/.env 两个来源（历史上文档曾列过该 YAML 层，代码从未实现）。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings


def is_production() -> bool:
    """``MAOP_ENV=production`` 判定。

    config-drift 门禁要求 env 直读收敛进 settings 模块；中间件等调用方
    一律走这里，不再自行 ``os.environ.get("MAOP_ENV")``。
    """
    return os.environ.get("MAOP_ENV", "").strip().lower() == "production"


def trust_proxy_enabled() -> bool:
    """``MAOP_TRUST_PROXY=1`` 判定（信任 X-Forwarded-For 的开关）。

    同上：env 直读收敛点，调用方走这里以过 config-drift 棘轮。
    """
    return os.environ.get("MAOP_TRUST_PROXY", "0") == "1"


def a2a_gateway_enabled() -> bool:
    """``MAOP_A2A_GATEWAY=1`` 判定（阶段3 A2A 门户在 dashboard 生命周期内的开关）。

    默认关：门户的 HTTP 传输层会对外监听，是否打开是**部署决策**，不该由
    升级默认值替运维做。env 直读收敛点，见 config-drift 门禁口径。
    """
    return os.environ.get("MAOP_A2A_GATEWAY", "0") == "1"


def default_agent() -> str:
    """``MAOP_DEFAULT_AGENT``：routing 未命中时的兜底 agent 名（可空）.

    空串 = 未显式配置，由 ``maop_plan`` 按「codex 优先（若在册）→ 首个
    enabled 且 cli 非空的 agent」解析（避免用户环境无 codex 时首轮 dispatch
    打到一个不存在的 agent，白耗 turn 再靠 failover 兜回）。
    config-drift 收敛点（原先读点在 ``maop_plan.py`` 模块级，已收敛至此）。
    """
    return os.environ.get("MAOP_DEFAULT_AGENT", "").strip()


def marketplace_verify_key_path() -> str:
    """``MAOP_MARKETPLACE_VERIFY_KEY``：Marketplace 包签名校验公钥（PEM 路径）.

    非空时 marketplace 安装路径对带 ``signature_hex`` 的目录条目做 Ed25519
    验签（见 ``core/marketplace/signing.py``，M-X1）；空串 = 未配置（不验签，
    信任模型维持 checksum + trusted 现状）。config-drift 收敛点，调用方走这里。
    """
    return os.environ.get("MAOP_MARKETPLACE_VERIFY_KEY", "").strip()


def marketplace_key_server_url() -> str:
    """``MAOP_MARKETPLACE_KEY_SERVER_URL``：验签公钥 HTTPS 拉取端点（D2③，M-X1 M1）.

    企业 distribution server 的 PEM 端点；仅当同时配置了
    ``MAOP_MARKETPLACE_VERIFY_KEY_FP``（期望指纹钉扎）时通道才启用——
    未钉指纹的拉取通道是 bootstrap 信任漏洞，fail-closed 拒绝。
    """
    return os.environ.get("MAOP_MARKETPLACE_KEY_SERVER_URL", "").strip()


def marketplace_verify_key_fp() -> str:
    """``MAOP_MARKETPLACE_VERIFY_KEY_FP``：HTTPS 拉取公钥的期望指纹（SHA-256）.

    对行尾归一化（``\\r\\n`` → ``\\n``）后的 PEM 字节做 SHA-256 的十六进制
    小写摘要；与拉取结果不符即拒绝该钥（见 ``core/marketplace/key_resolve.py``）。
    """
    return os.environ.get("MAOP_MARKETPLACE_VERIFY_KEY_FP", "").strip()


def orchestration_backend() -> str:
    """``MAOP_ORCHESTRATION_BACKEND``：workflow 执行后端选择（M-X2 E2-a）.

    空串（默认）= legacy 路径（``maop_plan.execute_workflow`` 纯规划语义，
    行为与 M-X2 接线前逐字节一致）；``"temporal"`` = workflow 经
    ``orchestration.wiring.run_workflow`` 提交 Temporal 适配器（E1-a：
    flag 关闭时零行为变化，供给就绪后打开 flag 即用）。其他值在调用方
    显式拒绝（诚实报错，不静默回退）。config-drift 收敛点，调用方走这里。
    """
    return os.environ.get("MAOP_ORCHESTRATION_BACKEND", "").strip().lower()


def _default_auth_enabled() -> bool:
    """默认认证策略（High 安全修复：secure-by-default）。

    旧行为：仅 MAOP_ENV == "production" 时默认启用 —— staging/QA/demo、
    或运维拼错/忘记设置 MAOP_ENV 时认证完全禁用（CVSS 8.6）。

    新行为：只有显式声明为本地开发环境（dev/development/local/test）时
    才默认禁用认证；其他任何值（含未设置、staging、qa、demo、拼写错误）
    一律按生产标准默认启用。显式设置 MAOP_AUTH=0 仍可禁用
    （会触发 server.py 中的安全告警）。
    """
    env = os.environ.get("MAOP_ENV", "").strip().lower()
    return env not in ("dev", "development", "local", "test")


# Dashboard 本地开发兜底 CORS origin。
# 当 MAOP_CORS_ORIGINS 环境变量未显式设置时，dashboard 的 setup_cors() 会在
# settings.cors_origin_list() 基础上追加这些 origin（保持历史行为：本地前端
# 开发服务器默认监听 8080）。生产环境应显式设置 MAOP_CORS_ORIGINS。
CORS_DEV_EXTRA_ORIGINS: tuple[str, ...] = ("http://localhost:8080",)


class MAOPSettings(BaseSettings):
    """MAOP framework configuration with strong typing and validation."""

    # ── Core ───────────────────────────────────────────────────────
    project_name: str = Field(default="MAOP", description="Project name")
    root_dir: str = Field(default="", description="Project root directory (auto-detected if empty)")
    debug: bool = Field(default=False, description="Enable debug mode")
    log_level: str = Field(default="INFO", description="Logging level")
    edition: str = Field(
        default="personal",
        description="Edition profile: 'personal' (lightweight, single-user) or 'enterprise' (multi-user, RBAC, audit)",
    )

    # ── Dashboard ─────────────────────────────────────────────────
    dash_host: str = Field(default="127.0.0.1", description="Dashboard listen host")
    dash_port: int = Field(default=9079, description="Dashboard listen port", ge=1, le=65535)
    dash_workers: int = Field(default=1, description="Uvicorn worker count", ge=1)

    # ── Timeouts (P3-B-04: centralized timeout configuration) ──────
    subprocess_timeout_s: int = Field(default=10, description="Subprocess call timeout (seconds)", ge=1)
    http_timeout_s: int = Field(default=30, description="HTTP request timeout (seconds)", ge=1)
    upgrade_timeout_s: int = Field(default=120, description="Upgrade operation timeout (seconds)", ge=1)
    task_wait_timeout_s: int = Field(default=300, description="Task wait timeout (seconds)", ge=1)

    # ── TLS ───────────────────────────────────────────────────────
    # 支持 MAOP_TLS_CERT / MAOP_TLS_KEY（短名，.env.example 与 docker 使用）
    # 和 MAOP_TLS_CERT_FILE / MAOP_TLS_KEY_FILE（长名，pydantic 默认映射）
    # 两种环境变量；AliasChoices 按声明顺序匹配，先短名再长名。
    tls_enabled: bool = Field(default=False, description="Enable TLS/HTTPS")
    tls_cert_file: str = Field(
        default="",
        description="Path to TLS certificate PEM (env: MAOP_TLS_CERT or MAOP_TLS_CERT_FILE)",
        validation_alias=AliasChoices("MAOP_TLS_CERT", "MAOP_TLS_CERT_FILE"),
    )
    tls_key_file: str = Field(
        default="",
        description="Path to TLS private key PEM (env: MAOP_TLS_KEY or MAOP_TLS_KEY_FILE)",
        validation_alias=AliasChoices("MAOP_TLS_KEY", "MAOP_TLS_KEY_FILE"),
    )
    tls_min_version: str = Field(default="TLSv1_2", description="Minimum TLS version")

    # ── Auth ──────────────────────────────────────────────────────
    # 支持 MAOP_AUTH_ENABLED（规范名）和 MAOP_AUTH（向后兼容，.env.example 使用）
    # 两个环境变量；AliasChoices 按声明顺序匹配，先 MAOP_AUTH_ENABLED 再 MAOP_AUTH。
    # default_factory 保留生产环境默认启用的历史行为（见 _default_auth_enabled）。
    auth_enabled: bool = Field(
        default_factory=_default_auth_enabled,
        description="Enable API auth middleware (env: MAOP_AUTH_ENABLED or MAOP_AUTH)",
        validation_alias=AliasChoices("MAOP_AUTH_ENABLED", "MAOP_AUTH"),
    )
    auth_db_path: str = Field(default="", description="Auth database path (default: data/auth.db)")

    # ── Rate Limit ────────────────────────────────────────────────
    rate_limit_enabled: bool = Field(default=True, description="Enable rate limiting")
    rate_limit_rps: float = Field(default=30.0, description="Requests per second", gt=0)
    rate_limit_burst: int = Field(default=60, description="Max burst size", gt=0)

    # ── 主动监督 / 辩论（2026-11-10 接线审计）────────────────────────
    # 这两项此前是"能力建好了、但**只能改 Python 代码**才能打开"：
    #   · Supervisor：全仓无任何 settings/env 开关，唯一开启途径是
    #     `Supervisor(...)` + `set_supervisor(...)` 写进代码
    #   · DebateDispatcher：只有 EvolutionLoop 的构造参数，无 env 开关，
    #     且全仓没有一处传它
    # 结果是 /api/supervisor/* 与 /api/debate/* 恒 404、patrol 循环永不启动。
    #
    # 默认**一律关**（这是刻意的，不是遗漏）：
    #   · Supervisor 会真的 replace / terminate agent —— 破坏性动作不能靠默认值
    #     替既有部署决定；
    #   · Debate 是 N 个 agent × 轮数的**成本乘数**。
    # 开关的作用是把"不可达"变成"可显式开启"。
    #
    # 字段名与派生出的环境变量名一一对应（env_prefix=MAOP_），
    # 这也是 test_env_example_drift 要求的形态：不要字段名与别名并存，
    # 否则会派生出两个名字、其中一个是假的。
    supervisor_enabled: bool = Field(
        default=False,
        description="Enable proactive Supervisor (patrol loop). env: MAOP_SUPERVISOR_ENABLED",
    )
    #: 破坏性动作（replace / terminate / upgrade / degrade）的第二道闸。
    #: supervisor_enabled=1 且本项=0 时，patrol 只跑 warn —— 把"能力可达"与
    #: "破坏性已授权"分成两件事。
    supervisor_actions_armed: bool = Field(
        default=False,
        description="Arm destructive supervisor actions. env: MAOP_SUPERVISOR_ACTIONS_ARMED",
    )
    debate_enabled: bool = Field(
        default=False,
        description="Enable multi-agent DebateDispatcher. env: MAOP_DEBATE_ENABLED",
    )

    # ── Observability ─────────────────────────────────────────────
    # HTTP 指标中间件开关，环境变量为 MAOP_HTTP_METRICS（True=启用）。
    #
    # 字段名刻意**不带 _enabled 后缀**：本仓两道门禁合起来要求"字段派生出的环境
    # 变量名"必须恰好等于对外承诺的名字——
    #   ① config-drift 棘轮要求 env 读取收敛到本模块（不能在中间件栈里直读）；
    #   ② test_env_example_drift 会为**每个**字段无条件派生 MAOP_<字段名大写>，
    #      并额外收集 AliasChoices 里写的名字。所以用 http_metrics_enabled + 别名
    #      MAOP_HTTP_METRICS 会同时被扫出**两个**变量名（MAOP_HTTP_METRICS_ENABLED
    #      与 MAOP_HTTP_METRICS），要求两个都写进 .env.example，而其中派生名其实
    #      并不被读取——那会变成文档撒谎。
    #      ⇒ 让字段名与承诺名对齐（http_metrics → MAOP_HTTP_METRICS），一个变量、
    #      一行文档、无别名。2026-11-10 实测踩过上述两个名字的形态。
    http_metrics: bool = Field(
        default=True,
        description="Enable HTTP metrics middleware (env: MAOP_HTTP_METRICS)",
    )

    # ── CORS ──────────────────────────────────────────────────────
    cors_origins: str = Field(
        default="http://localhost:9079,http://127.0.0.1:9079",
        description="Comma-separated allowed CORS origins",
    )

    # ── External service URLs ──────────────────────────────────────
    # Single source of truth for default PostgreSQL / Redis connection URLs.
    # Previously hard-coded in core/backends/db_utils.py,
    # core/vector/pg_backend.py (PG) and worker/distributed_worker.py,
    # cli.py (Redis).  Override via MAOP_DATABASE_URL / MAOP_REDIS_URL.
    database_url: str = Field(
        default="postgresql+psycopg2://localhost:5432/maop",
        description="Default PostgreSQL SQLAlchemy URL (override in production)",
    )
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        description="Default Redis connection URL (override in production)",
    )

    # ── Data ──────────────────────────────────────────────────────
    data_dir: str = Field(default="", description="Data directory (default: root_dir/data)")
    db_path: str = Field(default="", description="Main DB path (default: data_dir/maop.db)")
    memory_db_path: str = Field(default="", description="Memory DB path (default: data_dir/memory.db)")

    # ── Memory ────────────────────────────────────────────────────
    memory_prune_ttl_days: int = Field(default=90, description="Memory entry TTL for pruning", gt=0)
    memory_prune_on_startup: bool = Field(default=False, description="Run prune on startup")

    # ── Circuit Breaker ───────────────────────────────────────────
    cb_failure_threshold: int = Field(default=5, description="Failures before opening breaker", gt=0)
    cb_recovery_timeout_s: float = Field(default=30.0, description="Recovery timeout in seconds", gt=0)

    # ── Budget / Cost ─────────────────────────────────────────────
    # 成本预算限额与告警阈值（单位：USD）。默认 0 = 无限额（本地工具不强制预算）。
    # 通过 MAOP_BUDGET_DAILY_LIMIT_USD / MAOP_BUDGET_MONTHLY_LIMIT_USD /
    # MAOP_BUDGET_ALERT_THRESHOLD 环境变量覆盖，或在 Dashboard「成本追踪」页配置。
    budget_daily_limit_usd: float = Field(default=0.0, description="Daily cost budget limit (USD, 0=unlimited)", ge=0)
    budget_monthly_limit_usd: float = Field(default=0.0, description="Monthly cost budget limit (USD, 0=unlimited)", ge=0)
    budget_alert_threshold: float = Field(default=0.8, description="Budget alert threshold as fraction of limit", ge=0, le=1)
    # Starter safety caps (not cost-based): configurable, 0 disables the dimension.
    budget_daily_call_limit: int = Field(default=500, description="Daily external-agent dispatch call limit; starter default 500, 0=unlimited", ge=0)
    budget_daily_wall_seconds: float = Field(default=14400.0, description="Daily cumulative dispatch wall-clock limit in seconds; starter default 4h, 0=unlimited", ge=0)
    budget_unpriced_policy: str = Field(
        default="deny", pattern="^(allow|deny)$",
        description="When a USD budget is set: deny (default) or allow agents whose model has no registered price",
    )
    budget_fail_closed: bool = Field(
        default=False,
        description="If the budget check itself raises, reject dispatch instead of allowing with a policy event",
    )

    # ── Maintenance ──────────────────────────────────────────
    # run_events 只增表的自动 prune 间隔（秒）。默认 86400（每日）。
    run_events_prune_interval_s: float = Field(default=86400.0, description="Seconds between run_events prune runs", ge=1)
    # 未计价适配器的兜底单价（USD/次）。默认 0 = 不计价（保持既有记账行为）。
    # 背景：config/models.yaml 只给少数模型登记了单价，多数外部 CLI 适配器用
    # auto/native/built-in/n/a 或未登记模型，实际调用记 $0 —— 预算门因此永不触发。
    # 设成 >0 后，未计价调用按每次固定金额计入预算；未计价调用次数始终单独记账可见。
    unpriced_call_cost_usd: float = Field(
        default=0.0,
        description="Fallback price per call for adapters whose model has no registered price (USD, 0=not priced)",
        ge=0,
    )

    # ── Personal Cost Cap (P1-1: 个人版成本兜底护栏) ──────────────────
    # 全局累计 LLM 花费阈值（USD）。达到此阈值时触发熔断。
    # 0 = 不限（向后兼容，本地工具默认不强制）。
    # 通过 MAOP_PERSONAL_COST_CAP 环境变量设置。
    personal_cost_cap: float = Field(
        default=0.0,
        description="Personal edition global cumulative cost cap (USD, 0=unlimited). "
                    "When total LLM spend reaches this threshold, circuit breaker triggers.",
        ge=0,
    )
    # 硬熔断开关。False=软熔断（默认），True=硬熔断。
    # 软熔断：达到阈值 → 告警（日志）+ 拒绝新 LLM 调用，运行中任务允许跑完。
    # 硬熔断：达到阈值 → 告警 + 中断运行中任务。
    # 通过 MAOP_PERSONAL_COST_HARD=1 启用。
    personal_cost_hard: bool = Field(
        default=False,
        description="Hard circuit breaker: interrupt running tasks when cap reached. "
                    "Default False = soft breaker (reject new calls, let running finish).",
    )

    # ── Worker Pool ───────────────────────────────────────────────
    worker_count: int = Field(default=4, description="Worker pool size", ge=1, le=64)

    # ── Dispatcher ────────────────────────────────────────────────
    dispatch_concurrency: int = Field(default=10, description="Max concurrent dispatches", ge=1, le=100)
    dispatch_retry_max: int = Field(default=3, description="Max retry attempts for dispatch", ge=0, le=10)
    dispatch_retry_base_ms: int = Field(default=500, description="Base retry delay in ms", ge=100)

    # ── Security / Auth ───────────────────────────────────────────
    jwt_secret: str = Field(
        default="",
        description="JWT signing secret. DEPRECATED — use MAOP_JWT_SECRET env var "
                    "or load_jwt_secret() instead. If set, must be >=32 chars.",
    )
    admin_password: str = Field(default="", description="Initial admin password (auto-generated if empty)")
    api_key: str = Field(default="", description="API key for external services")
    # CLI 治理命令（maop delegate）使用的 dashboard 地址；留空 = 默认回环 9079。
    # 收敛在 settings 里而不是 CLI 直读环境变量——config-drift 棘轮对直读
    # 逐行计数（不剥注释），新增直读会被判红（2026-12-06 实测）。
    dashboard_url: str = Field(
        default="", description="MAOP dashboard base URL for the delegate CLI"
    )
    key_file: str = Field(default="", description="Path to API key file")
    # T2.1 (2026-10-11): dry-run 预演进行中的进程内标记。由 Dispatcher 在
    # plan 声明 dry-run 时对 driver 子进程设置（MAOP_DRY_RUN=1，见
    # core/security/dispatch_gate 同款 env 通道），doc-pipeline 适配器据此
    # 自动进入预演（orch.plan() 纯解析、零副作用、打印 MAOP_DRY_RUN_MARKER
    # 哨兵行）。非运维开关（计划侧开关是 MAOP_DRY_RUN_ENFORCE，maop_plan）。
    dry_run: bool = Field(
        default=False,
        description="Current process executes a dry run (env: MAOP_DRY_RUN). "
                    "Set by Dispatch on driver subprocesses; consumed by "
                    "executors (doc-pipeline adapter env auto-detect).",
    )
    # M2.2 B2 (2026-10-13): 多模态记忆空间（multimodal_entries）的后端选择。
    # 空 = 跟随 MAOP_DB_BACKEND / MAOP_VECTOR_BACKEND（默认 sqlite）；
    # sqlite = 强制 SQLite；pg / postgresql = 强制 PG（pgvector >=0.5.0）。
    # 之所以走 settings 字段而不是直接读环境：config-drift 门禁只允许
    # 通过 settings 读 env（见 scripts/check_config_drift.py）。
    multimodal_backend: str = Field(
        default="",
        description="Multimodal memory space backend override "
                    "(env: MAOP_MULTIMODAL_BACKEND; empty = follow "
                    "MAOP_DB_BACKEND/MAOP_VECTOR_BACKEND)",
    )
    # M2.2 B2 收尾 (2026-10-14)：多模态嵌入 provider 与上传自动索引。
    # 同样走 settings（config-drift 门禁只允许经 settings 读 env）。
    multimodal_provider: str = Field(
        default="",
        description="Multimodal embedding provider (env: MAOP_MULTIMODAL_PROVIDER; "
                    "empty = auto: real CLIP when the [multimodal] extra and the "
                    "model weights are available, else the deterministic hash "
                    "fallback; 'clip' = force CLIP and fail loudly; 'hash' = force "
                    "the fallback)",
    )
    multimodal_auto_index: str = Field(
        default="",
        description="Auto-index chat image uploads into the multimodal space "
                    "(env: MAOP_MULTIMODAL_AUTO_INDEX; empty = auto: on only when "
                    "the resolved provider is semantic; '1' = force on; '0' = force off)",
    )
    # M2.2 B2 PR-4 (T1.6): 多模态摄入队列模式与跨进程配置。
    multimodal_ingest_mode: str = Field(
        default="",
        description="Multimodal ingest queue mode (env: MAOP_MULTIMODAL_INGEST_MODE; "
                    "empty = inprocess; 'crossprocess' = use MessageQueue transport)",
    )
    multimodal_ingest_topic: str = Field(
        default="",
        description="Crossprocess ingest queue topic name "
                    "(env: MAOP_MULTIMODAL_INGEST_TOPIC; empty = multimodal_ingest)",
    )
    multimodal_ingest_consumer_group: str = Field(
        default="",
        description="Crossprocess ingest queue consumer group "
                    "(env: MAOP_MULTIMODAL_INGEST_CONSUMER_GROUP; empty = multimodal_ingest_worker)",
    )
    # Multi-worker deployments set this to 0 (server.py main() does it
    # automatically when workers>1). The multimodal ingest queue is per-process,
    # so with N workers each would load its own CLIP copy and writes would
    # serialise on the shared store — auto-index therefore steps aside (loudly,
    # not silently) unless explicitly forced on.
    background_tasks: bool = Field(
        default=True,
        description="Whether this process runs background work "
                    "(env: MAOP_BACKGROUND_TASKS; 0 in multi-worker mode)",
    )
    # 多模态启动预热（2026-12-12 dogfood 发现导入死锁后改为显式 opt-in）。
    # 默认 0 = 不预热：首张图片上传时 inline 加载 CLIP（慢但不影响其它请求面）。
    # 置 1 时启动后起 daemon 线程预热 —— ⚠️ 已实证该线程的 sklearn/pandas/pyarrow
    # 导入链会与首次 engine 派发的模块导入形成 per-module 死锁，把全部派发卡死
    # （症状：所有 /api/engine/* 整 timeout、无线程活动、无子进程；关掉本开关后
    # 同机同任务 5.4s 成功）。子进程预热方案落地前请保持默认关闭。
    multimodal_warmup: bool = Field(
        default=False,
        description="Preload the multimodal provider at startup (env: MAOP_MULTIMODAL_WARMUP). "
                    "Default off: startup warm-up can import-deadlock the dispatch path.",
    )
    # 委托账本 stale dispatched 收敛（2026-12-15）。执行器死亡后委托会永远停在
    # dispatched 并占用 idempotency_key；启动对账兜住「进程重启」，周期清扫用
    # updated + timeout + grace 推算兜住「进程活着但协程被杀」。
    delegation_sweep_interval_s: int = Field(
        default=60,
        ge=5,
        description="Interval for sweeping stale dispatched delegations "
                    "(env: MAOP_DELEGATION_SWEEP_INTERVAL_S; default 60s).",
    )
    delegation_sweep_grace_s: int = Field(
        default=60,
        ge=0,
        description="Grace added to the per-delegation timeout before a dispatched "
                    "row counts as stale (env: MAOP_DELEGATION_SWEEP_GRACE_S).",
    )
    # 派发权限门（见 py/maop/core/security/dispatch_gate.py）。默认 True = 门默认生效：
    # 显式 deny 规则、ask 人工审批、pre_dispatch 钩子否决**默认全部有效**。
    # ⚠️ 语义变更（ADR-031，2026-12-01）：无匹配规则时**默认放行并记账**（implicit allow），
    #    不再是"默认 ask → 派发被拒"。原"默认关"的原因是 ask 默认值会把开箱即用的
    #    全部派发拒掉；现在把"能不能派发"交回 agent 解析层（未注册/未安装 → not found），
    #    权限门只管"允许做什么动作"。
    #    逃生舱：MAOP_PERMISSION_ENFORCE=0 → 回到旧的"门关闭=直接放行"行为。
    permission_enforce: bool = Field(
        default=True,
        description="Enforce PermissionManager rules + pre_dispatch hook on every dispatch "
                    "(env: MAOP_PERMISSION_ENFORCE). Default on; unmatched rule = allow+audit. "
                    "Set 0 to restore the legacy bypass behaviour.",
    )

    # 派发环境严格模式（ADR-031）。默认 0 = 子进程继承完整环境（既有行为）。
    # 置 1 时，子进程环境按允许清单裁剪（见 py/maop/delegate/env_policy.py）。
    # ⚠️ 开启前请确认适配器的凭据来自 HOME 下配置或 agents.yaml 的 env 声明，
    #    否则外部 CLI 会因为拿不到 API key 而启动失败。
    env_strict: bool = Field(
        default=False,
        description="Strict env allowlist for dispatched subprocesses (env: MAOP_ENV_STRICT). "
                    "Default off = inherit full environment.",
    )

    # 旧 DAG / bridge 入口的 scopes 严格模式（2026-12-27 引入，2026-12-28 默认翻 1）。
    # 省略 scopes 直接 400；显式设 0 才恢复旧兼容路径（记 legacy_unscoped 后执行）。
    # 只收紧“是否必须声明 scopes”，不改变 scopes 本身仍是准入声明的语义。
    legacy_scopes_required: bool = Field(
        default=True,
        description="Require explicit scopes on legacy /api/dag/execute and "
                    "/api/bridge/call requests (env: MAOP_LEGACY_SCOPES_REQUIRED). "
                    "Default on rejects omitted scopes with 400; set 0 to restore "
                    "the legacy compatibility path after observing warning/scorecard.",
    )

    # 委托 / DAG 对象级可见性（2026-12-29）。默认 0 = 现有租户内全可见；
    # 设为 1 时非管理员只读 requested_by=认证 actor 的记录，admin/superadmin 全量。
    governance_owner_only: bool = Field(
        default=False,
        description="Restrict delegation/DAG reads to requested_by == authenticated actor for "
                    "non-admin governance roles (env: MAOP_GOVERNANCE_OWNER_ONLY). "
                    "Default off preserves tenant-wide visibility; admin/superadmin see all.",
    )

    # 租户级 agent/model ACL（2026-12-29）。默认 0 = 不检查；设 1 且企业租户隔离启用时，
    # Dispatcher 在 driver 前按 current_tenant() 的 metadata.allowed_agents/allowed_models 拦截。
    tenant_acl_enforce: bool = Field(
        default=False,
        description="Enforce per-tenant agent/model allowlists from Tenant.metadata "
                    "(env: MAOP_TENANT_ACL_ENFORCE). Default off. Empty/missing list = unrestricted; "
                    "empty tenant or unresolved model with a non-empty model list is denied.",
    )

    # 租户调度配额（2026-12-29）。默认 0 = 不检查；设 1 且企业租户隔离开启时，
    # Dispatcher 在 driver 前用现有 QuotaManager 的 dispatches 资源 consume（原子检查+计数）。
    tenant_quota_enforce: bool = Field(
        default=False,
        description="Enforce per-tenant dispatch quota via existing QuotaManager resource "
                    "'dispatches' (env: MAOP_TENANT_QUOTA_ENFORCE). Default off; no quota row means "
                    "unlimited but still counts usage; failures fail closed when enabled.",
    )

    # 自研 LLM 子 agent 开关（ADR-031）。默认 0 = 停用 MAOP 自带的 LLM 子 agent 执行路径，
    # 委派一律交给外部 CLI agent。设 1 可临时恢复（该路径已标记废弃）。
    subagent_llm: bool = Field(
        default=False,
        description="Enable MAOP's own LLM sub-agent execution path (DEPRECATED per ADR-031). "
                    "Default off; delegate to external CLI agents instead.",
    )

    # ── Logging ───────────────────────────────────────────────────
    json_log_file: str = Field(default="", description="Path to JSON log file (default: stdout)")

    # ── External Services ─────────────────────────────────────────
    doc_pipeline_root: str = Field(default="", description="Path to doc-pipeline project")

    # ── Monitoring ────────────────────────────────────────────────
    metrics_enabled: bool = Field(default=True, description="Enable Prometheus metrics")
    metrics_path: str = Field(default="/api/metrics", description="Metrics endpoint path")
    json_log: bool = Field(default=False, description="Enable JSON structured logging")

    model_config = {
        "env_prefix": "MAOP_",
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
        "extra": "ignore",
    }

    @field_validator("jwt_secret")
    @classmethod
    def _validate_jwt_secret_field(cls, v: str) -> str:
        """Validate jwt_secret strength if explicitly set.

        P0-6 fix: an empty value is allowed (the runtime falls back to
        load_jwt_secret()), but a non-empty value must be at least 32
        characters to prevent trivially-guessable signing secrets.

        P2-3 fix: 委托给 ``auth._validate_jwt_secret_strength`` 进行完整校验
        （长度 + 已知弱密钥黑名单），与 ``load_jwt_secret()`` 的校验逻辑保持
        一致，避免 settings 层与 auth 层校验标准分裂。

        注意：``_validate_jwt_secret_strength`` 在不合法时抛 ``RuntimeError``，
        但 Pydantic field_validator 只捕获 ``ValueError``/``AssertionError``。
        因此这里捕获 RuntimeError 并转为 ValueError，使 Pydantic 能将其转为
        ``ValidationError``（来源：经验文档
        2026-09-13-pydantic-v2-field-validator-runtimeerror-not-caught）。
        """
        if v == "":
            return v  # 空允许，实际走 load_jwt_secret()
        from maop.core.security.auth import _validate_jwt_secret_strength
        try:
            _validate_jwt_secret_strength(v, "MAOPSettings.jwt_secret")
        except RuntimeError as exc:
            raise ValueError(str(exc)) from exc
        return v

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = v.upper()
        if upper not in valid:
            raise ValueError(f"log_level must be one of {valid}, got {v}")
        return upper

    @field_validator("edition")
    @classmethod
    def validate_edition(cls, v: str) -> str:
        valid = {"personal", "enterprise"}
        lower = v.lower()
        if lower not in valid:
            raise ValueError(f"edition must be one of {valid}, got {v}")
        return lower

    @field_validator("tls_min_version")
    @classmethod
    def validate_tls_version(cls, v: str) -> str:
        valid = {"TLSv1_2", "TLSv1_3"}
        if v not in valid:
            raise ValueError(f"tls_min_version must be one of {valid} (TLSv1/TLSv1_1 are insecure and rejected), got {v}")
        return v

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, v: str) -> str:
        """B24: 生产环境校验 database_url 不为默认无认证值。"""
        env = os.environ.get("MAOP_ENV", "").strip().lower()
        if env == "production" and v == "postgresql+psycopg2://localhost:5432/maop":
            # R10 fix: 使用 ValueError 而非 RuntimeError，Pydantic field_validator
            # 能正确捕获 ValueError 并转为 ValidationError，RuntimeError 会绕过
            # Pydantic 的校验错误处理机制。
            raise ValueError(
                "database_url is set to the default value in production. "
                "Set MAOP_DATABASE_URL to a connection string with authentication."
            )
        return v

    @field_validator("redis_url")
    @classmethod
    def _validate_redis_url(cls, v: str) -> str:
        """B24: 生产环境校验 redis_url 不为默认无认证值。"""
        env = os.environ.get("MAOP_ENV", "").strip().lower()
        if env == "production" and v == "redis://localhost:6379/0":
            # R10 fix: 同上，使用 ValueError 替代 RuntimeError。
            raise ValueError(
                "redis_url is set to the default value in production. "
                "Set MAOP_REDIS_URL to a connection string with authentication."
            )
        return v

    def resolved_root_dir(self) -> Path:
        """Get resolved root directory.

        Uses the shared home resolver so a wheel install writes into
        ``~/.maop`` instead of ``site-packages``.
        """
        if self.root_dir:
            return Path(self.root_dir).expanduser().resolve()
        from maop.config.home import resolve_maop_root

        return resolve_maop_root()

    def resolved_data_dir(self) -> Path:
        """Get resolved data directory."""
        if self.data_dir:
            return Path(self.data_dir).resolve()
        return self.resolved_root_dir() / "data"

    def resolved_db_path(self) -> Path:
        """Get resolved main DB path."""
        if self.db_path:
            return Path(self.db_path).resolve()
        return self.resolved_data_dir() / "maop.db"

    def resolved_memory_db_path(self) -> Path:
        """Get resolved memory DB path."""
        if self.memory_db_path:
            return Path(self.memory_db_path).resolve()
        return self.resolved_db_path()  # Unified: same as main DB (ADR-011)

    def resolved_auth_db_path(self) -> Path:
        """Get resolved auth DB path."""
        if self.auth_db_path:
            return Path(self.auth_db_path).resolve()
        return self.resolved_data_dir() / "auth.db"

    def cors_origin_list(self) -> list[str]:
        """Parse CORS origins into a list."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_enterprise(self) -> bool:
        """Check if running in enterprise edition."""
        return self.edition == "enterprise"

    @property
    def is_personal(self) -> bool:
        """Check if running in personal edition."""
        return self.edition == "personal"

    def edition_features(self) -> dict[str, bool]:
        """Return feature flags based on edition.

        Delegates to ``config.edition.all_features()`` — the single source
        of truth.  Kept on settings for backward compatibility.
        """
        from maop.config.edition import all_features
        return all_features()

    def edition_defaults(self) -> dict[str, str]:
        """Return default env var values for the current edition.

        Delegates to ``config.edition.backend_defaults()`` and maps
        to MAOP_*_BACKEND env var keys.
        """
        from maop.config.edition import FeatureFlag, backend_defaults, has_feature
        defaults = backend_defaults()
        result = {f"MAOP_{k.upper()}_BACKEND": v for k, v in defaults.items()}
        if has_feature(FeatureFlag.AUTH_AUTO):
            result["MAOP_AUTH"] = "1"
        if has_feature(FeatureFlag.TLS_AUTO):
            result["MAOP_TLS"] = "1"
        return result

    def to_env_dict(self) -> dict[str, str]:
        """Export settings as environment variable dict (MAOP_ prefix)."""
        result = {}
        for field_name in self.__class__.model_fields:
            value = getattr(self, field_name)
            env_key = f"MAOP_{field_name.upper()}"
            if isinstance(value, bool):
                result[env_key] = "1" if value else "0"
            elif isinstance(value, (int, float)):
                result[env_key] = str(value)
            elif isinstance(value, str):
                result[env_key] = value
        return result


# ── Singleton ─────────────────────────────────────────────────────

_settings: MAOPSettings | None = None
# M-10: 保护单例创建的锁，避免多线程并发时创建多个实例
_settings_lock = threading.Lock()


def get_settings() -> MAOPSettings:
    """Get or create the global settings singleton.

    M-10 fix: 使用 threading.Lock + 双检锁保护单例创建，
    避免多线程并发调用时创建多个 MAOPSettings 实例。

    L-2 fix: 创建后检查 jwt_secret 是否为空且环境变量未设置，
    若是则发出安全警告（不阻止启动，运行时会走 load_jwt_secret() 兜底）。
    """
    global _settings
    if _settings is None:
        with _settings_lock:
            # 双检锁：持锁后再次检查，防止等待期间已被其他线程初始化
            if _settings is None:
                _settings = MAOPSettings()
                # L-2 fix: jwt_secret 空值安全告警
                _warn_empty_jwt_secret(_settings)
    return _settings


def _warn_empty_jwt_secret(settings: MAOPSettings) -> None:
    """L-2 fix: 若 jwt_secret 为空且 MAOP_JWT_SECRET 环境变量未设置，发出警告。

    空值在运行时会走 load_jwt_secret() 兜底，但若兜底也失败则 JWT 签名
    将使用空密钥，存在安全风险。此处仅告警不阻止启动。
    """
    if settings.jwt_secret == "" and not os.environ.get("MAOP_JWT_SECRET"):
        import logging as _logging
        _logger = _logging.getLogger(__name__)
        _logger.warning(
            "[settings] jwt_secret is empty and MAOP_JWT_SECRET env var is not set. "
            "JWT signing will fall back to load_jwt_secret(); if that also fails, "
            "the server will refuse to start. Set MAOP_JWT_SECRET for production."
        )


def reload_settings() -> MAOPSettings:
    """Force-reload settings (e.g., after .env change)."""
    global _settings
    with _settings_lock:
        _settings = MAOPSettings()
    return _settings
