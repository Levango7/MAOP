# 治理动作级 RBAC（2026-12-21）

`/api/engine` 的委托/审批/查询不再共用单一的 `require_admin` 门槛，而由
`maop/core/security/governance_rbac.py` 的 `GovernanceAction` 枚举按动作授权。
角色仍取 `request.state.auth_roles`（JWT/凭证基础角色 ∪ RBACManager grants 的
有效并集），不修改 MAOS 完整性签名的 `Permission` 枚举。

## 默认角色映射

| 角色 | 允许的治理动作 |
|---|---|
| `viewer` | `governance:delegation:read`、`governance:dag:read`、`governance:stats:read` |
| `operator` | viewer 全部 + `governance:delegation:submit`、`governance:delegation:cancel`、`governance:dag:submit` |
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

- 这是**动作**权限，不是对象级所有权：operator 的 cancel 仍按既有 ledger 规则
  对同一租户内已知 ID 生效，不区分“只有提交人可取消”。
- 现有的 admin/superadmin 所有调用方仍兼容；viewer/operator 在该映射下首次获得
  有限能力。RBAC 页面展示的企业 `Permission` 枚举与治理动作枚举是两个命名空间。
- 测试：`test_governance_rbac.py`（角色映射 + viewer/operator/admin HTTP 边界）。
