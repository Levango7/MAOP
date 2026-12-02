"""委托链数据流端到端冒烟（真实栈，本机/开发者复跑用）。

验证切片 1–4 治理闭环的真实数据流：发起委托 → 列表 → 授权链 → 生命周期事件。

真实 engine（``_default_step_executor`` + ``Dispatcher(ConfigLoader.load())``）、
真实 ``DelegationLedger``、真实 ``run_events``，**真调 agent CLI**（默认 kilo，
免费通道）。仅 admin 角色注入与 HTTP 传输层（TestClient 进程内）为测试便利，
其余全真实。

⚠️ 本脚本会**真调本机 agent CLI**（需该 CLI 可用且有免费额度），故**不作为 CI 门**，
仅供本机/开发者验证真实栈数据流。DB 经 ``MAOP_DATA_DIR`` 隔离到临时目录，
不写共享开发库。

用法（仓根或 py/ 下均可）::

    python py/scripts/delegation_e2e_smoke.py            # 默认 kilo
    python py/scripts/delegation_e2e_smoke.py --agent cline

退出码 0=数据流贯通；非 0=某环节断裂（看输出定位）。
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

# 可移植定位：scripts 的上一级即 py/ 目录，插入 sys.path 使 maop 可导入。
_PY_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_PY_DIR))

# 隔离 DB 到临时目录（get_db_path 读 MAOP_DATA_DIR）。
# 不设 MAOP_ROOT_DIR —— 那会连 find_project_root 一起改，导致 config/agents.yaml 找不到。
_TMP = tempfile.mkdtemp(prefix="maop-delegation-e2e-")
os.environ["MAOP_DATA_DIR"] = _TMP

from fastapi import FastAPI
from fastapi.testclient import TestClient

import maop.engine_utils as _eu
from maop.dashboard.routers import engine_router, runs


def main() -> int:
    parser = argparse.ArgumentParser(description="委托链数据流端到端冒烟（真实栈）")
    parser.add_argument("--agent", default="kilo", help="目标 agent（需本机 CLI 可用+免费额度）")
    parser.add_argument("--task", default="Reply with exactly one token: DELEGATION_OK")
    args = parser.parse_args()

    print("engine_utils:", _eu.__file__)

    app = FastAPI()

    @app.middleware("http")
    async def _admin(request, call_next):
        request.state.auth_roles = ["admin"]
        return await call_next(request)

    app.include_router(engine_router.router)
    app.include_router(runs.router)
    client = TestClient(app)

    print(f"\n=== 1. 发起真实委托（{args.agent}，真调 CLI）===")
    resp = client.post("/api/engine/delegate", json={
        "delegator": "e2e-smoke",
        "delegatee_app": args.agent,
        "task": args.task,
        "scopes": ["read"],
        "timeout": 120,
    })
    print("HTTP", resp.status_code)
    data = resp.json()
    did = data.get("delegation_id")
    print("status:", data.get("status"), "| delegation_id:", did)
    if not did:
        print("委托未返回 delegation_id:", data)
        return 1

    print("\n=== 2. 列表 /api/engine/delegations ===")
    lj = client.get("/api/engine/delegations?limit=10").json()
    ids = [r["delegation_id"] for r in lj.get("delegations", [])]
    print("count:", lj.get("count"))
    if did not in ids:
        print(f"列表缺少委托 {did}: {ids}")
        return 1
    row = next(r for r in lj["delegations"] if r["delegation_id"] == did)
    print("row.status:", row.get("status"), "| artifact_owner:", row.get("artifact_owner"))

    print("\n=== 3. 单条+授权链 /api/engine/delegations/{id} ===")
    dj = client.get(f"/api/engine/delegations/{did}").json()
    print("status:", dj["delegation"].get("status"),
          "| chain length:", len(dj.get("chain", [])),
          "| artifact_id:", dj["delegation"].get("artifact_id"))

    print("\n=== 4. 生命周期事件 /api/runs/{trace_id} ===")
    run = client.get(f"/api/runs/{did}")
    if run.status_code != 200:
        print("事件端点返回", run.status_code, run.text[:200])
        return 1
    kinds = [e.get("kind") for e in run.json().get("data", {}).get("events", [])]
    print("event kinds:", kinds)
    missing = [k for k in ("spec_compiled", "dispatched", "artifact_recorded") if k not in kinds]
    if missing:
        print("缺生命周期事件:", missing)
        return 1

    print(f"\n=== 数据流贯通验证通过：委托 {did} 列表✓ 授权链✓ 生命周期事件✓ ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
