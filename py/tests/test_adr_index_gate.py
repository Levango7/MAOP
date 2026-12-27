"""ADR index integrity gate — 文件↔索引双向一致、编号唯一、缺口须说明、范围须同步。

门禁脚本: ``py/scripts/check_adr_index.py``（CI ``docs-gate`` 作业）。
每条判据都用一个合成违规做变异自证（改坏必红），最后对真实树断言当前通过。
"""

from __future__ import annotations

import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
SCRIPT_DIR = REPO / "py" / "scripts"
CI = REPO / ".github" / "workflows" / "ci.yml"

sys.path.insert(0, str(SCRIPT_DIR))
import check_adr_index as cai


def _fixture(
    tmp_path: pathlib.Path,
    adr_files: list[str],
    rows: list[str],
    docs_range: str = "ADR 001–003",
    readme_extra: str = "",
) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    """Build an ADR dir + index README + docs/README, return the three paths."""
    adr_dir = tmp_path / "adr"
    adr_dir.mkdir()
    for name in adr_files:
        (adr_dir / name).write_text(f"# {name}\n", encoding="utf-8")
    table = "\n".join(["| ADR | 标题 | 状态 |", "|-----|------|------|", *rows])
    readme = adr_dir / "README.md"
    readme.write_text(f"# ADR\n\n{table}\n\n{readme_extra}", encoding="utf-8")
    docs_readme = tmp_path / "docs-README.md"
    docs_readme.write_text(
        f"| [架构决策记录](./adr/README.md) | {docs_range}，含关键决策 |\n",
        encoding="utf-8",
    )
    return adr_dir, readme, docs_readme


def _issues(adr_dir, readme, docs_readme) -> list[str]:
    return cai.check(adr_dir, readme, docs_readme)


# ── 正向：干净夹具通过 ──────────────────────────────────────────


def test_clean_fixture_passes(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md", "002-b.md", "003-c.md"],
        [
            "| [001](001-a.md) | A | Accepted |",
            "| [002](002-b.md) | B | Accepted |",
            "| [003](003-c.md) | C | Accepted |",
        ],
    )
    assert _issues(adr_dir, readme, docs_readme) == []


# ── 反向：每条判据都要有「改坏必红」的自证 ──────────────────────


def test_adr_file_missing_from_index_is_flagged(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md", "002-b.md"],
        ["| [001](001-a.md) | A | Accepted |"],
        docs_range="ADR 001–002",
    )
    issues = _issues(adr_dir, readme, docs_readme)
    assert any("002" in i and "未收录" in i for i in issues), issues


def test_index_row_pointing_to_missing_file_is_flagged(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md"],
        [
            "| [001](001-a.md) | A | Accepted |",
            "| [002](002-ghost.md) | Ghost | Accepted |",
        ],
        docs_range="ADR 001–001",
    )
    issues = _issues(adr_dir, readme, docs_readme)
    assert any("002-ghost.md" in i and "不存在" in i for i in issues), issues


def test_duplicate_number_is_flagged(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md", "001-b.md"],
        ["| [001](001-a.md) | A | Accepted |"],
        docs_range="ADR 001–001",
    )
    issues = _issues(adr_dir, readme, docs_readme)
    assert any("编号重复" in i for i in issues), issues


def test_malformed_filename_is_flagged(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md", "batch1-plan.md"],
        ["| [001](001-a.md) | A | Accepted |"],
        docs_range="ADR 001–001",
    )
    issues = _issues(adr_dir, readme, docs_readme)
    assert any("batch1-plan.md" in i and "命名" in i for i in issues), issues


def test_unexplained_gap_number_is_flagged(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md", "004-d.md"],
        [
            "| [001](001-a.md) | A | Accepted |",
            "| [004](004-d.md) | D | Accepted |",
        ],
        docs_range="ADR 001–004",
    )
    issues = _issues(adr_dir, readme, docs_readme)
    assert any("002" in i or "003" in i for i in issues), issues


def test_gap_explained_by_range_in_readme_is_allowed(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md", "004-d.md"],
        [
            "| [001](001-a.md) | A | Accepted |",
            "| [004](004-d.md) | D | Accepted |",
        ],
        docs_range="ADR 001–004",
        readme_extra="## 编号说明\n\n- **002–003** 从未落盘（历史计划）。\n",
    )
    assert _issues(adr_dir, readme, docs_readme) == []


def test_docs_readme_range_mismatch_is_flagged(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md", "002-b.md"],
        [
            "| [001](001-a.md) | A | Accepted |",
            "| [002](002-b.md) | B | Accepted |",
        ],
        docs_range="ADR 001–021",
    )
    issues = _issues(adr_dir, readme, docs_readme)
    assert any("ADR 001–021" in i and "001–002" in i for i in issues), issues


def test_docs_readme_without_range_statement_is_flagged(tmp_path):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md"],
        ["| [001](001-a.md) | A | Accepted |"],
        docs_range="架构决策记录",
    )
    issues = _issues(adr_dir, readme, docs_readme)
    assert any("未找到 ADR 范围表述" in i for i in issues), issues


# ── CLI 与真实树 ─────────────────────────────────────────────────


def test_cli_exit_codes(tmp_path, capsys):
    adr_dir, readme, docs_readme = _fixture(
        tmp_path,
        ["001-a.md"],
        ["| [001](001-a.md) | A | Accepted |"],
        docs_range="ADR 001–001",
    )
    argv = ["--adr-dir", str(adr_dir), "--adr-readme", str(readme),
            "--docs-readme", str(docs_readme)]
    assert cai.main(argv) == 0
    assert "OK: ADR index consistent" in capsys.readouterr().out

    # 改坏：加一个未收录的 ADR 文件
    (adr_dir / "002-b.md").write_text("# b\n", encoding="utf-8")
    assert cai.main(argv) == 1
    assert "FAIL" in capsys.readouterr().out


def test_real_repo_adr_index_is_consistent():
    """真实树：docs/adr 文件 ↔ docs/adr/README.md ↔ docs/README.md 当前一致。"""
    assert cai.check() == []


def test_adr_index_gate_is_wired_into_ci_docs_gate_job():
    text = CI.read_text(encoding="utf-8")
    assert "scripts/check_adr_index.py" in text
    job = text.split("Docs consistency gate", 1)[1].split("\n  # ── Test", 1)[0]
    assert "check_adr_index.py" in job
