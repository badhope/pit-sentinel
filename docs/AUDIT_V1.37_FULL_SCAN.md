# 基坑哨兵 v1.37.0 全仓代码扫描、Bug 修复与依赖替换审计

> 审计日期：2026-12-31　范围：`app.py`、`pitsentinel/`（含 `agent/`）、`tools/`、`tests/`、`requirements.txt`
> 目标：按「能复用外部库/开源项目就不手写」的原则，对全仓做静态扫描、缺陷修复、项目隔离加固与依赖替换，并给出可复现的验证结果。

## 1. 扫描方法与结果总览

| 检查项 | 命令 / 工具 | 结果 |
|---|---|---|
| 单元/集成/安全回归 | `python3 -m pytest -q` | 234 项收集，**233 passed / 1 skipped**（跳过项为需 `PITSENTINEL_E2E=1` 的可选浏览器 E2E） |
| 字节码编译 | `python3 -m compileall -q app.py pitsentinel tools` | 通过 |
| Lint | `ruff check .` | 通过（All checks passed） |
| 类型检查 | `mypy app.py pitsentinel tools --ignore-missing-imports` | 74 个文件，**0 errors** |
| 安全静态扫描 | `bandit -r app.py pitsentinel tools` | **0 HIGH / 0 MEDIUM**，30 LOW（逐类复核见第 5 节；19 处动态 SQL 白名单拼接已加 `# nosec B608` 说明） |
| 前端语法 | `node --check prototype/app.js && node --check prototype/twin.js && node --check web/hse.js` | 通过 |
| 前端构建一致性 | `python3 tools/build_web.py` | 通过，`web/index.html` 与源码构建一致 |
| 真实后端验收 | `tools/demo_acceptance.py` | 8/8 场景、12 条告警、version 1.37.0 |
| 浏览器巡检 | Playwright 1440×1000 / 390×844 | 9 个视图可切换；headless 软件渲染下 twin 点击耗时约 7.8s 但成功、0 pageerror；其余视图 0 控制台错误 |

## 2. 外部库 / 开源依赖替换（不继续手写）

1. **IFC 解析改为 `ifcopenshell`（LGPL-3.0-or-later）**
   - 位置：`pitsentinel/ifc_bim.py`、`requirements.txt`（新增 `ifcopenshell>=0.7`；本机安装 0.9.0.post1）。
   - 变更：删除手写 STEP 词法正则解析器，改用 `ifcopenshell.file.from_string` 读取 IFC2X3/IFC4；补齐最小测试 IFC 缺失 `FILE_DESCRIPTION` / `FILE_NAME` 头（`_ensure_step_header`），转义 STEP Unicode（`_escape_step_unicode`），按 `IsDecomposedBy` / `ContainedInStructure` 抽取 GlobalId、名称、IFC 类别、楼层与空间。
   - 边界：非法 schema/不可解析输入转换为 `ValueError`，由既有接口返回 400；无 IFC 项目不触发导入。
2. **OIDC discovery 改用 `httpx`**
   - 位置：`pitsentinel/auth.py`。
   - 变更：移除裸 `urllib.request`，改用项目已依赖的 `httpx.Client(timeout=5, follow_redirects=False)`；新增 `_valid_http_url()` 拒绝非 `http(s)` 的 issuer / `jwks_uri`，避免任意协议读取或内网重定向滥用。
   - 补全：项目角色解析兼容 OIDC `project_memberships` 列表（元素可为 `{project_id|project|id, role}`）及字典形式。
3. **MQTT 适配 paho-mqtt 2.x**
   - 位置：`pitsentinel/mqtt_ingest.py`。
   - 变更：`mqtt.Client(..., callback_api_version=mqtt.CallbackAPIVersion.VERSION1)`，兼容 paho-mqtt 2.x 的构造 API；旧版无该枚举时回退原构造方式。
4. **HTTP 客户端统一为 `httpx`**
   - 位置：`tools/benchmark.py`、`tools/demo_acceptance.py`。
   - 变更：测试/验收工具的内部 HTTP 请求从 `urllib.request` 改为 `httpx`，统一超时、状态码检查与 JSON/二进制读取。
5. **既有开源库的使用加固**
   - `supervision.LineZone` 无 `reset()`：`zones.LineMonitor.reset()` 改为保存构造参数并重建 `sv.LineZone`；`_TrackIdMap` 将 `(label, track_id)` 映射为唯一非负整数，修复 `P-001` 与 `T-001` 尾号碰撞造成的跨类别计数/越线状态合并。

## 3. 已修复的缺陷清单（按模块）

### 3.1 跨项目隔离与越权（高优先级）

