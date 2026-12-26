"""Frontend file-size ratchet — 前端 800 行硬闸 + 存量 allowlist 双向棘轮。

门禁脚本: ``py/scripts/check_frontend_size.py``（CI ``docs-gate`` 作业）。
每条判据都用合成违规做变异自证，最后对真实树断言当前通过。
"""

from __future__ import annotations

import pathlib
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
SCRIPT_DIR = REPO / "py" / "scripts"
CI = REPO / ".github" / "workflows" / "ci.yml"

sys.path.insert(0, str(SCRIPT_DIR))
import check_frontend_size as cfs


@pytest.fixture()
def fe_root(tmp_path, monkeypatch):
    src = tmp_path / "src" / "views"
    src.mkdir(parents=True)
    monkeypatch.setattr(cfs, "SCAN_ROOT", tmp_path / "src")
    monkeypatch.setattr(cfs, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(cfs, "ALLOWED_OVERSIZE", {})
    return tmp_path / "src"


def _write(path: pathlib.Path, lines: int) -> None:
    path.write_text(
        "\n".join(f"<template>{i}</template>" for i in range(lines)), encoding="utf-8"
    )


def test_oversize_vue_is_detected(fe_root, capsys):
    _write(fe_root / "views" / "Big.vue", 50)
    oversize, notes = cfs.scan(max_lines=10)
    assert oversize == {"src/views/Big.vue": 50}
    assert notes == []
    assert cfs.main(["--max-lines", "10", "--quiet"]) == 1


def test_non_js_assets_are_ignored(fe_root):
    (fe_root / "views" / "style.css").write_text(
        "\n".join("a{}" for _ in range(50)), encoding="utf-8"
    )
    _write(fe_root / "views" / "Small.vue", 3)
    oversize, _ = cfs.scan(max_lines=10)
    assert oversize == {}


def test_allowlist_allows_listed_file(fe_root, monkeypatch):
    _write(fe_root / "views" / "Big.vue", 50)
    monkeypatch.setattr(cfs, "ALLOWED_OVERSIZE", {"src/views/Big.vue": "存量"})
    assert cfs.main(["--max-lines", "10", "--quiet"]) == 0


def test_allowlist_is_bidirectional(fe_root, monkeypatch):
    _write(fe_root / "views" / "Small.vue", 3)
    monkeypatch.setattr(cfs, "ALLOWED_OVERSIZE", {"src/views/Small.vue": "stale"})
    assert cfs.main(["--max-lines", "10", "--quiet"]) == 1


def test_real_tree_passes_frontend_size_gate():
    assert cfs.main(["--quiet"]) == 0


def test_real_tree_oversize_frontend_files_are_all_allowlisted():
    oversize, _ = cfs.scan(cfs.MAX_LINES_DEFAULT)
    assert sorted(oversize) == sorted(cfs.ALLOWED_OVERSIZE)
    assert len(oversize) >= 1


def test_frontend_size_gate_is_wired_into_ci_docs_gate_job():
    text = CI.read_text(encoding="utf-8")
    assert "scripts/check_frontend_size.py" in text
    job = text.split("Docs consistency gate", 1)[1].split("\n  # ── Test", 1)[0]
    assert "check_frontend_size.py" in job
