"""CLI stdin 传递钉测（切片10 编队生产力：长 task 不撞命令行上限）。

实测依据：kilo 支持 `echo task | kilo run`（无 {task} 参数时从 stdin 读）。
本文件用 Python 自身验证两条路径：task_via_stdin=True 经 stdin、默认经 argv。
"""
from __future__ import annotations

import sys

import pytest

from maop.delegate.cli_invocation import prepare_argv
from maop.delegate.drivers import _run_cli
from maop.delegate.models import AgentConfig


def test_prepare_argv_without_task_placeholder() -> None:
    """stdin 模式：模板剥掉 {task} 后无占位符 → argv 不含 task。"""
    argv, _, _ = prepare_argv("run", "LONG_TASK_PAYLOAD")
    assert argv == ["run"]


@pytest.mark.asyncio
async def test_run_cli_task_via_stdin() -> None:
    """task_via_stdin=True：task 经 stdin 传给子进程（Python 读 stdin 验证）。"""
    cfg = AgentConfig(
        name="stdin-test",
        cli=sys.executable,
        cli_args='-c "import sys; print(\'GOT:\' + sys.stdin.read())"',
        task_via_stdin=True,
        timeout_s=30,
    )
    result = await _run_cli(cfg, "LONG_TASK_PAYLOAD", 30, "", "t-stdin")
    assert "GOT:LONG_TASK_PAYLOAD" in (result.stdout or ""), result.stdout


@pytest.mark.asyncio
async def test_run_cli_task_via_argv() -> None:
    """默认 argv 模式：task 经 {task} 替换进 argv（Python 读 argv[1] 验证）。"""
    cfg = AgentConfig(
        name="argv-test",
        cli=sys.executable,
        cli_args='-c "import sys; print(\'ARG:\' + sys.argv[1])" \'{task}\'',
        task_via_stdin=False,
        timeout_s=30,
    )
    result = await _run_cli(cfg, "TASK_ARG_PAYLOAD", 30, "", "t-argv")
    assert "ARG:TASK_ARG_PAYLOAD" in (result.stdout or ""), result.stdout