| 位置 | 问题 | 修复 |
|---|---|---|
| `app.py` `GET /api/state` | 未按 `project_id` / RBAC 可读范围过滤，跨项目泄露最新帧、告警与统计 | 增加 `Request`、`project_id` 参数；指定项目校验存在性与项目读权限；默认范围按可读项目集合过滤告警与统计，无权项目不回退全局 |
| `pitsentinel/ops_api.py` `GET /api/graph` | 图谱告警/派单任务未按可读项目过滤 | 增加 `request/domain/project_id`，按 RBAC 可读项目过滤告警与任务，`graph.py` 接受过滤后的 `alerts` |
| `pitsentinel/alert_api.py` 工单创建/修改 | 可把其他项目告警挂到当前项目工单 | 创建时校验告警项目与工单项目一致；PATCH 改项目时校验目标项目存在且关联告警归属一致；统计按工单项目过滤 |
| `app.py` `_persist_camera_result` / `ingest_frame` | 摄像头结果写库时项目 ID 取值不一致，可能写入 `default` 或错误项目；dedupe 未带项目 | 提前确定 `project_id`（结果 → `PITSENTINEL_CAMERA_PROJECT_ID` → `default`），统一写告警/证据/读数/最新态势；`active_dedupe_keys` 传项目；先校验项目存在再计算去重键 |
| `pitsentinel/store.py` | `active_dedupe_keys`、`sensor_series_around` 未按项目过滤；`save_ifc_import` 不清理失效绑定 | 查询增加 `project_id` 条件并在读数中返回 `project_id`；IFC 导入/清理同步清理本项目失效绑定 |
| `pitsentinel/alert_api.py` 证据归档 | 归档 key 无项目目录，旧 key 查询不兼容 | 新 key `evidence/{pid}/clips/...`，读取兼容旧 `evidence/clips/{pid}/...`；告警证据传感器序列带项目过滤 |
| `pitsentinel/camera_manager.py` / `api_models.py` / `clips.py` | `camera_id` 可含路径穿越字符并拼进目录；摄像头结果未携带项目 | 新增 `validate_camera_id()` 与 Pydantic 正则约束，拒绝 `../`、路径分隔符与非法字符；`_recorder_for` 与 `ClipRecorder` 使用 `_safe_key`；`CameraEntry`/`start_camera`/`_process_loop` 传播 `project_id` 并写入结果 |
| `pitsentinel/camera_manager.py` `_annotate` | `skipped` 用 `violations` 下标去跳过 `detections`，两类下标错位导致画错/漏画框 | 改为按对象 `id()` 跳过已标注的检测框 |

### 3.2 安全与鉴权

- **邮件通知头注入**：`pitsentinel/notify.py` 新增 `_header_safe()`，清理主题/发件人/收件人中的 CR/LF；邮件构造移入 `try`，单封异常不中断批次。
- **通知冷却**：Webhook 与邮件仅在发送成功后写入冷却表，失败不再消耗冷却窗口（便于重试）。
- **OIDC URL 校验**：`auth.py` issuer / `jwks_uri` 必须为 http(s)，禁止 `file://` 等协议与重定向跟随；`project_memberships` 支持列表格式。
- **Agent 工具指纹**：`agent/harness.py` 从 `sha1` 切换 `sha256`；`agent/orchestrator.py` 修复 `_on_delta` 闭包捕获循环变量风险（默认参数绑定本轮 `live_parts`）。
- **工单状态流转**：异常链 `raise ... from exc`；流转返回项目级统计。
- **前端与接口**：`ops_api`/`alert_api`/`camera_api` 等写接口继续使用统一 `write_auth` / `require_permission` + 项目访问校验。

### 3.3 规则、视觉与数据正确性

- **`zones.py`**：`LineMonitor.reset()` 重建 `sv.LineZone`；`_TrackIdMap` 修复跨类别尾号碰撞；`ZoneMonitor` 同步使用；补 `inside_mask is not None` 防护。
- **`engine.py` R7**：堆载—沉降融合规则的详情错误固定取 `settlement_readings[0]`；改为从真正异常（alarm）的测点取第一个并写明读数。
- **`engine.py` R2**：移除详情中硬编码的「视频连续 3 帧确认」，避免与 `EventGate` 配置不一致。
- **`forecast.py`**：绝对变化率在已有很小百分比 driver 时永远无法替换；改为按实际绝对/百分比规则比较替换。
- **`tracking.py`**：对 `orig_indices` / `tracker_ids` 长度与索引做防护，避免越界。
- **`detector.py` / `ppe.py`**：去掉未使用 score 的 zip，必要处加 `zip(..., strict=True)`。
- **`edge_pipeline.py`**：统一把 detections 归一化为 `DetectionIn` 再构造 `FrameIn`；`bim.py` 归一化 `camera_ids` 并防护空值。
- **`agent/rag.py`**：索引重建时删除磁盘已删除/清空来源的旧 chunks，避免检索命中幽灵来源。
- **`agent/store.py` / `store.py` / `metrics.py` / `state_backend.py` / `pg_mirror.py`**：`lastrowid` 空值收窄、`None` 类型收窄等 mypy 修复。

### 3.4 CLI 工具

