# 真实 OIDC RS256 身份联调说明（R-11）

## 实现链路

`pitsentinel.auth.AuthManager` 在配置 `PITSENTINEL_OIDC_ISSUER`（及可选 `PITSENTINEL_OIDC_AUDIENCE` / `PITSENTINEL_OIDC_JWKS_URL`）后：

1. 以 `{issuer}/.well-known/openid-configuration` 或显式 `PITSENTINEL_OIDC_JWKS_URL` 获取 JWKS；
2. 用 JWKS 公钥验证 RS256/ES256 等 JWT 签名、`iss`、`aud`、`exp`；
3. 从 `role` / `roles` / `realm_access.roles` / `groups` 映射到 `viewer` / `operator` / `safety_manager` / `admin`；
4. 无 token 或无效 token 的写请求返回 401，低权限角色返回 403，只读接口匿名按 `viewer` 权限处理。

## 本地真实协议联调（已完成）

环境没有 Keycloak/Authentik 容器，改用本地测试 OIDC 提供商 `tools/oidc_local_idp.py` 完成**真实 RS256 签名 + 真实 HTTP discovery + JWKS 端点**联调：

- `GET /.well-known/openid-configuration` 返回 issuer 与 `jwks_uri`；
- `GET /jwks` 返回 RSA 公钥 JWK；
- `LocalOidcProvider.issue_token(sub, role, audience, issuer, exp)` 签发 RS256 token。

`tests/test_oidc_integration.py`（3 项）验证：
1. discovery → JWKS → RS256 验签 → `admin` / `viewer` 角色与权限映射；
2. 错误 audience、错误 issuer、篡改签名 token 均被拒绝；
3. FastAPI 写接口：匿名 401、viewer 403、admin 200；只读 `/api/health` 匿名 200。

## Keycloak / Authentik 生产配置

```bash
export PITSENTINEL_PRODUCTION=1
export PITSENTINEL_CORS_ORIGINS=https://your-console.example
export PITSENTINEL_ALLOW_OPEN_AUTH=false
export PITSENTINEL_OIDC_ISSUER=https://idp.example/realms/pitsentinel
export PITSENTINEL_OIDC_AUDIENCE=pitsentinel
# 可选；未配置时从 issuer 的 openid-configuration 读取 jwks_uri
export PITSENTINEL_OIDC_JWKS_URL=https://idp.example/realms/pitsentinel/protocol/openid-connect/certs
```

- Keycloak 客户端需开启 Standard Flow / Client credentials 之一、设置 Audience mapper 把 `pitsentinel` 加进 `aud`，并在 token 中映射 `role`（或 `realm_access.roles`）为 `admin` / `operator` / `safety_manager` / `viewer`；
- Authentik 可用 Provider + Application + JWKS 端点，同样把 `aud` 与角色 claim 映射到上述值；
- 生产严格模式（R-09）下匿名管理员被禁止，配置 OIDC 后启动校验通过；
- **边界**：本地测试验证了完整 OIDC 协议栈（discovery/JWKS/RS256/权限），但未在真实 Keycloak/Authentik 登录页做浏览器 SSO 流程；上线前按上述配置在目标 IdP 走一遍登录与角色映射即可。
