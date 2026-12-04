"""依赖约束守卫：已知坏版本必须被 pyproject 显式排除。

2026-12-04 事件：opentelemetry-api 1.46.0 把 ``opentelemetry._logs.get_logger``
的位置参数改成 keyword-only（``(name, *, version, schema_url, ...)``），而
fastapi 0.162.x 的 telemetry 中间件仍按 ``get_logger("fastapi", __version__,
provider, schema_url=...)`` 调用 ⇒ 启用 telemetry 的每个请求都 TypeError；
fastapi 的依赖不设上界，任何 ``pip install`` 都会实时解析到坏版本。1.46.1
已回滚为兼容签名。pyproject 用 ``!=1.46.0`` 排除坏版本——本测试用
``packaging`` **真解析**约束（不是子串断言），防止该排除被无意删除后
CI 与真实用户再次落进坏窗口。
"""
from __future__ import annotations

import re
from pathlib import Path

from packaging.requirements import Requirement

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def _base_dependencies() -> list[str]:
    text = PYPROJECT.read_text(encoding="utf-8")
    start = re.search(r"^dependencies\s*=\s*\[\n", text, re.MULTILINE)
    assert start, "pyproject.toml 里找不到 [project].dependencies"
    rest = text[start.end():]
    end = re.search(r"^\]", rest, re.MULTILINE)
    assert end, "dependencies 数组没有闭合"
    return re.findall(r'"([^"]+)"', rest[: end.start()])


def _requirement(name: str) -> Requirement:
    matches = [d for d in _base_dependencies() if Requirement(d).name.lower() == name]
    assert matches, f"pyproject.toml dependencies 里找不到 {name}"
    return Requirement(matches[0])


def test_opentelemetry_bad_release_is_excluded() -> None:
    spec = _requirement("opentelemetry-api").specifier
    assert not spec.contains("1.46.0"), (
        "opentelemetry-api 1.46.0 必须被排除：_logs.get_logger 在该版本改为 "
        "keyword-only，fastapi 0.162.x telemetry 按位置参数调用会 TypeError"
    )
    # 坏窗口两侧都必须仍然可解析：1.45.2（事件前锁版）与 1.46.1（上游回滚版）。
    assert spec.contains("1.45.2")
    assert spec.contains("1.46.1")
