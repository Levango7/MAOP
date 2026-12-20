"""Tests for delegate drivers — CLI, PowerShell, cmd, Python, and wrapper drivers."""
from __future__ import annotations

import shutil
import sys
from typing import Any

import pytest

_HAS_POWERSHELL = sys.platform == "win32" or bool(shutil.which("pwsh")) or bool(shutil.which("powershell"))
# cmd.exe driver 是 Windows 专属语义（create_subprocess_exec("cmd", "/c", ...)），
# 非 Windows 平台无 cmd.exe → FileNotFoundError。仅 Windows 上运行。
_IS_WINDOWS = sys.platform == "win32"

from maop.delegate.drivers import (
    _agent_env,
    _run_cli,
    _run_cmd,
    _run_powershell,
    _run_python,
    _run_wrapper,
)
from maop.delegate.models import AgentConfig


def _config(**overrides: Any) -> AgentConfig:
    defaults: dict[str, Any] = {"name": "test-agent", "cli": "echo", "driver": "cli", "model": "test-model"}
    defaults.update(overrides)
    return AgentConfig(**defaults)


class TestRunCli:
    @pytest.mark.asyncio
    async def test_cli_success(self):
        config = _config(cli="python", cli_args="-c \"print('hello')\"")
        result = await _run_cli(config, "test", 10, ".", "t1")
        assert result.exit_code == 0
        assert "hello" in result.stdout

    @pytest.mark.asyncio
    async def test_cli_not_found(self):
        config = _config(cli="nonexistent_command_xyz_12345")
        result = await _run_cli(config, "test", 10, ".", "t1")
        assert result.exit_code == -2
        assert result.error is not None
        assert "not found" in result.error.lower() or "error" in result.error.lower()

    @pytest.mark.asyncio
    async def test_python_cli_uses_current_interpreter(self, monkeypatch):
        """A venv-launched server must not let ``cli: python`` fall back to
        the system interpreter — that child would import a different MAOP
        checkout and lose the delegation-depth guard."""
        captured: dict = {}

        class _Proc:
            returncode = 0

            async def communicate(self):
                return b"ok", b""

        async def _fake_exec(*args, **kwargs):
            captured["args"] = args
            captured["env"] = kwargs.get("env")
            return _Proc()

        monkeypatch.setattr(
            "maop.delegate.drivers.asyncio.create_subprocess_exec", _fake_exec
        )
        monkeypatch.delenv("MAOP_DELEGATION_DEPTH", raising=False)
        config = _config(cli="python", cli_args="-c \"print('ok')\"")
        result = await _run_cli(config, "test", 10, ".", "t1")
        assert result.exit_code == 0
        assert captured["args"][0] == sys.executable
        assert captured["env"]["MAOP_DELEGATION_DEPTH"] == "1"

    @pytest.mark.asyncio
    async def test_cli_result_fields(self):
        config = _config(cli="python", cli_args="-c \"print('ok')\"")
        result = await _run_cli(config, "test", 10, ".", "t1")
        assert result.agent == "test-agent"
        assert result.driver == "cli"
        assert result.trace_id == "t1"
        assert result.duration_ms >= 0

    async def test_cli_without_usage_line_keeps_none(self):
        """GAP-2：老 agent 不打协议行 → usage=None（行为与既往逐字节一致）。"""
        config = _config(cli="python", cli_args="-c \"print('ok')\"")
        result = await _run_cli(config, "test", 10, ".", "t1")
        assert result.usage is None

    async def test_cli_split_protocol_line_backfills_usage(self):
        """GAP-2 方案 A：agent stdout 的拆分协议行回填 MaopResult.usage。"""
        code = (
            "print('reply'); "
            "print('[USAGE] turns=2 tokens=100 source=measured "
            "prompt=70 completion=30')"
        )
        config = _config(cli="python", cli_args="-c \"" + code + "\"")
        result = await _run_cli(config, "test", 10, ".", "t1")
        assert result.exit_code == 0
        assert result.usage == {
            "prompt_tokens": 70,
            "completion_tokens": 30,
            "total_tokens": 100,
        }

    async def test_cli_legacy_protocol_line_backfills_total(self):
        """旧三段格式：total 记账、拆分未知（成本侧继续走启发式，如实）。"""
        code = "print('reply'); print('[USAGE] turns=1 tokens=520 source=estimated')"
        config = _config(cli="python", cli_args="-c \"" + code + "\"")
        result = await _run_cli(config, "test", 10, ".", "t1")
        assert result.usage == {"total_tokens": 520}

    @pytest.mark.asyncio
    async def test_cli_cancelled_kills_process_tree(self, monkeypatch):
        """外层 wait_for 取消（如 engine step timeout）不能留下孤儿 CLI。"""
        import asyncio

        from maop.delegate import drivers as drivers_mod

        started = asyncio.Event()
        killed = []

        class _FakeProc:
            pid = 424242
            returncode = None

            async def communicate(self, _input=None):
                started.set()
                await asyncio.Event().wait()

            async def wait(self):
                self.returncode = -9
                return -9

            def kill(self):
                killed.append("kill")
                self.returncode = -9

        async def _fake_exec(*args, **kwargs):
            return _FakeProc()

        async def _fake_kill(proc):
            killed.append(proc)
            proc.returncode = -9

        monkeypatch.setattr(drivers_mod.asyncio, "create_subprocess_exec", _fake_exec)
        monkeypatch.setattr(drivers_mod, "_kill_process_tree", _fake_kill)
        config = _config(cli="python", cli_args="-c \"print('ok')\"")
        task = asyncio.create_task(_run_cli(config, "test", 10, ".", "t-cancel"))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert killed, "CancelledError 路径必须调用进程树清理"


