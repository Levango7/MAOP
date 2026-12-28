# 治理动作级 RBAC（2026-12-21）

`/api/engine` 的委托/审批/查询不再共用单一的 `require_admin` 门槛，而由
`maop/core/security/governance_rbac.py` 的 `GovernanceAction` 枚举按动作授权。
角色仍取 `request.state.auth_roles`（JWT/凭证基础角色 ∪ RBACManager grants 的
有效并集），不修改 MAOS 完整性签名的 `Permission` 枚举。

## 默认角色映射

| 角色 | 允许的治理动作 |
|---|---|
| `viewer` | `governance:delegation:read`、`governance:dag:read`、`governance:stats:read` |
| `operator` | viewer 全部 + `governance:delegation:submit`、`governance:delegation:cancel`（仅自己的委托）、`governance:dag:submit` |
| `admin` | operator 全部 + `governance:delegation:approve`、`governance:delegation:reject`、`governance:dag:approve` |
| `superadmin` | 全部治理动作 |

未知角色不得到任何治理动作。无匹配权限返回 403，正文包含被拒绝的 action 值。
`/api/engine/run` 与 `/api/engine/run-distributed` 仍使用 `require_admin`。

## 映射

| 端点 | 动作 |
|---|---|
| `POST /api/engine/delegate` | `governance:delegation:submit` |
| `POST /api/engine/delegate/{id}/approve` | `governance:delegation:approve` |
| `POST /api/engine/delegate/{id}/reject` | `governance:delegation:reject` |
| `POST /api/engine/delegate/{id}/cancel` | `governance:delegation:cancel` |
| `POST /api/engine/delegate-dag` | `governance:dag:submit` |
| `POST /api/engine/delegate-dag/{id}/approve` | `governance:dag:approve` |
| `GET /api/engine/delegate-dags/{id}` | `governance:dag:read` |
| `GET /api/engine/delegations`、`GET /api/engine/delegations/{id}` | `governance:delegation:read` |
| `GET /api/engine/delegations/stats` | `governance:stats:read` |

## 备注

- **对象级所有权**：`POST /api/engine/delegate/{id}/cancel` 在动作权限之外还检查
  `requested_by`（认证 actor 写入，不是 body）。operator 只能取消自己提交的
  dispatched 委托；admin/superadmin 可取消任意委托。拒绝返回 403，状态不变。
- **职责分离（SoD）**：委托 approve/reject 与整链 DAG approve 要求决定人
  （`request_actor`）不等于任一待审节点的 `requested_by`，提交人自批/自拒返回 403。
  该规则对 admin/superadmin 同样生效；审批通过后 CAS 仍由 ledger 唯一赢家保证。
  无认证身份的旧模式（actor 为空串）无法区分主体，仍保持既有行为，**不构成身份
  隔离保证**。
- 这是动作权限 + 有限对象所有权；观看 DAG 默认仍按 tenant 过滤。**2026-12-29**
  新增默认关闭的 owner-only 读可见性 `MAOP_GOVERNANCE_OWNER_ONLY=1`：
  viewer/operator 读 `/api/engine/delegations`（list / detail+chain / stats）
  与 `/api/engine/delegate-dags/{id}` 只返回 `requested_by == 认证 actor` 的记录，
  不可见按 404/空；admin/superadmin 全量；空 actor 或空 owner 不对非管理员放行；
  列表先 owner 过滤再 `limit`，统计同口径。默认 off 仍租户内全可见。
  **不改变**提交/审批/取消权限，也没有“每个请求者只能提交自己的 DAG”的提交约束；
  回归见 `test_delegation_owner_visibility.py`。
- 现有的 admin/superadmin 所有调用方仍兼容；viewer/operator 在该映射下首次获得
  有限能力。RBAC 页面展示的企业 `Permission` 枚举与治理动作枚举是两个命名空间。
- 测试：`test_governance_rbac.py`（角色映射、viewer/operator/admin HTTP 边界、
  operator 取消所有权/管理员例外、单个与 DAG 提交人自批被拒）。
