"""``[USAGE]`` 协议行解析 —— CLI agent 自报用量的权威读取点（GAP-2 方案 A）。

背景（M-SIM 2026-11-04，``docs/audits/business-sim-evidence-2026-11-04.md``）：
CLI agent 路径存在双层计量口径分歧——loop 层成本对账
（``maop_loop_phases._budget_reconciliation``）在 ``MaopResult.usage`` 缺席时
退回 CJK 文本启发式，而 agent 经 stdout 自报的 ``[USAGE]`` 协议行被整体丢弃，
同一批调用出现两个互不一致的 token 总数（M-SIM 实测 3185 vs 6924）。

本模块定义协议行 schema（新字段追加在 ``source=`` 之后——既有解析器
``operator/controller.py``、``run_sim.py`` 的正则均非行尾锚定，向后兼容）::

    [USAGE] turns=N [tokens=T] [source=S] [prompt=P] [completion=C]

计费取值链（权威口径，GAP-2 方案 A）：provider 实测（LLM 直连路径回填
``MaopResult.usage``）→ 协议行（CLI agent 自报，本模块产出）→ CJK 启发式
（``_budget_reconciliation`` 既有兜底，仅在 usage 缺席时触发）。
不打印协议行的老 agent 行为逐字节不变（usage=None）。

语义约定：prompt+completion 同时在位时 total 取二者之和（拆分是更细的契约，
优先于粗粒度 ``tokens=``）；仅有 ``tokens=`` 时只申报 total——in/out 拆分
未知，凭空拆分是不诚实的计费，成本侧继续走启发式并打 accuracy UNKNOWN 警告。
范围注记：接线面 = ``delegate/drivers`` 的 ``_run_cli``（2 处成功路径）与
``_run_wrapper``（4 处：JSON 封装路径从 JSON 的 ``stdout`` 字段解析、raw
回退路径从原文解析——协议行内嵌 JSON 时同样被读出）。
"""

import json
import re
from collections.abc import Callable
from typing import Any

_USAGE_RE = re.compile(
    r"\[USAGE\]\s*turns=(\d+)"
    r"(?:\s+tokens=(\d+))?"
    r"(?:\s+source=(\w+))?"
    r"(?:\s+prompt=(\d+))?"
    r"(?:\s+completion=(\d+))?"
)


def parse_usage_line(stdout: str | None) -> dict[str, int] | None:
    """从 agent stdout 提取最后一条 ``[USAGE]`` 协议行，产出 usage dict。

    键名与 ``MaopResult.usage`` 合同一致（M3.1）：
    ``prompt_tokens`` / ``completion_tokens`` / ``total_tokens``。

    返回 ``None`` 表示无可信申报（调用方保持 ``usage=None`` 原语义，成本侧
    自然落到启发式）。多行输出取最后一条（agent 可能多轮打印，最后一条是
    最终权威；与 run_sim harness 的 matches[-1] 口径一致）。
    """
    if not stdout:
        return None
    matches = _USAGE_RE.findall(stdout)
    if not matches:
        return None
    _turns, tokens, _source, prompt, completion = matches[-1]
    usage: dict[str, int] = {}
    if prompt or completion:
        p, c = int(prompt or 0), int(completion or 0)
        usage["prompt_tokens"] = p
        usage["completion_tokens"] = c
        usage["total_tokens"] = p + c
    elif tokens:
        usage["total_tokens"] = int(tokens)
    return usage or None


# ── 原生 usage 出口解析（GAP-2 方案 A 之外的第二条取值链）────────────────
#
# 方案 A（``parse_usage_line``）读的是 agent 主动打印的 ``[USAGE]`` 协议行。
# 那是 MAOP 自定义的约定，只有配合它的 stub / 自研 agent 会输出；真实第三方
# CLI（copilot / codex / claude …）从不输出，因此生产环境该路径恒为 None，
# 成本侧只能退回 CJK 启发式（``tokens_source=estimated``）。本组函数改读
# CLI 自己的机器可读出口，不依赖任何约定。


