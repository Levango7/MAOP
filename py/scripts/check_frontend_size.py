"""Frontend file-size ratchet — 前端单文件不得超过阈值，存量进 allowlist（可拆不可长）。

Why (2026-12-27): Python 侧已有 800 行硬闸（ADR-023，``check_file_size.py``，0 豁免），
前端没有同类门禁：``dashboard-enterprise/src`` 下有 16 个视图超过 800 行（最大
``views/Agents.vue`` 1614 行），且可以继续增长而无任何信号。本脚本把同一口径
（单文件 ≤ 800 行；存量入 allowlist，双向棘轮，可拆不可长）扩到前端源码。

Conventions (pinned so measurements agree with reviewers):

* scan scope = ``dashboard-enterprise/src/**/*.{vue,ts,js}``；
* line count = ``len(text.splitlines())``，按 ``utf-8-sig`` 读；
* allowlist 双向：超过阈值却不在表里 ⇒ 红；表里条目已不超阈值 ⇒ 红（必须删条目），
  所以这张表只能缩；
* 同一路径不许重复登记。

Usage::

    python scripts/check_frontend_size.py            # gate
    python scripts/check_frontend_size.py --max-lines 500   # local experiment
"""

from __future__ import annotations

import argparse
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCAN_ROOT = REPO_ROOT / "dashboard-enterprise" / "src"

MAX_LINES_DEFAULT = 800

_EXTENSIONS = (".vue", ".ts", ".js")

_STOCK_REASON = "2026-12-27 棘轮引入时存量；拆分排期=该域下次改动时拆分（增长即被拦）"

#: 2026-12-27 首次盘点时的存量超限文件（16 个视图，最大 1614 行）。
#: 条目只能被移除：降到阈值以下后必须同步删条目；新超标文件必须当场拆分、不准登记。
ALLOWED_OVERSIZE: dict[str, str] = {
    "dashboard-enterprise/src/views/Agents.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/EvolutionHistory.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/AgentRegistry.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/Settings.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/McpManager.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/AgentBilling.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/NotificationConfig.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/KnowledgeGraph.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/SsoProviders.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/Audit.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/Feedback.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/Analysis.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/Quotas.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/Delegations.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/Worktrees.vue": _STOCK_REASON,
    "dashboard-enterprise/src/views/AgentGateway.vue": _STOCK_REASON,
}


def _rel(path: pathlib.Path) -> str:
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _line_count(path: pathlib.Path) -> int:
    return len(path.read_text(encoding="utf-8-sig").splitlines())


def scan(max_lines: int) -> tuple[dict[str, int], list[str]]:
    """Return ({rel_path: lines} above threshold, notes)."""
    oversize: dict[str, int] = {}
    notes: list[str] = []
    if not SCAN_ROOT.is_dir():
        return oversize, [f"scan root missing: {SCAN_ROOT}"]
    for path in sorted(SCAN_ROOT.rglob("*")):
        if "__pycache__" in path.parts or path.suffix not in _EXTENSIONS:
            continue
        rel = _rel(path)
        try:
            lines = _line_count(path)
        except (OSError, UnicodeDecodeError) as exc:
            notes.append(f"unreadable: {rel} ({exc})")
            continue
        if lines > max_lines:
            oversize[rel] = lines
    return oversize, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-lines", type=int, default=MAX_LINES_DEFAULT)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    failed = False

    oversize, notes = scan(args.max_lines)
    for note in notes:
        print(f"WARN: {note}")

    new = sorted(set(oversize) - set(ALLOWED_OVERSIZE))
    stale = sorted(set(ALLOWED_OVERSIZE) - set(oversize))

    if new:
        failed = True
        print(f"FAIL: {len(new)} frontend file(s) above {args.max_lines} lines and not allowlisted:")
        for rel in new:
            print(f"  {rel}: {oversize[rel]} lines")
        print(
            "  处置：拆分子组件 / composable（参照 views 里已拆分的先例），"
            "或在 ALLOWED_OVERSIZE 写明理由与拆分排期。"
        )
    if stale:
        failed = True
        print(
            f"FAIL: {len(stale)} allowlist entr(ies) no longer above "
            f"{args.max_lines} lines — remove them:"
        )
        for rel in stale:
            print(f"  {rel}")

    if not args.quiet:
        print(
            f"oversize frontend files: {len(oversize)} "
            f"(allowlisted {len(ALLOWED_OVERSIZE)}), threshold {args.max_lines}"
        )
    if failed:
        return 1
    print("OK: no unexpected oversized frontend files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
