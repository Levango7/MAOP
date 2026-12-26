"""ADR index integrity gate — docs/adr 文件与索引必须双向一致。

Why (2026-12-27): 三处已发生的真实漂移都不在既有门禁的判定范围内
（``check_docs_consistency.py`` 只查路径/计数/表格列数，不查 ADR 索引）:

* ``docs/adr/README.md`` 漏收 029 / 030 两篇已存在的 ADR；
* ``docs/README.md`` 仍写「ADR 001–021」，而实际最大编号已是 032；
* ``docs/adr/`` 里曾有两份 022 前缀文件（ADR 正文 + 配套实施方案），编号冲突无人发现。

判定（全部 fail closed；任何一条不满足即 exit 1）:

1. ``docs/adr/*.md``（除 ``README.md``）文件名必须是 ``NNN-slug.md``，编号唯一；
2. 每个 ADR 文件在 ``docs/adr/README.md`` 的表格里有一行，且链接目标就是该文件；
3. README 表格里每个链接目标都在 ``docs/adr/`` 下存在，且行内编号与文件名编号一致；
4. ``min..max`` 之间缺失的编号必须在 README 正文里被显式说明（直接写出该编号，
   或写成一个范围如 ``024–028``）——静默缺号即失败；
5. ``docs/README.md`` 的 ADR 范围表述（如 ``ADR 001–032``）必须与 ``docs/adr/``
   实际的最小/最大编号相等，防止再出现「ADR 001–021」式的陈旧范围。

用法::

    python scripts/check_adr_index.py
    python scripts/check_adr_index.py --adr-dir ... --adr-readme ... --docs-readme ...
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
ADR_DIR = REPO_ROOT / "docs" / "adr"
ADR_README = ADR_DIR / "README.md"
DOCS_README = REPO_ROOT / "docs" / "README.md"

_FILE_RE = re.compile(r"^(\d{3})-(.+)\.md$")
_ROW_RE = re.compile(r"^\|\s*\[(\d{3})\]\(([^)]+)\)")
_RANGE_RE = re.compile(r"(\d{3})\s*[–—-]\s*(\d{3})")
_DOCS_README_RANGE_RE = re.compile(r"ADR\s+(\d{3})\s*[–—-]\s*(\d{3})")


def scan_adr_files(adr_dir: pathlib.Path) -> tuple[dict[int, str], list[str]]:
    """Return ({number: filename}, issues) for ``NNN-slug.md`` files in *adr_dir*."""
    files: dict[int, str] = {}
    issues: list[str] = []
    if not adr_dir.is_dir():
        return files, [f"ADR 目录不存在: {adr_dir}"]
    for path in sorted(adr_dir.glob("*.md")):
        if path.name == "README.md":
            continue
        m = _FILE_RE.match(path.name)
        if not m:
            issues.append(f"ADR 目录下有不符合 NNN-slug.md 命名的文件: {path.name}")
            continue
        num = int(m.group(1))
        if num in files:
            issues.append(f"ADR 编号重复: {num:03d} → {files[num]} / {path.name}")
            continue
        files[num] = path.name
    return files, issues


def scan_index(adr_readme: pathlib.Path) -> tuple[dict[int, str], list[str]]:
    """Parse the index table in *adr_readme* into {number: link target}."""
    rows: dict[int, str] = {}
    issues: list[str] = []
    if not adr_readme.is_file():
        return rows, [f"ADR 索引不存在: {adr_readme}"]
    lines = adr_readme.read_text(encoding="utf-8").splitlines()
    for lineno, line in enumerate(lines, 1):
        m = _ROW_RE.match(line)
        if not m:
            continue
        num, target = int(m.group(1)), m.group(2).strip()
        if num in rows:
            issues.append(f"docs/adr/README.md:{lineno}: ADR 编号在索引表里重复: {num:03d}")
            continue
        rows[num] = target
    return rows, issues


def _explained_gaps(readme_text: str) -> set[int]:
    """Numbers the README explains: expanded ranges (024–028) + bare NNN tokens."""
    explained: set[int] = set()
    for m in _RANGE_RE.finditer(readme_text):
        a, b = int(m.group(1)), int(m.group(2))
        if a <= b and b - a < 100:
            explained.update(range(a, b + 1))
    for m in re.finditer(r"(?<!\d)(\d{3})(?!\d)", readme_text):
        explained.add(int(m.group(1)))
    return explained


def check(
    adr_dir: pathlib.Path | None = None,
    adr_readme: pathlib.Path | None = None,
    docs_readme: pathlib.Path | None = None,
) -> list[str]:
    """Return a list of human-readable issues (empty = consistent)."""
    adr_dir = adr_dir or ADR_DIR
    adr_readme = adr_readme or (adr_dir / "README.md")
    docs_readme = docs_readme or DOCS_README
    issues: list[str] = []

    files, file_issues = scan_adr_files(adr_dir)
    issues += file_issues
    rows, row_issues = scan_index(adr_readme)
    issues += row_issues
    if not files:
        return issues or [f"未找到任何 ADR 文件: {adr_dir}"]

    readme_text = adr_readme.read_text(encoding="utf-8") if adr_readme.is_file() else ""

    # 2. file → index row（精确到文件名）
    for num, name in sorted(files.items()):
        target = rows.get(num)
        if target is None:
            issues.append(
                f"ADR {num:03d} 存在文件 {name}，但未收录进 docs/adr/README.md 索引表"
            )
        elif target != name:
            issues.append(f"ADR {num:03d} 的索引链接 {target} 与文件 {name} 不一致")

    # 3. index row → file exists
    for num, target in sorted(rows.items()):
        if num not in files:
            issues.append(
                f"docs/adr/README.md 索引行 ADR {num:03d} → {target} 指向的文件不存在"
            )

    # 4. gaps must be explained in README text
    nums = sorted(files)
    explained = _explained_gaps(readme_text)
    for n in range(nums[0], nums[-1] + 1):
        if n not in files and n not in explained:
            issues.append(
                f"ADR 编号 {n:03d} 缺失且未在 docs/adr/README.md 里说明"
                "（直接写出编号，或写范围如 024–028）"
            )

    # 5. docs/README.md range statement must equal [min, max]
    if not docs_readme.is_file():
        issues.append(f"docs 索引不存在: {docs_readme}")
    else:
        text = docs_readme.read_text(encoding="utf-8")
        ranges = _DOCS_README_RANGE_RE.findall(text)
        if not ranges:
            issues.append(
                "docs/README.md 未找到 ADR 范围表述（应写作「ADR 001–032」这类形式）"
            )
        for a_s, b_s in ranges:
            if (int(a_s), int(b_s)) != (nums[0], nums[-1]):
                issues.append(
                    f"docs/README.md 的 ADR 范围写作 ADR {a_s}–{b_s}，"
                    f"但 docs/adr/ 实际编号范围是 {nums[0]:03d}–{nums[-1]:03d}"
                )

    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ADR index integrity gate")
    parser.add_argument("--adr-dir", type=pathlib.Path, default=None)
    parser.add_argument("--adr-readme", type=pathlib.Path, default=None)
    parser.add_argument("--docs-readme", type=pathlib.Path, default=None)
    args = parser.parse_args(argv)

    adr_dir = args.adr_dir or ADR_DIR
    adr_readme = args.adr_readme or (adr_dir / "README.md")
    docs_readme = args.docs_readme or DOCS_README

    issues = check(adr_dir, adr_readme, docs_readme)
    if issues:
        print(f"FAIL: ADR 索引发现 {len(issues)} 处不一致：")
        for issue in issues:
            print(f"  - {issue}")
        return 1
    print("OK: ADR index consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
