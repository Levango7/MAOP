"""派发环境构造与审计（ADR-031）。

MAOP 是外部 CLI agent 的编排与治理层：子进程跑的是**用户自己的** CLI
（Claude Code / Codex / Gemini CLI …），它们往往需要一套完整的环境才能工作。
因此本模块的默认行为是"**完整继承**"（与改造前一致），
严格模式（``MAOP_ENV_STRICT=1``）是**可选**的收紧能力，不是默认。

两种模式都提供"环境变量名清单"（``env_key_names``），供派发审计记录
——记录**名字不记录值**，既能回答"这次给了外部 CLI 什么环境"，
又不会把凭据写进审计库。

⚠️ 严格模式开启前的自检清单（开启过严会**静默**打挂外部 CLI）：
  1. 该 CLI 的凭据来自 HOME 下的配置文件（``~/.claude`` / ``~/.codex`` 等）还是环境变量？
     环境变量形式的凭据靠 :data:`CREDENTIAL_NAME_HINTS` 的名字规则兜底，
     但形如 ``FOO_BAR`` 的自定义变量名匹配不到 → 请写进 ``agents.yaml`` 的 ``env:``。
  2. 该 CLI 是否依赖代理（``HTTP_PROXY`` 等）？已在基础允许清单里。
  3. Windows 侧是否依赖 ``PATHEXT`` / ``APPDATA`` / ``COMSPEC``？已在基础允许清单里。
"""

from __future__ import annotations

import logging
import os
from typing import Any

from maop.core.agent.delegation.depth import next_depth_env

logger = logging.getLogger(__name__)

#: 基础允许清单（严格模式的白名单基底）。
#: 覆盖 POSIX 与 Windows 两侧的运行必需变量 —— 漏一个就可能打挂外部 CLI。
BASE_ENV_ALLOWLIST: frozenset[str] = frozenset({
    # 通用
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "LANG", "LC_ALL", "LC_CTYPE",
    "TMPDIR", "TEMP", "TMP",
    # Windows
    "PATHEXT", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "SYSTEMROOT", "WINDIR",
    "COMSPEC", "SystemDrive", "SystemRoot", "PSModulePath", "PROGRAMDATA",
    # 代理与证书（外部 CLI 常走代理）
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS",
    # 语言运行时
    "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "NODE_PATH", "JAVA_HOME", "GOROOT",
    "GOPATH", "GOMODCACHE", "GEM_HOME", "RUBYOPT",
})

#: 凭据类变量名规则（严格模式下额外保留）。按"名字里带凭据字样"判定，
#: 覆盖大多数 CLI（``*_API_KEY`` / ``*_TOKEN`` / ``*_SECRET`` / ``*_PASSWORD`` …）。
CREDENTIAL_NAME_HINTS: tuple[str, ...] = (
    "API_KEY", "APIKEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD",
    "ACCESS_KEY", "PRIVATE_KEY", "CREDENTIAL", "AUTH",
)

#: MAOP 自身前缀。严格模式下**全部保留** —— 其中包含治理开关
#: （``MAOP_PERMISSION_ENFORCE`` 等）。若不透传，子进程里那个 MAOP
#: （自引用委派场景）会退回"门关闭"的放行行为，治理在嵌套调用里失效。
MAOP_ENV_PREFIX = "MAOP_"


def strict_mode_enabled() -> bool:
    """是否启用严格环境模式（默认 False = 完整继承）。"""
    from maop.config.settings import get_settings

    try:
        return bool(get_settings().env_strict)
    except (OSError, ValueError) as exc:  # pydantic ValidationError 继承 ValueError
        logger.warning("[env_policy] 读取 settings.env_strict 失败，按关闭处理: %s", exc)
        return False


def _is_credential_name(name: str) -> bool:
    upper = name.upper()
    return any(hint in upper for hint in CREDENTIAL_NAME_HINTS)


def _parent_env() -> dict[str, str]:
    """当前进程环境的快照（每次调用时取，避免模块导入时的陈旧快照）。"""
    return dict(os.environ)


def build_agent_env(config: Any, extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """构造派发给外部 CLI 的子进程环境。

    - 默认（非严格）：完整继承进程环境 + 适配器声明的 ``config.env``（agent 侧优先），
      与改造前行为一致。
    - 严格模式（``MAOP_ENV_STRICT=1``）：只保留 :data:`BASE_ENV_ALLOWLIST`、
      所有 ``MAOP_*`` 开关、凭据类变量、以及适配器声明的 ``config.env``。

    返回的环境**总是**包含 ``MAOP_DELEGATION_DEPTH``（父深度 + 1）：
    CLI agent 可能再次进入 ``maop run``，而新进程的进程内计数从零开始；
    没有这个继承标记时，自引用 agent 会无限 fork。
    """
    agent_env = dict(getattr(config, "env", None) or {})
    if extra_env:
        agent_env.update(extra_env)

    parent = _parent_env()
    if strict_mode_enabled():
        merged = {
            k: v for k, v in parent.items()
            if k in BASE_ENV_ALLOWLIST or k.startswith(MAOP_ENV_PREFIX) or _is_credential_name(k)
        }
    else:
        merged = parent

    # 适配器声明的环境变量优先级最高（显式意图）。
    merged.update(agent_env)
    return next_depth_env(merged)


def env_key_names(env: dict[str, str]) -> list[str]:
    """返回环境变量的**名字**清单（不含值），用于派发审计。"""
    return sorted(env.keys())


def record_env_policy(trace_id: str, agent: str, env: dict[str, str]) -> None:
    """把"这次给了外部 CLI 什么环境"记进 ``run.policy``（ADR-031）。

    **只记变量名，不记值** —— 变量值里可能含凭据。审计要回答的问题是
    "外部 agent 当时能看到哪些环境变量"，而不是把环境内容抄进审计库。
    """
    if not trace_id:
        return
    try:
        from maop.core.run_events import record_run_event

        record_run_event(
            trace_id, "run.policy", agent=agent,
            payload={
                "gate": "env",
                "decision": "recorded",
                "reason": "",
                "env_keys": env_key_names(env),
                "env_count": len(env),
            },
        )
    except (OSError, ValueError, ImportError) as exc:
        logger.warning("[env_policy] run.policy(env) 审计写入失败: %s", exc)
