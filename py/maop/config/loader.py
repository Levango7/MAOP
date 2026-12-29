"""MAOP Config Loader — YAML configuration loading with Pydantic validation.

Mirrors the structure of config/agents.yaml and config/rules.yaml.
"""

from __future__ import annotations

import itertools
import logging
import threading
from pathlib import Path
from typing import Any, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from maop.core.backends.db_utils import find_project_root

logger = logging.getLogger(__name__)

# ── Pydantic models ───────────────────────────────────────────


class SubagentDef(BaseModel):
    """A subagent entry within a parent agent."""
    model_config = ConfigDict(protected_namespaces=())
    cli_args: str = ""
    capabilities: list[str] = Field(default_factory=list)
    description: str = ""
    model_display: str = ""
    # F2b (2026-07-22, Phase F): LLM provider name (ADR-013 dual-path).
    # Empty by default — subagent inherits parent's CLI path. When set,
    # ReactLoop may use LLM direct call for this subagent.
    provider: str = ""


class AgentDef(BaseModel):
    """One agent entry from agents.yaml."""
    cli: str = ""
    cli_args: str = ""
    # 原生 usage 出口格式（如 "copilot"）。非空时，cli_args 里的
    # ``{usage_file}`` 占位符由驱动替换为临时文件路径，进程结束后回读解析
    # 真实 token 用量。空 = 不启用，行为与既往逐字节一致。
    usage_format: str = ""
    # 编队生产力（切片10）：task 经 stdin 传递而非 argv——长 task 不再撞
    # Windows CreateProcess 命令行上限（实测 kilo `echo task | kilo run` 生效）。
    task_via_stdin: bool = False
    # 2026-12-30：agent 级 env 声明。此前被静默丢弃——AgentDef 无此
    # 字段、extra=ignore 缺省，agent_resolver 的 getattr(defn,'env')
    # 恒空（注释登记的「声明 agent 的 env 失效」由此修复）。
    env: dict[str, str] = Field(default_factory=dict)
    # driver 类型：基础驱动（cli/powershell/wrapper/cmd/python）+
    # 桌面应用 / IDE 扩展 / Vibe Coding 三种新驱动（接入调度主链路）
    driver: str = "cli"  # cli | powershell | wrapper | desktop_app | ide_extension | vibe_coding
    capabilities: list[str] = Field(default_factory=list)
    model: str = ""
    # P2-8 fix: enabled field was silently ignored (extra='ignore' default),
    # causing disabled agents to be registered as enabled=True.
    enabled: bool = True
    # F2b (2026-07-22, Phase F): LLM provider name for direct API path
    # (ADR-013 dual-path). Maps to ProviderConfig.name in models.yaml.
    # Empty by default — preserves prior CLI-only behavior.
    provider: str = ""
    timeout_s: int = 120
    description: str = ""
    wrapper: str = ""  # for driver=wrapper
    subagents: dict[str, SubagentDef] = Field(default_factory=dict)
    # ── 桌面应用驱动专用字段（仅 driver=desktop_app 时有意义，其他 driver 忽略）──
    # 桌面应用进程名，用于检测应用是否运行（如 "Cursor.exe"）
    process_name: str | None = None
    # IPC 通信路径：Windows 为 Named Pipe（如 \\.\\pipe\\cursor），Linux/Mac 为 Unix Socket
    ipc_path: str | None = None
    # 本地 HTTP 端口 URL（如 "http://localhost:3456"）
    http_url: str | None = None
    # 通信方式回退顺序（如 ["cli", "ipc", "http"]），仅 desktop_app driver 使用
    fallback_order: list[str] | None = None


class WorkflowStepDef(BaseModel):
    """A single step within a workflow."""
    agent: str = ""
    task: str = ""
    condition: str = ""
    parallel: bool = False
    always_run: bool = False
    timeout_s: int = 120
    depends_on: list[str] = Field(default_factory=list)


class WorkflowDef(BaseModel):
    """A workflow entry from agents.yaml."""
    cli: str = ""
    driver: str = "wrapper"
    capabilities: list[str] = Field(default_factory=list)
    model: str = ""
    # F2b (2026-07-22, Phase F): LLM provider name (ADR-013 dual-path).
    provider: str = ""
    timeout_s: int = 300
    description: str = ""
    wrapper: str = ""
    steps: list[WorkflowStepDef] = Field(default_factory=list)
    variables: dict[str, str] = Field(default_factory=dict)


