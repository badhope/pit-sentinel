# v1.29.0 P0 推进：项目成员权限与摄像头项目归属

## R-26 项目成员权限（已完成，带边界）

- 数据表 `project_members(project_id, subject, role, created_at, updated_at)`，角色 `viewer / operator / safety_manager / admin`。
- API（仅全局 admin）：
  - `GET /api/projects/{project_id}/members`
  - `POST /api/projects/{project_id}/members` `{subject, role}`
  - `DELETE /api/projects/{project_id}/members/{subject}`
- 鉴权启用（RBAC Key / JWT / OIDC / legacy API_KEY）时：
  - 非默认项目的 query `?project_id=` 或请求头 `X-Project-Id` 由中间件校验：无令牌 401、非成员 403、项目角色 viewer 写入 403；
  - 请求体携带的 project_id（工单创建/修改、IFC 导入/清空、GB 通道写入、摄像头启动/更新/删除/停止、告警详情/证据/流转/转工单）由 `_ensure_project_access` 二次校验；
  - `/api/projects` 仅返回 `default` + 当前 subject 的成员项目；全局 admin 可看全部。
- 边界：未实现 OIDC/JWT `project` claim；最终权限为“全局角色权限 ∩ 项目角色限制”；未做按钮级细粒度权限矩阵。

## R-30 摄像头项目归属（`[~]` 部分完成）

- `cameras` 表自动迁移 `project_id`（默认 `default`）；`save_camera` / `list_camera_configs` 支持项目。
- `GET /api/cameras?project_id=` 按项目过滤配置；非默认项目不返回无配置运行时；`POST /api/cameras/start`、`PUT /api/cameras/{id}` 支持 `project_id` 并校验项目存在与成员写权限；按配置启动/停止/删除均校验项目。
- 未完成：真实 RTSP 现场长稳验收与 GB/T 28181 信令/媒体网关实际联调，仍不得宣称“生产级视频纳管”。

## 验证

- 新增 `tests/test_engineering_v129.py` 2 项：跨项目读/写 401/403、成员授权与移除、viewer 只读、告警按 ID 越权、摄像头项目过滤与改归属。
- 全量 184 passed / 1 skipped；ruff 通过。