def _copilot_usage(data: dict[str, Any]) -> dict[str, int] | None:
    """copilot ``--usage-output-file`` 的会话级 ``tokenDetails``。

    结构（v1.0.107 实测）::

        {"tokenDetails": {"input": {"tokenCount": 525},
                          "cache_read": {"tokenCount": 19328},
                          "cache_write": {"tokenCount": 0},
                          "output": {"tokenCount": 5}}}

    **prompt 口径**：copilot 的提示侧消耗 = 未缓存输入 + 缓存读 + 缓存写，
    与其 stderr 的 ``Tokens ↑ 19.9k`` 一致（525 + 19328 = 19853）。只取
    ``input`` 会低估 37 倍——那正是"看着像实测、其实是错的"陷阱。
    """
    details = data.get("tokenDetails")
    if not isinstance(details, dict):
        return None

    def _count(key: str) -> int:
        entry = details.get(key)
        if not isinstance(entry, dict):
            return 0
        value = entry.get("tokenCount")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return 0
        return max(int(value), 0)

    raw_input = _count("input")
    cache_read = _count("cache_read")
    cache_write = _count("cache_write")
    output = _count("output")
    prompt = raw_input + cache_read + cache_write
    if prompt == 0 and output == 0:
        return None
    return {
        "prompt_tokens": prompt,
        "completion_tokens": output,
        "total_tokens": prompt + output,
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
    }


_UsageFileParser = Callable[[dict[str, Any]], "dict[str, int] | None"]

_USAGE_FILE_PARSERS: dict[str, _UsageFileParser] = {
    "copilot": _copilot_usage,
}


def parse_usage_file(path: str | None, fmt: str = "") -> dict[str, int] | None:
    """解析 CLI 落盘的 usage JSON（``--usage-output-file`` 等原生出口）。

    ``fmt`` 由 agents.yaml 的 ``usage_format`` 声明，决定用哪个解析器；未声明
    或未注册的格式一律返回 None（调用方保持既有行为）。

    返回键与 :func:`parse_usage_line` 的契约一致，另加 ``cache_read_tokens``
    / ``cache_write_tokens`` 两个扩展键——它们是"token 节省"唯一可验证的
    指标（缓存命中率）；消费方按白名单取三个标准键，扩展键不影响既有聚合。

    任何异常（文件缺失、非 JSON、结构不符）都返回 None：宁可退回启发式，
    也不把 0 冒充实测。
    """
    if not path or not fmt:
        return None
    parser = _USAGE_FILE_PARSERS.get(fmt.strip().lower())
    if parser is None:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return parser(data)


# ── stdout JSONL 事件流解析（opencode ``run --format json``）────────────────
#
# 第三条取值链：CLI 的机器可读 stdout 事件流（前两条：原生 usage 文件、
# ``[USAGE]`` 协议行）。opencode 的 ``--format json`` 逐行输出事件 JSON，其中
# ``step_finish`` 事件带 ``part.tokens`` 与 ``part.cost``（opencode v2.6.7
# 2026-12-29 实测）::
#
#   {"type":"step_finish","part":{"type":"step-finish","tokens":{
#     "input":21062,"output":3,"reasoning":48,
#     "cache":{"read":1536,"write":0}},"cost":0}}
#
# **事件流里没有 model 名**——``cost`` 是 opencode 按自家价目表算的 USD（它
# 不认识的 provider 报 0）。模型名缺位时定价走 ``provider_cost_usd`` 兜底
# （见 ``delegation/pricing.py::usage_cost_usd``）。
#
# 同一次 run 的 JSONL 里还混着 step_start / text / retry 等事件；``text``
# 事件的 ``part.text`` 才是助手正文——``extract_stdout_text`` 用它把 stdout
# 还原成可展示文本（接在 ``drivers._run_cli`` 的 result.stdout 上）。


