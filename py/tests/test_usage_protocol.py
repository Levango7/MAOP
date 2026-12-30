"""GAP-2 方案 A：``[USAGE]`` 协议行解析单元测试。

锁死契约：schema 拆分字段（``prompt=/completion=``）为可选项且追加在
``source=`` 之后；解析器必须同时吃旧格式（turns/tokens/source 三段）与新
格式；多行取最后一条；无协议行 ``None``（调用方回填语义不变）。
"""
from __future__ import annotations

import json

from maop.core.agent.usage_protocol import (
    extract_stdout_text,
    parse_stdout_usage,
    parse_usage_line,
)


def test_full_split_schema_wins() -> None:
    """拆分在位：total = prompt + completion（细契约优先于 tokens=）。"""
    u = parse_usage_line("[USAGE] turns=2 tokens=100 source=measured prompt=70 completion=30")
    assert u == {
        "prompt_tokens": 70,
        "completion_tokens": 30,
        "total_tokens": 100,
    }


def test_split_mismatch_prefers_split_sum() -> None:
    """tokens= 与拆分不一致时以拆分为准（拆分是更细的计费合同）。"""
    u = parse_usage_line("[USAGE] turns=1 tokens=5 source=measured prompt=100 completion=50")
    assert u is not None
    assert u["total_tokens"] == 150
    assert u["prompt_tokens"] == 100


def test_legacy_three_field_schema_only_total() -> None:
    """旧格式（老 agent）：只申报 total，in/out 拆分未知——成本侧走启发式。"""
    u = parse_usage_line("[USAGE] turns=1 tokens=520 source=estimated")
    assert u == {"total_tokens": 520}


def test_prompt_only_partial_split() -> None:
    """只打 prompt：completion 记 0（agent 未申报，弥散优于臆造）。"""
    u = parse_usage_line("[USAGE] turns=1 tokens=90 source=measured prompt=90")
    assert u == {
        "prompt_tokens": 90,
        "completion_tokens": 0,
        "total_tokens": 90,
    }


def test_completion_only_split() -> None:
    u = parse_usage_line("[USAGE] turns=1 source=measured completion=42")
    assert u == {
        "prompt_tokens": 0,
        "completion_tokens": 42,
        "total_tokens": 42,
    }


def test_bare_line_without_tokens_returns_none() -> None:
    assert parse_usage_line("[USAGE] turns=1 source=estimated") is None


def test_unrelated_stdout_returns_none() -> None:
    assert parse_usage_line("all good\nno usage here\n") is None


def test_empty_and_none_stdout() -> None:
    assert parse_usage_line("") is None
    assert parse_usage_line(None) is None


def test_multiple_lines_take_last() -> None:
    """多轮打印：最后一条是终态权威（与 run_sim harness 口径一致）。"""
    stdout = (
        "[sim:worker] ack\n"
        "[USAGE] turns=1 tokens=10 source=estimated prompt=7 completion=3\n"
        "[sim:worker] retry\n"
        "[USAGE] turns=2 tokens=999 source=estimated prompt=600 completion=399\n"
    )
    u = parse_usage_line(stdout)
    assert u is not None
    assert u["total_tokens"] == 999


def test_loop_level_prefixed_line_still_matches() -> None:
    """maop.cli run 的 loop 层行与 stub 行会在同一 stdout 先后出现。"""
    stdout = (
        "[USAGE] turns=1 tokens=0 source=estimated\n"
        "canned reply text\n"
        "[USAGE] turns=1 tokens=123 source=estimated prompt=80 completion=43\n"
    )
    u = parse_usage_line(stdout)
    assert u is not None
    assert u["total_tokens"] == 123


def test_turns_field_is_required() -> None:
    """无 turns= 的行不匹配（协议行龙头字段缺失视为非协议行）。"""
    assert parse_usage_line("[USAGE] tokens=100 source=measured") is None


# ── stdout JSONL 事件流（opencode --format json，2026-12-29）──────────────


def _oc_step_finish(tokens: dict, cost: object = 0) -> str:
    return json.dumps(
        {"type": "step_finish",
         "part": {"type": "step-finish", "reason": "stop",
                  "cost": cost, "tokens": tokens}}
    )


def _oc_stream() -> str:
    return "\n".join([
        json.dumps({"type": "step_start", "part": {"type": "step-start"}}),
        '{"type":"retry","attempt":2}',
        json.dumps({"type": "text", "part": {"type": "text", "text": "OK"}}),
        _oc_step_finish({"input": 21062, "output": 3, "reasoning": 48,
                         "cache": {"read": 1536, "write": 0}}),
    ])


def test_opencode_json_usage_maps_tokens() -> None:
    """prompt = input + cache.read + cache.write；completion = output + reasoning。"""
    u = parse_stdout_usage(_oc_stream(), "opencode_json")
    assert u is not None
    assert u["prompt_tokens"] == 21062 + 1536
    assert u["completion_tokens"] == 3 + 48
    assert u["total_tokens"] == u["prompt_tokens"] + u["completion_tokens"]
    assert u["cache_read_tokens"] == 1536
    assert u["provider_cost_usd"] == 0.0  # opencode 自报 0 = 免费


def test_opencode_json_usage_sums_multiple_steps() -> None:
    """多 step（多轮 tool 调用）逐 step 累加 tokens 与自报成本。"""
    text = "\n".join([
        _oc_step_finish({"input": 100, "output": 10}, cost=0.001),
        _oc_step_finish({"input": 50, "output": 5, "reasoning": 5}, cost=0.002),
    ])
    u = parse_stdout_usage(text, "opencode_json")
    assert u is not None
    assert u["prompt_tokens"] == 150
    assert u["completion_tokens"] == 20
    assert u["provider_cost_usd"] == 0.003


