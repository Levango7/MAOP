#!/usr/bin/env python3
"""Nightly 记账口径（T2.3）：把「infra 取消」与「测试真红」分开算。

为什么需要：ROADMAP T2.3 的验收是「连续 7 天 nightly 零假红」。但夜里的红有三种，
在 run 级结论里长得一样（都是红）：

1. **测试真红**：某条腿实际执行了 pytest 并失败（或实际执行后超时/取消）。
2. **infra 取消**：腿**从未拿到 runner** 就被取消（GitHub macOS 池排队抽签；
   2026-12-14 / 12-11 / 12-09 实测形态：`runner_name` 空、`steps` 空）。
3. 其它作业（slow-suite / full-e2e 等）同样按上面两类归类。

口径：

- **FAIL**：任何一条腿「实际执行过且失败/超时/取消」，或有未知结论/未结算。
- **INFRA-PARTIAL**：没有 FAIL，但有腿从未拿到 runner 就被取消——这些腿**未验证**
  （不代表通过），列表明写。
- **PASS**：全部执行并成功/按设计跳过。

退出码：PASS=0，INFRA-PARTIAL=0（带 warning；T2.3 的「零假红」指这一类——**真跑过的
腿零失败**），FAIL=1。INFRA-PARTIAL 之所以仍返回 0：它不是"通过"，而是"本轮没有测试
层面的红灯"；未执行腿在输出与 check summary 里逐条列出，不掩盖。

用法（nightly.yml 的 verdict 作业）::

    python py/scripts/nightly_verdict.py --repo "$GITHUB_REPOSITORY" --run-id "$GITHUB_RUN_ID"
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request

SELF_NAME = "Nightly verdict (infra vs test)"
PASS, INFRA, FAIL = "PASS", "INFRA-PARTIAL", "FAIL"
_FAILURE_CONCLUSIONS = frozenset({"failure", "timed_out", "action_required"})


def classify(jobs: list[dict], *, self_name: str = SELF_NAME) -> dict:
    """按「执行过/没执行过」把作业折成三类，返回分类结果（纯函数）。"""
    failed: list[str] = []
    infra_cancelled: list[str] = []
    ran_then_cancelled: list[str] = []
    ok = 0
    skipped = 0

    for job in jobs:
        name = str(job.get("name") or "")
        if name == self_name:
            continue
        conclusion = str(job.get("conclusion") or "")
        if conclusion == "success":
            ok += 1
        elif conclusion == "skipped":
            skipped += 1
        elif conclusion in _FAILURE_CONCLUSIONS:
            failed.append(name)
        elif conclusion == "cancelled":
            runner = str(job.get("runner_name") or "")
            steps = job.get("steps") or []
            if runner and steps:
                # 真跑过才被取消（典型=超时）：这是真实问题，不是 infra。
                ran_then_cancelled.append(name)
            else:
                infra_cancelled.append(name)
        else:
            # 未知结论 / 空结论（未结算）⇒ 白名单外一律按失败方向处理。
            failed.append(f"{name} ({conclusion or 'no-conclusion'})")

    if failed or ran_then_cancelled:
        verdict = FAIL
    elif infra_cancelled:
        verdict = INFRA
    else:
        verdict = PASS
    return {
        "verdict": verdict,
        "ok": ok,
        "skipped": skipped,
        "failed": failed,
        "ran_then_cancelled": ran_then_cancelled,
        "infra_cancelled": infra_cancelled,
    }


def fetch_jobs(repo: str, run_id: str, token: str | None, timeout: int = 20) -> list[dict]:
    """读本 run 的作业列表（默认 GITHUB_TOKEN，需 actions: read）。"""
    if not token:
        raise RuntimeError("没有可用 token（GITHUB_TOKEN 未注入）")
    jobs: list[dict] = []
    page = 1
    while True:
        url = f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/jobs?per_page=100&page={page}"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "maop-nightly-verdict",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.load(resp)
        batch = body.get("jobs") or []
        jobs.extend(batch)
        if len(batch) < 100:
            return jobs
        page += 1


def render(report: dict) -> str:
    lines = [f"nightly verdict: {report['verdict']}"]
    lines.append(f"  ok={report['ok']} skipped={report['skipped']}")
    if report["failed"]:
        lines.append("  实际执行后失败：" + ", ".join(report["failed"]))
    if report["ran_then_cancelled"]:
        lines.append("  实际执行后被取消（超时等）：" + ", ".join(report["ran_then_cancelled"]))
    if report["infra_cancelled"]:
        lines.append("  未拿到 runner 被取消（未验证，不代表通过）：" + ", ".join(report["infra_cancelled"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="nightly 记账口径：infra 取消 vs 测试真红")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    ap.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    args = ap.parse_args(argv)
    if not args.repo or not args.run_id:
        print("::error title=nightly verdict::缺少 --repo/--run-id（非 Actions 环境？）")
        return 1
    try:
        jobs = fetch_jobs(args.repo, args.run_id, args.token)
    except (urllib.error.HTTPError, urllib.error.URLError, RuntimeError, TypeError, ValueError) as exc:
        print(f"::error title=nightly verdict::读取本 run 作业列表失败：{exc}")
        return 1
    report = classify(jobs)
    text = render(report)
    print(text)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("### Nightly verdict\n\n```\n" + text + "\n```\n")
    if report["verdict"] == FAIL:
        print("::error title=nightly verdict::存在实际执行后的失败/超时——这是真红。")
        return 1
    if report["verdict"] == INFRA:
        print(
            "::warning title=nightly verdict::有腿未拿到 runner 被取消（未验证）；"
            "T2.3 口径下本轮不计为测试假红。"
        )
        return 0
    print("::notice title=nightly verdict::全部腿执行通过（skipped 按设计）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
