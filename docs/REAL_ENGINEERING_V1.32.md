# v1.32.0：剩余项全量收口（项目级清理、JWT 项目 claim、前端令牌、国标信令、行为规则适配）

## A1 项目级传感器保留清理
- `cleanup_retention(project_id=)` 现同时清理 `sensor_readings WHERE timestamp<? AND project_id=?`，移除“无项目维度跳过”提示；项目间隔离由测试覆盖。

## A2 JWT/RBAC 项目 claim
- `AuthManager` 解析 `projects` / `project_roles` / `project_memberships` claim（同一映射规则）；全局 admin 最高。
- `_effective_project_role` 依次使用全局 admin → claim `*`/项目角色 → `project_members` 表；中间件、`_ensure_project_access`、`/api/projects` 列表、`/api/events` 统一使用。
- 项目内写权限：全局角色无 write 但项目 claim 给 operator 及以上时，项目范围接口允许写入；全局管理/演示/Agent/领域/阈值/帧接入接口不允许项目级提权。
- 前端主站“系统中心 → 接口访问令牌”与 `/hse`“设置令牌”支持把 API Key/JWT 存 localStorage（仅本机）；`API.request`、CSV 导出、周报下载带 `X-API-Key`；EventSource 使用 `api_key` query；`/api/events` 校验 token 与项目角色。

## A4 R-30 代码侧 GB/T 28181 信令
- `pitsentinel/gb28181_gateway.py`：UDP SIP 解析（REGISTER / MESSAGE Keepalive / OPTIONS / NOTIFY），DeviceID 提取、白名单 404、未知方法 405、200 OK 响应构造、心跳回调。
- `tools/gb28181_gateway.py`：本机 UDP 监听 CLI（可选写库心跳）；`GET /api/gb28181/gateway` 返回能力与边界。
- 边界：不实现 SIP Digest 鉴权、INVITE 媒体协商、RTP/PS 解包、TCP 传输；`field_validated=false`，真实国标平台/设备现场联调仍 `[~]`。

## A5 R-31 安全行为规则/适配层
- `configs/safety_behaviors.json`：临电传感器规则（漏电 >30mA、线缆温度 >70°C、电压 >250V）；视觉类别 `smoking/open_flame/smoke/cable_damage/perimeter_intrusion` 及别名映射到规则与浙江 RSK 编码。
- `pitsentinel/behaviors.py`：`load_config`、`sensor_violation`、`map_vision_detections`、`model_status`、`describe`、`BehaviorVisionDetector`（复用 YoloV8ONNXDetector，ONNX 权重通过 `PITSENTINEL_BEHAVIOR_MODEL` 提供）、`build_behavior_detector`。
- `GET /api/behaviors`：返回规则、类别映射与就绪状态；无权重返回 `rule_ready_model_missing`，不执行假推理、不虚报准确率；真实模型仍 `[ ]` 外部阻塞。

## A6 CI 门禁
- `.github/workflows/ci.yml` e2e job 去掉 `continue-on-error`，成为阻断检查。

## 验证
- 新增 `tests/test_engineering_v132.py` 6 项：项目级传感器清理隔离、JWT 项目 claim 读写/项目列表/SSE、前端令牌静态检查、真实 UDP 国标信令环回与心跳写库、行为规则/别名/模型边界/API。
- 全量 199 项收集：198 passed / 1 skipped；`ruff check .` 通过；`node --check web/hse.js` 通过；本地 uvicorn + Chromium 无头重新渲染 `/hse` 验证并更新 `docs/assets/screenshots/hse-overview.png`。
- 外部阻塞保持：R-01 合规姿态权重、R-10 GPU 训练、R-30 现场联调、R-31 真实视觉权重与现场评估、R-23 真实工地试点、监管平台正式上报凭证（见 `docs/V1.32-FULL-CLOSEOUT-PLAN.md` B 节）。
