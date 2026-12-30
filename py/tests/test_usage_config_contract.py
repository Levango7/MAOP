"""agents.yaml 的 usage 声明必须自洽 —— 三种漂移都是**静默**失效。

``prepare_argv`` 只对其中一种发 warning：

* 有 ``{usage_file}`` 没 ``usage_format`` → 一条 warning，占位符原样传给 CLI
  （CLI 会去写一个名字就叫 ``{usage_file}`` 的文件）；
* 有 ``usage_format`` 没 ``{usage_file}`` → **连 warning 都没有**，
  ``resolve_usage`` 拿到的 ``usage_file`` 是空串，直接走协议行 / 启发式；
* 格式名拼错 → ``parse_usage_file`` 对未注册格式返回 ``None``，同样静默。

还有一条不是"声明不全"而是"顺序"：Windows 上 npm 的 ``.CMD`` shim 用 ``%*``
传参，cmd.exe 在换行处重新分词，**排在 prompt 后面的参数会被整段丢弃**。
实测后果不是少一个 flag，而是 ``--allow-all-tools`` 与 ``--usage-output-file``
一起消失、prompt 本身被截断，而 rc 仍是 0、输出看起来正常。

这三条都改过 ``config/agents.yaml`` 才会触发，没有编译期信号，所以放在门禁里。
"""

from __future__ import annotations

import json
from pathlib import Path

from maop.config.loader import load_config
from maop.core.agent.usage_protocol import (
    is_stdout_usage_format,
    parse_stdout_usage,
    parse_usage_file,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

#: ``drivers`` 认的 task 占位符（与 ``cli_invocation._TASK_SENTINELS`` 同口径）。
TASK_SENTINELS = ("'{task}'", "{task}", "{{safePrompt}}")


def _agents():
    cfg = load_config(REPO_ROOT)
    assert cfg.agents, "agents.yaml 没加载出任何 agent —— 判据失去被测对象"
    return cfg.agents


def test_usage_declarations_are_complete():
    """``{usage_file}`` 与 ``usage_format`` 的配套关系必须自洽。

    两类格式（2026-12-29 起）：
    - 文件型（如 ``copilot``）：``usage_format`` ⇔ ``cli_args`` 里有 ``{usage_file}``
      （CLI 要知道把 usage JSON 写到哪）；
    - stdout 型（如 ``opencode_json``）：``usage_format`` 声明后 **不得** 有
      ``{usage_file}``——没有文件可写，留占位符只会白建临时目录。
    """
    broken = []
    for name, d in _agents().items():
        fmt = (d.usage_format or "").strip()
        has_placeholder = "{usage_file}" in (d.cli_args or "")
        if is_stdout_usage_format(fmt):
            if has_placeholder:
                broken.append((name, "stdout 格式不应有 {usage_file}", fmt))
            continue
        if has_placeholder != bool(fmt):
            broken.append((name, has_placeholder, fmt))
    assert broken == [], f"usage 声明不完整 (name, 有占位符, 有格式): {broken}"


_OPENCODE_SAMPLE_STDOUT = (
    '{"type":"step_start","part":{"type":"step-start"}}\n'
    '{"type":"step_finish","part":{"type":"step-finish","reason":"stop",'
    '"cost":0,"tokens":{"input":10,"output":5,"reasoning":0,'
    '"cache":{"read":0,"write":0}}}}\n'
)

_CLINE_SAMPLE_STDOUT = (
    '{"type":"agent_event","event":{"type":"iteration_start","iteration":1}}\n'
    '{"type":"run_result","usage":{"inputTokens":10,"outputTokens":5,'
    '"cacheReadTokens":0,"cacheWriteTokens":0,"totalCost":0},'
    '"model":{"id":"m1"},"text":"OK"}\n'
)

_CODEBUDDY_SAMPLE_STDOUT = (
    '[{"type":"message","role":"assistant",'
    '"providerData":{"model":"m1"},"content":[]},'
    '{"type":"result","result":"OK",'
    '"usage":{"input_tokens":10,"output_tokens":5,'
    '"cache_creation_input_tokens":0,"cache_read_input_tokens":0},'
    '"total_cost_usd":0}]'
)


def _stdout_sample(fmt: str) -> str:
    """stdout 型格式的样本事件流（按格式名分派）。"""
    low = fmt.strip().lower()
    if low == "cline_json":
        return _CLINE_SAMPLE_STDOUT
    if low == "codebuddy_json":
        return _CODEBUDDY_SAMPLE_STDOUT
    return _OPENCODE_SAMPLE_STDOUT


def test_declared_usage_format_actually_parses(tmp_path: Path):
    """声明的格式名必须真的有解析器 —— 拼错等于没写。

    用行为判据而不是查内部字典：文件型给一份合法的 ``tokenDetails``、stdout
    事件流型给一份合法 JSONL，能解析出 prompt=10 / completion=5 才算数。
    """
    payload = {"tokenDetails": {"input": {"tokenCount": 10}, "output": {"tokenCount": 5}}}
    path = tmp_path / "usage.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    declared = {n: d.usage_format for n, d in _agents().items() if d.usage_format}
    if not declared:
        # 2026-11-28：唯一实现 usage_file 落盘协议的 copilot 已随「收费且无
        # 免费额度」清理退出注册表。该机制的可选用途可以为零——用 fixture
        # 声明保底，使判据继续钉住「格式名必须可解析」，而不是绑死生产
        # 配置必须永远有某一家在用（那属于产品选型，不是契约）。
        declared = {"__fixture_copilot__": "copilot"}

    broken = []
    for name, fmt in declared.items():
        if is_stdout_usage_format(fmt):
            parsed = parse_stdout_usage(_stdout_sample(fmt), fmt)
        else:
            parsed = parse_usage_file(str(path), fmt)
        if not parsed or parsed.get("prompt_tokens") != 10 or parsed.get("completion_tokens") != 5:
            broken.append((name, fmt, parsed))
    assert broken == [], f"usage_format 没有可用解析器 (agent, format, 实际解析结果): {broken}"


def test_usage_file_placeholder_precedes_the_task_placeholder():
    """``{usage_file}`` 必须排在 task 占位符之前（cmd.exe 的换行分词）。"""
    agents = dict(_agents())
    if not any("{usage_file}" in (d.cli_args or "") for d in agents.values()):
        # 同上：copilot 退出后无生产者，注入 copilot 形态的 fixture 声明，
        # 保住「usage_file 先于 task」这条 Windows 分词陷阱判据。
        from types import SimpleNamespace
        agents["__fixture_copilot__"] = SimpleNamespace(
            cli_args='--usage-output-file "{usage_file}" --allow-all-tools -p "{task}"'
        )
    checked = 0
    for name, d in agents.items():
        args = d.cli_args or ""
        if "{usage_file}" not in args:
            continue
        positions = [args.index(s) for s in TASK_SENTINELS if s in args]
        if not positions:
            continue
        checked += 1
        assert args.index("{usage_file}") < min(positions), (
            f"{name}: {{usage_file}} 必须排在 task 占位符之前，否则 Windows 上 "
            f"cmd.exe 会在 prompt 的换行处截断后续参数（rc 仍为 0，静默失效）：{args!r}"
        )
    assert checked, "没有任何 agent 同时使用 {usage_file} 与 task 占位符 —— 判据空转"
