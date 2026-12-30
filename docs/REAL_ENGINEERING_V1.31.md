# v1.31.0：HSE 管理台、R-32 完成与 R-30 代码侧 RTSP 探测

## 新增页面
- `GET /hse`：`web/hse.html` + `web/hse.js`，同源 Cookie 认证；总览提醒、人员证书培训、安全巡检、危险源、作业票、事故调查、整改复核 7 个模块。
- 主站 `web/index.html` 侧栏新增“HSE 管理台”入口。
- 实际 Chromium 无头渲染截图：`docs/assets/screenshots/hse-overview.png`。

## R-32 完成
- **对象存储项目前缀**：证据归档 `evidence/{project_id}/{alert_id}/{ts}-{rand}.json`；片段归档 `evidence/clips/{project_id}/{alert_id}/{clip_id}/{name}`；`GET /api/evidence/archives?project_id=&alert_id=` 按项目前缀列出，并按 `/{alert_id}/` 兼容旧 key。
- **提醒外发**：`pitsentinel.notify.ReminderNotifier` 读取 `PITSENTINEL_REMINDER_WEBHOOK_URL`（缺省复用 `PITSENTINEL_ALERT_WEBHOOK_URL`）；`POST /api/reminders/dispatch` 发送 `event=reminders` 载荷，支持 `dry_run`，未配置 Webhook 时返回 `enabled=false, delivered=0`。
- **按项目保留策略**：`project_retention` 表（自动迁移 0011）；`GET/PUT /api/projects/{project_id}/retention`；`POST /api/admin/retention/cleanup` 增 `project_id`，未显式指定的天数沿用项目已保存策略；按项目仅清理该项目告警/审计/证据，`sensor_readings` 无项目维度时跳过并在 `note` 提示。

## R-30 代码侧（现场联调保持 `[~]`）
- `pitsentinel/rtsp.py`：`probe_rtsp(uri, timeout)` 调用 ffprobe，返回 `ok/error/video/audio/streams`；非法协议、未安装 ffprobe、超时、非零退出均结构化返回。
- `tools/rtsp_probe.py` 命令行工具。
- `POST /api/cameras/{camera_id}/probe`：校验摄像头项目归属与写权限，仅允许 rtsp/rtsps 源，审计 `camera.probe`。
- 未完成：真实摄像头现场长时间连续运行与 GB/T 28181 信令/媒体网关联调。

## R-31 外部阻塞（保持 `[ ]`）
- 仓库无抽烟/明火/临时用电合规权重与标注数据，当前环境无真实现场样本，无法验证准确率；不写假模型、不虚报完成。

## 验证
- `tests/test_engineering_v131.py` 5 项：项目保留策略与清理隔离、对象存储项目前缀与列表、提醒 Webhook（MockTransport 捕获事件载荷）、HSE 页面与入口、RTSP 探测端点/模块。
- 全量 192 passed / 1 skipped；ruff 通过；`node --check web/hse.js` 通过；本地 uvicorn + Chromium 无头打开 `/hse` 实测渲染成功并截图。