class TestRunCmd:
    @pytest.mark.asyncio
    @pytest.mark.skipif(not _IS_WINDOWS, reason="cmd.exe driver is Windows-only")
    async def test_cmd_success(self):
        config = _config(cli="echo", driver="cmd")
        result = await _run_cmd(config, "hello world", 10, ".", "t2")
        assert result.exit_code == 0
        assert result.driver == "cmd"

    @pytest.mark.asyncio
    @pytest.mark.skipif(not _IS_WINDOWS, reason="cmd.exe driver is Windows-only")
    async def test_cmd_not_found(self):
        config = _config(cli="nonexistent_cmd_xyz", driver="cmd")
        result = await _run_cmd(config, "test", 10, ".", "t2")
        assert result.exit_code != 0


class TestRunPowershell:

    @pytest.mark.asyncio
    @pytest.mark.skipif(not _HAS_POWERSHELL, reason="PowerShell not available on this platform")
    async def test_powershell_success(self):
        # CI windows runner 的 PowerShell 可能完全无法启动（实测冷启动 >60s
        # 超时，属于 runner 环境限制而非 driver 缺陷）。预探测 15s：
        # 不可用则 skip，避免每次 CI 空等 60s 后失败。
        import asyncio

        # 与 maop.delegate.drivers._run_powershell 相同的解析逻辑：Windows →
        # powershell.exe；POSIX（ubuntu-latest 预装 PowerShell Core）→ pwsh。
        # 写死 "powershell" 在 ubuntu 上 FileNotFoundError → 测试 ERROR
        # （_HAS_POWERSHELL 因 shutil.which("pwsh") 为 True 不会 skip）。
        ps_bin = "powershell" if sys.platform == "win32" else "pwsh"
        if not shutil.which(ps_bin):
            pytest.skip(f"PowerShell binary '{ps_bin}' not found")
        try:
            probe = await asyncio.create_subprocess_exec(
                ps_bin, "-NoProfile", "-Command", "exit 0",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except FileNotFoundError:
            pytest.skip(f"PowerShell binary '{ps_bin}' not found")
        try:
            await asyncio.wait_for(probe.wait(), timeout=15)
        except asyncio.TimeoutError:
            probe.kill()
            await probe.wait()
            pytest.skip("PowerShell unavailable on this runner (startup >15s)")

        config = _config(cli="Write-Output", driver="powershell", command="Write-Output")
        result = await _run_powershell(config, "hello", 60, ".", "t3")
        assert result.exit_code == 0
        assert result.driver == "powershell"

    @pytest.mark.asyncio
    @pytest.mark.skipif(not _HAS_POWERSHELL, reason="PowerShell not available on this platform")
    async def test_powershell_unsafe_cli_args(self):
        config = _config(
            cli="Write-Output", driver="powershell",
            command="Write-Output",
            cli_args="; rm -rf /",
        )
        result = await _run_powershell(config, "test", 10, ".", "t3")
        assert result.exit_code == -1
        assert result.error is not None
        assert "unsafe" in result.error.lower() or "Rejected" in result.error


class TestRunPython:
    @pytest.mark.asyncio
    async def test_python_success(self):
        config = _config(cli="json.tool", driver="python", cli_args="'{\"a\":1}'")
        result = await _run_python(config, "test", 10, ".", "t4")
        assert result.driver == "python"

    @pytest.mark.asyncio
    async def test_python_not_found(self):
        config = _config(cli="nonexistent_module_xyz", driver="python")
        result = await _run_python(config, "test", 10, ".", "t4")
        assert result.exit_code != 0


# 反斜杠与换行一律用 chr() 构造：测试源里不出现转义序列（本仓在 Windows
# 工具链上屡次被转义层吃字符，见 AGENT-COORD 第十八轮注记）。
_DQ = chr(34)
_SQ = chr(39)
_BS = chr(92)
_NL = chr(10)


async def _ps_probe_or_skip() -> None:
    """Windows runner 的 PowerShell 可能冷启动超时（test_powershell_success
    同款环境限制）。预探测 15s，不可用即 skip，避免 CI 空等。"""
    import asyncio

    proc = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-Command", "exit 0",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        await asyncio.wait_for(proc.wait(), timeout=15)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        pytest.skip("PowerShell unavailable on this runner (startup >15s)")


def _write_ps(tmp_path, body: str):
    """写一个声明了 _run_wrapper 全部 -File 命名参数的 .ps1
    （缺 param 块会因无法绑定 -Prompt 等参数而报错）。"""
    script = tmp_path / "sim_wrapper.ps1"
    script.write_text(
        "param([string]$Prompt, [int]$TimeoutSeconds, "
        "[string]$AgentName, [string]$TraceID)" + _NL + body,
        encoding="utf-8",
    )
    return str(script)


class TestRunWrapper:
    @pytest.mark.asyncio
    async def test_wrapper_missing_script(self):
        config = _config(driver="wrapper", wrapper="nonexistent_script.ps1")
        result = await _run_wrapper(config, "test", 10, ".", "t5")
        assert result.driver == "wrapper"

    @pytest.mark.asyncio
    @pytest.mark.skipif(not _IS_WINDOWS, reason="-File 硬编码 powershell，Windows 专属语义")
    async def test_wrapper_json_schema_backfills_usage(self, tmp_path):
        """GAP-2 均匀收尾：协议行内嵌 JSON stdout 字段时同样回填 usage。"""
        await _ps_probe_or_skip()
        json_body = (
            "Write-Output " + _SQ + '{"ok": true, "exit_code": 0, "stdout": "reply'
            + _BS + 'n[USAGE] turns=1 tokens=100 source=measured '
            'prompt=70 completion=30"}' + _SQ
        )
        wrapper = _write_ps(tmp_path, json_body)
        config = _config(driver="wrapper", wrapper=wrapper)
        result = await _run_wrapper(config, "test", 60, ".", "t5")
        assert result.exit_code == 0
        assert "[USAGE]" in result.stdout
        assert result.usage == {
            "prompt_tokens": 70,
            "completion_tokens": 30,
            "total_tokens": 100,
        }

    @pytest.mark.asyncio
    @pytest.mark.skipif(not _IS_WINDOWS, reason="-File 硬编码 powershell，Windows 专属语义")
    async def test_wrapper_raw_output_backfills_usage(self, tmp_path):
        """非 JSON 输出走 raw 回退路径；旧三段格式 total 记账。"""
        await _ps_probe_or_skip()
        raw_body = (
            'Write-Output "reply"' + _NL
            + 'Write-Output "[USAGE] turns=1 tokens=520 source=estimated"'
        )
        wrapper = _write_ps(tmp_path, raw_body)
        config = _config(driver="wrapper", wrapper=wrapper)
        result = await _run_wrapper(config, "test", 60, ".", "t5")
        assert result.exit_code == 0
        assert result.usage == {"total_tokens": 520}

    @pytest.mark.asyncio
    @pytest.mark.skipif(not _IS_WINDOWS, reason="-File 硬编码 powershell，Windows 专属语义")
    async def test_wrapper_without_usage_line_keeps_none(self, tmp_path):
        await _ps_probe_or_skip()
        plain_body = (
            "Write-Output " + _SQ
            + '{"ok": true, "exit_code": 0, "stdout": "plain reply no protocol line"}'
            + _SQ
        )
        wrapper = _write_ps(tmp_path, plain_body)
        config = _config(driver="wrapper", wrapper=wrapper)
        result = await _run_wrapper(config, "test", 60, ".", "t5")
        assert result.exit_code == 0
        assert result.usage is None


class TestAgentConfig:
    def test_defaults(self):
        config = AgentConfig(name="test")
        assert config.cli == ""
        assert config.driver == "cli"
        assert config.timeout_s == 180
        assert config.model is None
        assert config.capabilities == []
        assert config.env == {}

    def test_with_values(self):
        config = AgentConfig(
            name="my-agent", cli="claude", driver="cli",
            cli_args="-p '{task}'", timeout_s=60, model="gpt-4",
        )
        assert config.name == "my-agent"
        assert config.cli_args == "-p '{task}'"


# ── AgentConfig.env 接线（2026-10-04）──────────────────────────────────
#
# 背景：``AgentConfig.env`` 在 models.py 里声明、可以写在 agents.yaml，但当时
# **全库无一处读取** —— 配了不生效，子进程静默继承服务器全量环境。这类"字段
# 存在≠能力存在"只有让真实子进程把值打出来才守得住（mock create_subprocess_exec
# 会对"漏传 env"失明：它只看调用参数，不看子进程实际拿到什么）。

_ENV_PROBE_KEY = "MAOP_TEST_AGENT_ENV_PROBE"


def _as_posix(path) -> str:
    """给 driver 传路径时统一用正斜杠。

    Windows 上 ``cli_args`` 会被 ``shlex.split(..., posix=True)`` 切分，反斜杠
    会被当转义吃掉（这是既存缺陷，已单独上报，不在本改动范围内）；正斜杠在两
    平台都被接受，故测试用它，避免把另一个缺陷混进来。
    """
    return str(path).replace("\\", "/")


def _write_env_probe(tmp_path) -> object:
    """写一个把指定环境变量打到 stdout 的子进程脚本。"""
    probe = tmp_path / "env_probe.py"
    probe.write_text(
        "import os, sys\n"
        f"sys.stdout.write(os.environ.get({_ENV_PROBE_KEY!r}, 'MISSING'))\n",
        encoding="utf-8",
    )
    return probe


class TestAgentEnvWiring:
    """``AgentConfig.env`` 必须真的传进子进程。"""

    @pytest.mark.asyncio
    async def test_configured_env_reaches_the_child_process(self, tmp_path):
        """真实子进程断言：配了 env 就一定要看得到。

        把 ``env=_agent_env(config)`` 从 ``_run_cli`` 拿掉这条即红（实测过）。
        """
        config = _config(
            cli=sys.executable,
            cli_args=_as_posix(_write_env_probe(tmp_path)),
            env={_ENV_PROBE_KEY: "wired-ok"},
        )
        result = await _run_cli(config, "ignored", 30, ".", "t-env-on")
        assert result.exit_code == 0, f"stderr={result.stderr!r}"
        assert result.stdout == "wired-ok"

    @pytest.mark.asyncio
    async def test_env_is_absent_when_not_configured(self, tmp_path, monkeypatch):
        """对照组：没配 env 时子进程看不到该变量。

        没有这条，上面那条可能因为"变量本来就在宿主环境里"而假绿。
        """
        monkeypatch.delenv(_ENV_PROBE_KEY, raising=False)
        config = _config(
            cli=sys.executable,
            cli_args=_as_posix(_write_env_probe(tmp_path)),
        )
        result = await _run_cli(config, "ignored", 30, ".", "t-env-off")
        assert result.exit_code == 0, f"stderr={result.stderr!r}"
        assert result.stdout == "MISSING"

    def test_agent_env_always_carries_depth_marker(self, monkeypatch):
        """空 env 也要带委托深度标记。

        历史契约是"空 env → None（默认继承）"，但那样跨进程的自引用 agent
        会在新进程里从 0 重新计数。现在恒返回继承环境 + 深度 + 1；
        agents.yaml 的 ``env:`` 仍只影响它自己的键。
        """
        monkeypatch.setenv("MAOP_DELEGATION_DEPTH", "2")
        env = _agent_env(_config())
        assert env["MAOP_DELEGATION_DEPTH"] == "3"
        assert "PATH" in env or "Path" in env
        env_empty = _agent_env(_config(env={}))
        assert env_empty["MAOP_DELEGATION_DEPTH"] == "3"

    def test_agent_env_merges_and_agent_side_wins(self, monkeypatch):
        """合并语义：以服务器环境为底，agent 侧同名键覆盖。"""
        monkeypatch.setenv("MAOP_TEST_BASE_KEY", "server-value")
        merged = _agent_env(_config(env={
            "MAOP_TEST_BASE_KEY": "agent-value",
            "MAOP_TEST_EXTRA_KEY": "extra",
        }))
        assert merged is not None
        assert merged["MAOP_TEST_BASE_KEY"] == "agent-value"
        assert merged["MAOP_TEST_EXTRA_KEY"] == "extra"
        assert "PATH" in merged or "Path" in merged, "基础继承面不能被砍掉"

    def test_every_subprocess_call_passes_agent_env(self):
        """结构守卫：drivers.py 每一处 ``create_subprocess_exec`` 都要带上 env。

        行为测试只能覆盖被真正跑过的 driver；新加第六个 driver 时忘了 env=，
        只有这条会红。用 AST 读真实源码（不 mock —— mock 对"漏传"这一维失明）。
        """
        import ast
        import pathlib

        src_path = pathlib.Path(__file__).resolve().parents[1] / "maop" / "delegate" / "drivers.py"
        tree = ast.parse(src_path.read_text(encoding="utf-8"))

        def _callee_name(func: ast.AST) -> str:
            if isinstance(func, ast.Attribute):
                return func.attr
            if isinstance(func, ast.Name):
                return func.id
            return ""

        calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and _callee_name(node.func) == "create_subprocess_exec"
        ]
        # 先证明选择器没写空：否则下面"没有缺 env 的调用"会因为一个都没匹配到而假绿。
        assert calls, (
            "在 drivers.py 里没匹配到 create_subprocess_exec —— 选择器失效，"
            "这条守卫会静默变成空断言"
        )
        missing = [
            node.lineno for node in calls
            if not any(kw.arg == "env" for kw in node.keywords)
        ]
        assert not missing, (
            f"drivers.py 第 {missing} 行的 create_subprocess_exec 没传 env= —— "
            "AgentConfig.env 在这些 driver 上会重新变成死字段"
        )