class RouteEntry(BaseModel):
    """Routing table entry: primary -> fallback -> tertiary.

    ``match``: optional regex pattern (re.search) to match against task text.
    ``keywords``: optional list of keyword strings; any match triggers this route.
    Both are backward-compatible — empty defaults mean 'no matching rule'.
    """
    primary: str = ""
    fallback: str = ""
    tertiary: str = ""
    match: str = ""
    keywords: list[str] = Field(default_factory=list)


class IterativeLoop(BaseModel):
    max_attempts: int = 3
    backoff_ms: int = 2000
    stop_on_success: bool = True


class RoutingLoop(BaseModel):
    enabled: bool = True


class LoopsConfig(BaseModel):
    iterative: IterativeLoop = Field(default_factory=IterativeLoop)
    routing: RoutingLoop = Field(default_factory=RoutingLoop)


class RetryConfig(BaseModel):
    max_attempts: int = 3
    backoff_ms: int = 2000


class TimeoutConfig(BaseModel):
    default_s: int = 120


class GuardsConfig(BaseModel):
    retry: RetryConfig = Field(default_factory=RetryConfig)
    timeout: TimeoutConfig = Field(default_factory=TimeoutConfig)


class MaopConfig(BaseModel):
    """Top-level MAOP configuration (agents.yaml + rules.yaml merged)."""
    model_config = ConfigDict(protected_namespaces=())
    agents: dict[str, AgentDef] = Field(default_factory=dict)
    workflows: dict[str, WorkflowDef] = Field(default_factory=dict)
    routing: dict[str, RouteEntry] = Field(default_factory=dict)
    loops: LoopsConfig = Field(default_factory=LoopsConfig)
    guards: GuardsConfig = Field(default_factory=GuardsConfig)
    _raw_models: dict[str, Any] = PrivateAttr(default_factory=dict)
    _version: int = PrivateAttr(default=0)


# ── YAML loading ──────────────────────────────────────────────


def _load_yaml(path: Path) -> dict[str, Any] | None:
    """Load a YAML file, returning None on failure."""
    if not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw)
        if data is None:
            return {}
        return cast(dict[str, Any] | None, data)
    except Exception as exc:
        logger.warning("Failed to load %s: %s", path, exc)
        return None



# === Config loading cache ============================================
#
# High-frequency call point: every dispatch re-reads agent config. Cache the
# parsed MaopConfig keyed by config directory + (mtime, size) signature.
# A hit returns the previously parsed config without touching disk; a miss
# re-reads and re-parses. Invalidated automatically when any YAML mtime/size
# changes, and cleared explicitly on reload().
_agent_config_cache: dict[str, tuple[tuple[float, int], MaopConfig]] = {}
# H-7 fix: 保护 _agent_config_cache 的并发读写复合操作（get + 写入），
# 避免 TOCTOU 竞态导致多线程重复解析配置。
# （来源：coding-pattern/python-shared-dict-cache-concurrency-audit-fix-playbook）
_agent_config_cache_lock = threading.Lock()

# Monotonic version counter for MaopConfig._version (used by hot-reload
# detection in RouteScorer). next() on itertools.count is atomic under CPython.
_config_version_seq = itertools.count(1)


def _next_config_version() -> int:
    """Return a monotonically increasing config version."""
    return next(_config_version_seq)


def _config_signature(config_dir: Path) -> tuple[float, int]:
    """Return a (max_mtime, total_size) signature across config YAML files.

    If any of agents.yaml / rules.yaml / models.yaml changes, its mtime
    changes and the cache entry is invalidated.

    R4-low fix: previously used mtime alone, which has second-level precision
    on many filesystems — same-second edits could go undetected. Combining
    mtime with file size catches same-second content changes (size differs).
    Returns (0.0, 0) if no config files exist.
    """
    mtimes: list[float] = []
    total_size: int = 0
    for name in ("agents.yaml", "rules.yaml", "models.yaml"):
        p = config_dir / name
        try:
            if p.exists():
                st = p.stat()
                mtimes.append(st.st_mtime)
                total_size += st.st_size
        except OSError as exc:
            logger.debug("config.loader: stat failed for %s: %s", p, exc)
    return (max(mtimes) if mtimes else 0.0, total_size)