def test_opencode_json_usage_no_step_finish_returns_none() -> None:
    assert parse_stdout_usage(
        '{"type":"text","part":{"type":"text","text":"hi"}}', "opencode_json"
    ) is None


def test_opencode_json_usage_all_zero_returns_none() -> None:
    """全零不冒充实测。"""
    zero = _oc_step_finish({"input": 0, "output": 0, "cache": {"read": 0, "write": 0}})
    assert parse_stdout_usage(zero, "opencode_json") is None


def test_parse_stdout_usage_unknown_or_empty_format_is_none() -> None:
    assert parse_stdout_usage(_oc_stream(), "nope") is None
    assert parse_stdout_usage(_oc_stream(), "") is None


def test_extract_stdout_text_opencode_json_returns_text_events() -> None:
    assert extract_stdout_text(_oc_stream(), "opencode_json") == "OK"


def test_extract_stdout_text_other_format_is_none() -> None:
    assert extract_stdout_text("plain text", "copilot") is None


# ── cline --json 事件流（2026-12-30）────────────────────


def _cline_line(event: str, part: dict) -> str:
    """真实 cline --json：agent_event 嵌套在 ``event`` 下，
    run_result 的字段在顶层（无嵌套）。"""
    if event == "run_result":
        return json.dumps({"type": event, **part})
    return json.dumps({"type": event, "event": part})


def _cline_stream() -> str:
    return "\n".join([
        _cline_line("agent_event", {"type": "iteration_start", "iteration": 1}),
        '{"type":"agent_event","event":{"type":"error","message":"x"}}',
        _cline_line("run_result", {
            "finishReason": "completed",
            "iterations": 2,
            "usage": {"inputTokens": 275528, "outputTokens": 118,
                      "cacheReadTokens": 1536, "cacheWriteTokens": 0,
                      "totalCost": 0},
            "aggregateUsage": {"inputTokens": 275528, "outputTokens": 118},
            "durationMs": 70891,
            "text": "OK",
            "model": {"id": "deepseek/deepseek-v4.1-flash-1214-free",
                      "provider": "tokenrouter"},
        }),
    ])


def test_cline_json_usage_includes_model_and_cost() -> None:
    """run_result 事件 → usage + model 名 + 自报 cost（cline 独有 model）。"""
    u = parse_stdout_usage(_cline_stream(), "cline_json")
    assert u is not None
    assert u["prompt_tokens"] == 275528 + 1536
    assert u["completion_tokens"] == 118
    assert u["total_tokens"] == u["prompt_tokens"] + u["completion_tokens"]
    assert u["cache_read_tokens"] == 1536
    assert u["provider_cost_usd"] == 0.0
    assert u["model"] == "deepseek/deepseek-v4.1-flash-1214-free"


def test_cline_json_usage_no_run_result_returns_none() -> None:
    stream = "\n".join([
        _cline_line("agent_event", {"type": "iteration_start", "iteration": 1}),
    ])
    assert parse_stdout_usage(stream, "cline_json") is None


def test_cline_json_usage_zero_tokens_returns_none() -> None:
    stream = _cline_line(
        "run_result",
        {"usage": {"inputTokens": 0, "outputTokens": 0}, "model": {"id": "m"}},
    )
    assert parse_stdout_usage(stream, "cline_json") is None


def test_extract_stdout_text_cline_json() -> None:
    assert extract_stdout_text(_cline_stream(), "cline_json") == "OK"


def test_extract_stdout_text_cline_json_no_result_none() -> None:
    assert extract_stdout_text(
        '{"type":"agent_event","event":{}}', "cline_json"
    ) is None


# ── codebuddy --output-format json（2026-12-30）────────────


_CODEBUDDY_ARRAY = [
    {"type": "message", "role": "user",
     "content": [{"type": "input_text", "text": "hi"}]},
    {"type": "message", "role": "assistant",
     "content": [{"type": "output_text", "text": "OK"}],
     "providerData": {"model": "hy4-flash-free"}},
    {"type": "result", "result": "OK",
     "usage": {"input_tokens": 26074, "output_tokens": 17,
               "cache_creation_input_tokens": 0,
               "cache_read_input_tokens": 1536},
     "total_cost_usd": 0.0, "num_turns": 3, "is_error": False},
]


def test_codebuddy_json_usage_includes_model_and_cost() -> None:
    """result 消息 → usage + cost；model 名在 assistant 消息里。"""
    u = parse_stdout_usage(json.dumps(_CODEBUDDY_ARRAY), "codebuddy_json")
    assert u is not None
    assert u["prompt_tokens"] == 26074 + 1536
    assert u["completion_tokens"] == 17
    assert u["cache_read_tokens"] == 1536
    assert u["provider_cost_usd"] == 0.0
    assert u["model"] == "hy4-flash-free"


def test_codebuddy_json_usage_no_result_returns_none() -> None:
    stream = json.dumps([{"type": "message", "role": "user"}])
    assert parse_stdout_usage(stream, "codebuddy_json") is None


def test_extract_stdout_text_codebuddy_json() -> None:
    assert extract_stdout_text(
        json.dumps(_CODEBUDDY_ARRAY), "codebuddy_json"
    ) == "OK"


def test_extract_stdout_text_codebuddy_json_no_result_none() -> None:
    assert extract_stdout_text(
        json.dumps([{"type": "message"}]), "codebuddy_json"
    ) is None