def _int_count(value: Any) -> int:
    """token 计数守卫：bool / 字符串 / 负数都不算。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(int(value), 0)


def _opencode_json_usage(stdout: str | None) -> dict[str, Any] | None:
    """opencode ``--format json`` 的 JSONL 事件流 → usage 快照。

    口径（与 copilot 一致）：
      - prompt = input + cache.read + cache.write（缓存读写计入提示侧消耗）
      - completion = output + reasoning（推理 token 按输出计费）
      - provider_cost_usd = 全部 step_finish 的 cost 之和（USD，CLI 自报）
    多 step（多轮 tool 调用）逐 step 累加；无 step_finish / 全零 → None
    （不冒充实测）。
    """
    if not stdout:
        return None
    t_in = t_out = t_reason = c_read = c_write = 0
    provider_cost = 0.0
    saw_cost = False
    seen_step = False
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:  # silent-ok: scan-continue — 非 JSON 行跳过（事件流混有普通日志行）
            continue
        if not isinstance(ev, dict) or ev.get("type") != "step_finish":
            continue
        part = ev.get("part")
        if not isinstance(part, dict):
            continue
        tokens = part.get("tokens")
        if not isinstance(tokens, dict):
            continue
        seen_step = True
        t_in += _int_count(tokens.get("input"))
        t_out += _int_count(tokens.get("output"))
        t_reason += _int_count(tokens.get("reasoning"))
        cache = tokens.get("cache")
        if isinstance(cache, dict):
            c_read += _int_count(cache.get("read"))
            c_write += _int_count(cache.get("write"))
        raw_cost = part.get("cost")
        if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool):
            saw_cost = True
            provider_cost += max(float(raw_cost), 0.0)
    if not seen_step:
        return None
    prompt = t_in + c_read + c_write
    completion = t_out + t_reason
    if prompt == 0 and completion == 0:
        return None
    usage: dict[str, Any] = {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "cache_read_tokens": c_read,
        "cache_write_tokens": c_write,
    }
    if saw_cost:
        usage["provider_cost_usd"] = round(provider_cost, 6)
    return usage


def _opencode_json_text(stdout: str | None) -> str | None:
    """opencode JSONL 事件流里 ``text`` 事件的正文拼接（无 text → None）。"""
    if not stdout:
        return None
    texts: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:  # silent-ok: scan-continue — 非 JSON 行跳过（事件流混有普通日志行）
            continue
        if not isinstance(ev, dict) or ev.get("type") != "text":
            continue
        part = ev.get("part")
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            texts.append(part["text"])
    return "\n".join(texts) if texts else None


def _cline_json_usage(stdout: str | None) -> dict[str, Any] | None:
    """cline ``--json`` 事件流 → usage（含 model 名与 CLI 自报 cost）。

    事件流最后一条 ``type=run_result`` 事件带：
        "usage": {"inputTokens": N, "outputTokens": N,
                  "cacheReadTokens": N, "cacheWriteTokens": N, "totalCost": 0}
        "model": {"id": "deepseek/deepseek-v4.1-flash-1214-free",
                  "provider": "tokenrouter"}
        "text": <助手正文>
    口径（与 opencode/copilot 一致）：
      - prompt = inputTokens + cacheReadTokens + cacheWriteTokens
      - completion = outputTokens
      - provider_cost_usd = totalCost
      - model = model.id（cline 事件流**带 model 名**——opencode/kilo
        不带，这是 cline 独有，可直接进 models.yaml 定价查找）
    多 run_result 取最后一条（最终权威）；无 run_result → None。
    """
    if not stdout:
        return None
    run_result = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:  # silent-ok: scan-continue — 非 JSON 行跳过
            continue
        if isinstance(ev, dict) and ev.get("type") == "run_result":
            run_result = ev
    if run_result is None:
        return None
    usage = run_result.get("usage")
    if not isinstance(usage, dict):
        return None
    t_in = _int_count(usage.get("inputTokens"))
    t_out = _int_count(usage.get("outputTokens"))
    c_read = _int_count(usage.get("cacheReadTokens"))
    c_write = _int_count(usage.get("cacheWriteTokens"))
    prompt = t_in + c_read + c_write
    completion = t_out
    if prompt == 0 and completion == 0:
        return None
    result: dict[str, Any] = {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "cache_read_tokens": c_read,
        "cache_write_tokens": c_write,
    }
    total_cost = usage.get("totalCost")
    if isinstance(total_cost, (int, float)) and not isinstance(total_cost, bool):
        result["provider_cost_usd"] = round(float(total_cost), 6)
    model = run_result.get("model")
    if isinstance(model, dict) and isinstance(model.get("id"), str) and model["id"]:
        result["model"] = model["id"]
    return result


def _cline_json_text(stdout: str | None) -> str | None:
    """cline JSONL 事件流里最后一条 ``run_result`` 的 ``text`` 正文。"""
    if not stdout:
        return None
    text = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:  # silent-ok: scan-continue — 非 JSON 行跳过
            continue
        if not isinstance(ev, dict) or ev.get("type") != "run_result":
            continue
        candidate = ev.get("text")
        if isinstance(candidate, str):
            text = candidate
    return text


def _codebuddy_json_usage(stdout: str | None) -> dict[str, Any] | None:
    """codebuddy ``--output-format json`` 的 JSON 数组 → usage。

    顶层是一条消息数组（Claude Code 式）：
    - 最后一条 ``type=result`` 消息带 ``usage{input_tokens,
      output_tokens,cache_read_input_tokens,cache_creation_input_tokens}``
      与 ``total_cost_usd``；
    - model 名在最后一条 assistant 消息的 ``providerData.model``
      （result 消息本身不带 model）。
    口径：prompt = input + cache_read + cache_creation（与 copilot/
    opencode/cline 一致）；completion = output。
    """
    if not stdout:
        return None
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    usage = None
    total_cost = None
    model = None
    for m in data:
        if not isinstance(m, dict):
            continue
        mtype = m.get("type")
        if mtype == "result":
            usage = m.get("usage")
            total_cost = m.get("total_cost_usd")
        elif (
            mtype == "message"
            and m.get("role") == "assistant"
            and isinstance(m.get("providerData"), dict)
        ):
            candidate = m["providerData"].get("model")
            if isinstance(candidate, str) and candidate:
                model = candidate
    if not isinstance(usage, dict):
        return None
    t_in = _int_count(usage.get("input_tokens"))
    c_read = _int_count(usage.get("cache_read_input_tokens"))
    c_write = _int_count(usage.get("cache_creation_input_tokens"))
    t_out = _int_count(usage.get("output_tokens"))
    prompt = t_in + c_read + c_write
    if prompt == 0 and t_out == 0:
        return None
    result: dict[str, Any] = {
        "prompt_tokens": prompt,
        "completion_tokens": t_out,
        "total_tokens": prompt + t_out,
        "cache_read_tokens": c_read,
        "cache_write_tokens": c_write,
    }
    if isinstance(total_cost, (int, float)) and not isinstance(total_cost, bool):
        result["provider_cost_usd"] = round(float(total_cost), 6)
    if model:
        result["model"] = model
    return result


def _codebuddy_json_text(stdout: str | None) -> str | None:
    """codebuddy JSON 数组里最后一条 ``result`` 消息的 ``result`` 正文。"""
    if not stdout:
        return None
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    text = None
    for m in data:
        if isinstance(m, dict) and m.get("type") == "result":
            candidate = m.get("result")
            if isinstance(candidate, str):
                text = candidate
    return text


_STDOUT_USAGE_PARSERS: dict[str, Callable[[str | None], dict[str, Any] | None]] = {
    "opencode_json": _opencode_json_usage,
    "cline_json": _cline_json_usage,
    "codebuddy_json": _codebuddy_json_usage,
}
_STDOUT_TEXT_EXTRACTORS: dict[str, Callable[[str | None], str | None]] = {
    "opencode_json": _opencode_json_text,
    "cline_json": _cline_json_text,
    "codebuddy_json": _codebuddy_json_text,
}


def parse_stdout_usage(stdout: str | None, fmt: str = "") -> dict[str, Any] | None:
    """按声明格式解析 stdout 事件流里的 usage（未注册格式 / 无匹配 → None）。"""
    parser = _STDOUT_USAGE_PARSERS.get((fmt or "").strip().lower())
    if parser is None:
        return None
    return parser(stdout)


def extract_stdout_text(stdout: str | None, fmt: str = "") -> str | None:
    """按声明格式从 stdout 事件流取出可展示正文（非事件流格式 → None）。"""
    extractor = _STDOUT_TEXT_EXTRACTORS.get((fmt or "").strip().lower())
    if extractor is None:
        return None
    return extractor(stdout)


def is_stdout_usage_format(fmt: str) -> bool:
    """该 usage 格式是否从 stdout 事件流解析（而非 ``{usage_file}`` 落盘文件）。"""
    return (fmt or "").strip().lower() in _STDOUT_USAGE_PARSERS