- **`tools/benchmark.py`**：修复 `RampState` 错放在 `FrameIn` 顶层（改为 `EnvironmentState(ramp=...)`），HTTP 改 `httpx`。
- **`tools/demo_acceptance.py`**：HTTP 改 `httpx`，截图路径解析与类型标注修正。
- **`tools/eval_ppe_dataset.py`**：默认输出目录改 `tempfile.gettempdir()`，`zip(strict=True)`，跳过读图失败样本。
- **`tools/run_edge_video.py`**：输出文件上下文管理。

## 4. 新增回归测试

- `tests/test_engineering_v137.py`（8 项）：`LineMonitor.reset` 重建与越线、跨标签轨迹 ID 不碰撞、R7 异常测点详情、CameraManager 传播 `project_id`、`_persist_camera_result` 项目归属、通知失败不占冷却与邮件头清洗、store 传感器/去重/IFC 绑定隔离、OIDC 非法协议拒绝且不发请求。
- `tests/test_audit_v137_security.py`（9 项）：ifcopenshell 最小 IFC 解析与非法输入、forecast 绝对变化率、OIDC `project_roles` 列表、摄像头 ID 路径穿越拒绝、paho v2 回调 API、RAG 删除源清理、`/api/state` RBAC 与项目隔离、工单跨项目告警拦截、`/api/graph` 项目隔离。
- 原 `tests/test_engineering_v136.py` 版本断言同步到 `1.37.0`。

## 5. 剩余 Bandit LOW 项复核

| 规则 | 数量 | 说明 |
|---|---|---|
| B110 / B112 | 20 | 有意 `try/except: pass` 或 `continue`（清理、探测、可选依赖、降级路径），不静默吞业务异常；关键路径已记日志 |
| B603 | 4 | `subprocess` 均传参数列表（ffprobe / uvicorn / python），未使用 `shell=True`；输入来自本机固定配置或测试脚本 |
| B404 | 3 | `import subprocess` 本身，配合上一条固定参数调用 |
| B107 | 2 | 配置项/环境变量名（`password` / `token`）用于读取环境变量，非硬编码口令 |
| B101 | 1 | `gb28181_gateway.py` 中 `assert` 仅作内部开发期不变量检查；不影响外部输入校验 |

> 动态 SQL（B608）：`store.py` 的 18 处与 `rag.py` 的 1 处均为内部固定表名/字段白名单拼接，值全部走 `?` 占位符；已逐处复核并加 `# nosec B608 - ...白名单` 注释；不接受外部表名/列名输入。

## 6. 真实后端验收与界面截图

- `python3 tools/demo_acceptance.py --report /tmp/acceptance_v137.md --json-out /tmp/acceptance_v137.json --screenshot-dir "$PWD/docs/screenshots/_tmp_v137"`
  - 结果：version `1.37.0`，8/8 场景（cross / intrusion / ramp / sensor / edge / ppe / surcharge / rain），12 条告警。
  - 桌面 1440×1000：`docs/screenshots/v137-overview.png`；移动 390×844：`docs/screenshots/v137-overview-mobile.png`。
  - 截图确认：顶部显示「后端已连接 · SQLite」，总览风险分 98、未闭环告警 11 条、场景卡与告警按钮正常渲染；移动端响应式布局无横向溢出。
- 额外 Playwright 检查：点击导航 `twin` 在软件渲染 headless 环境中耗时约 7.8 秒但成功切换到 `view-twin`，无 `pageerror`；控制台仅有 WebGL 性能警告（ReadPixels stall），属于无 GPU 环境现象，不是业务错误。
- 说明：本次未改动前端 `prototype/`，`web/index.html` 由 `tools/build_web.py` 复现构建；截图来自真实 uvicorn + 临时 SQLite。

## 7. 未变更的外部边界（不伪造）

- R-01 合规姿态权重（AGPL 来源不采用）、R-10 RF-DETR GPU 训练环境/标注集、R-30 真实 RTSP 现场长稳与真实 GB/T 28181 网关/SIP/媒体流联调、R-31 抽烟/明火/临时用电/周界真实视觉权重、R-23 真实工地试点数据/现场验收报告、监管平台正式上报凭证：仍为外部阻塞，本轮未伪造任何能力或精度。
- 三维场景贴图/机械/人员模型仍为演示与 CC0 素材，物理为运动学/粒子模拟，不代表现场实测或 CFD/FEM 结果。

## 8. 结论

全仓扫描确认的高/中风险缺陷已修复并新增 17 项针对性回归；中危及以上 Bandit 告警清零，mypy 74 文件 0 错误，全量 234 项测试 233 passed / 1 skipped；IFC 解析、OIDC discovery、HTTP 客户端与 MQTT 适配均已切换到成熟外部库；真实后端验收与桌面/移动截图通过。剩余 LOW 项与外部现场阻塞已如实记录，不以静态勾选冒充现场完成。