# ── Config loader ─────────────────────────────────────────────


class ConfigLoader:
    """Load and merge MAOP configuration from YAML files.

    Usage::

        cfg = ConfigLoader(project_root="/path/to/MAOP").load()
        agent = cfg.agents["claude"]
        route = cfg.routing["codegen"]
    """

    def __init__(self, project_root: Path | str | None = None) -> None:
        if project_root is None:
            project_root = find_project_root()
        self._root = Path(project_root)
        self._config_dir = self._root / "config"

    def load(self) -> MaopConfig:
        """Load agents.yaml + rules.yaml + models.yaml and return a merged MaopConfig.

        Results are cached keyed by the config directory and the max mtime of
        the YAML files; repeated calls without file changes return the cached
        MaopConfig without re-reading disk.
        """
        cache_key = str(self._config_dir)
        try:
            sig = _config_signature(self._config_dir)
        except OSError:
            sig = (0.0, 0)
        # H-7 fix: 锁内执行缓存读 + 写复合操作，防止 TOCTOU 竞态。
        # 注意：磁盘 I/O（_load_yaml）在锁外执行，避免持锁阻塞。
        with _agent_config_cache_lock:
            cached = _agent_config_cache.get(cache_key)
            if cached is not None and cached[0] == sig:
                return cached[1]

        agents_data = _load_yaml(self._config_dir / "agents.yaml") or {}
        rules_data = _load_yaml(self._config_dir / "rules.yaml") or {}
        models_data = _load_yaml(self._config_dir / "models.yaml") or {}

        # Parse agents
        agents: dict[str, AgentDef] = {}
        for name, entry in agents_data.get("agents", {}).items():
            raw_subagents = entry.pop("subagents", None) if isinstance(entry, dict) else None
            subagents: dict[str, SubagentDef] = {}
            if raw_subagents and isinstance(raw_subagents, dict):
                for sa_name, sa_entry in raw_subagents.items():
                    subagents[sa_name] = SubagentDef(**sa_entry)
            agents[name] = AgentDef(**entry, subagents=subagents)

        # Parse workflows
        workflows: dict[str, WorkflowDef] = {}
        for name, entry in agents_data.get("workflows", {}).items():
            workflows[name] = WorkflowDef(**entry)

        # Parse routing
        routing: dict[str, RouteEntry] = {}
        for key, entry in agents_data.get("routing", {}).items():
            routing[key] = RouteEntry(**entry)

        # Parse loops
        loops_data = agents_data.get("loops", {})
        iterative_data = loops_data.get("iterative", {})
        routing_loop_data = loops_data.get("routing", {})
        loops = LoopsConfig(
            iterative=IterativeLoop(**iterative_data),
            routing=RoutingLoop(**routing_loop_data),
        )

        # Parse guards (from rules.yaml)
        guards_data = rules_data.get("guards", {})
        retry_data = guards_data.get("retry", {})
        timeout_data = guards_data.get("timeout", {})
        guards = GuardsConfig(
            retry=RetryConfig(**retry_data),
            timeout=TimeoutConfig(**timeout_data),
        )

        cfg = MaopConfig(
            agents=agents,
            workflows=workflows,
            routing=routing,
            loops=loops,
            guards=guards,
        )
        cfg._raw_models = models_data or {}
        cfg._version = _next_config_version()
        # H-7 fix: 锁内写入缓存
        with _agent_config_cache_lock:
            _agent_config_cache[cache_key] = (sig, cfg)
        return cfg

    def reload(self) -> MaopConfig:
        """Re-read config files (for hot-reload support).

        Clears the config cache first so the next load() is guaranteed to
        re-read from disk regardless of mtime.
        """
        # H-7 fix: 锁内清空缓存
        with _agent_config_cache_lock:
            _agent_config_cache.clear()
        return self.load()


def load_config(project_root: Path | str | None = None) -> MaopConfig:
    """Convenience function: load MAOP config from the given root."""
    return ConfigLoader(project_root=project_root).load()
