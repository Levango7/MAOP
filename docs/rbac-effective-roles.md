# 有效角色：凭证基础角色 ∪ RBAC grants

> 状态：2026-12-20。用户确认短中期采用 additive union，长期再收口到单一权威来源。

## 当前规则

- 通过 JWT / 用户记录 / API Key 认证得到的基础角色是 **credential base roles**，
  仍由原认证通道决定。
- 已认证请求经过 `AuthMiddleware` 后，会调用
  `rbac_service.effective_roles_with_rbac(identity, tenant_id, base_roles)`：
  取该用户在该租户下有效的 `RBACManager` grants，与基础角色合并去重。
- 合并结果写入 `request.state.auth_roles`，因此 `require_admin` 等现有守卫会看到
  RBAC 授权。RBAC 页面授予的 admin/operator/viewer 不再只是独立存储。
- 撤销一条 RBAC grant **只移除 grant**，不会移除凭证里的基础角色（例如用户记录
  本身带 admin/JWT 里的角色）。RBAC 页面的提示会明确这一点。

## 边界

- 该并集只改变 **HTTP 授权所读的角色**；`RBACPermission` 枚举和更细的动作权限
  仍需逐个端点接线，当前不是所有权限粒度都已强制。
- RBACManager 的 TTL 重载默认 30 秒（`MAOP_RBAC_RELOAD_TTL_S`）；撤权在其它进程
  最多延迟一个 TTL。
- RBAC 关闭/未安装时为原样返回基础角色，不导入企业包。
- owner mode（仅回环、无认证）原本已含 `owner`、`admin`、`superadmin`，不在本并集内再查 grant。

## 后续收口

长期要选定唯一权威来源（JWT/用户记录，或 RBAC grants）并移除另一侧的可写入口；
在此之前“基础角色 + RBAC grant”的并存是可接受的折中，必须保持 UI 与文档明确标示。
