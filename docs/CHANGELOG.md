# 版本变更记录

> v1.23.0 及更早版本记录从 README 迁入；最新能力与计划见 `docs/ROADMAP.md`、`docs/ARCHITECTURE.md`。

## v1.23.0 现实工程化补强（风险预测 / 周期报告 / 健康诊断 / BIM 台账）

| 风险预测（真实后端） | BIM 构件映射台账 |
|---|---|
| ![风险预测](docs/screenshots/v123-overview.png) | ![BIM 构件映射](docs/screenshots/v123-twin.png) |

| 设备与通信健康诊断 | 移动端总览 |
|---|---|
| ![健康诊断](docs/screenshots/v123-system.png) | ![移动端总览](docs/screenshots/v123-overview-mobile.png) |

详见 [`docs/REAL_ENGINEERING_V1.23.md`](docs/REAL_ENGINEERING_V1.23.md)。边界：BIM 当前为 JSON 构件映射（非 IFC 解析）；风险预测为可解释加权 logistic（非训练模型）；报告为试点复盘报告（非签字报告）。

## v1.24.0 现实工程化 II（真实 IFC 导入 / 隐患工单闭环）

- **真实 IFC 解析导入**：`POST /api/bim/ifc/import` 接收 IFC2X3/IFC4 STEP 文本，内置零依赖解析器抽取项目/建筑/楼层/空间与墙、板、梁、柱、桩、基础、支撑等构件，自动替换 BIM 台账；`GET /api/bim/components` 标注 `source: "ifc"`。
- **隐患工单闭环**：告警可一键生成工单（同告警未关闭工单幂等），支持责任人、优先级、截止时间、处置备注与 `open → in_progress → closed` 流转，统计逾期；`/api/dashboard` 返回工单统计。
- **前端**：三维现场页新增「导入 IFC」与「隐患工单闭环」面板。
- 详细边界与接口见 [`docs/REAL_ENGINEERING_V1.24.md`](docs/REAL_ENGINEERING_V1.24.md)；测试 165 passed / 1 skipped。


## v1.25.0 现实工程化 III（多项目隔离 / GB/T 28181 通道台账）

- **多项目台账**：`/api/projects` CRUD；告警新增 `project_id`（老库自动迁移，默认项目 `default`）；`/api/alerts?project_id=`、`/api/dashboard?project_id=`、`/api/work-orders?project_id=` 按项目过滤，`/api/frames` 与演示场景写入可指定项目。
- **GB/T 28181 通道台账**：`/api/gb28181/channels` 登记 20 位设备/通道编号、网关地址端口、UDP/TCP、启用状态与心跳；明确 `signaling: registry_only`，不伪造 SIP 信令联调。
- **前端**：三维现场页新增「项目台账与国标视频通道」面板。
- 详细边界见 [`docs/REAL_ENGINEERING_V1.25.md`](docs/REAL_ENGINEERING_V1.25.md)；测试 167 passed / 1 skipped。


## v1.26.0 计划全量收口（现场试点验收 / 多项目深化 / 移动端优化）

- **现场试点验收流水线（R-23）**：`python3 tools/pilot_acceptance.py --pilot-dir samples/pilot --out-dir docs` 读取 `pilot.json` 清单，导入项目、IFC、监测 CSV、GB/T 28181 通道，生成 [`docs/FIELD_PILOT_REPORT.md`](docs/FIELD_PILOT_REPORT.md) 与 JSON；样例为合成演练数据，真实项目替换 `samples/pilot/` 内文件即可复跑。
- **多项目深化**：`sensor_readings` 增 `project_id` 并自动迁移；BIM 台账、周期报告、风险预测、诊断与最新态势按项目贯穿；告警生成工单继承项目。
- **界面优化与截图验收**：移动端顶栏改换行布局、三维画质栏窄屏自适应；Playwright 覆盖 9 视图桌面+移动端，0 pageerror、0 文档溢出；截图见 `docs/screenshots/v126-*.png`。
- 全量测试 173 passed / 1 skipped；计划书仅 R-01（AGPL 姿态权重许可）与 R-10（无 GPU 训练环境）保持外部阻塞。


## v1.27.0 现实工程化 IV（IFC 构件绑定台账 / 数据保留清理）

- **IFC 构件绑定**：`GET /api/bim/bindings`、`PUT/DELETE /api/bim/bindings/{component_id}` 将真实 IFC/配置构件绑定到监测点、摄像头与风险规则；BIM 台账即时显示绑定结果与实时风险。
- **数据保留清理**：`POST /api/admin/retention/cleanup` 与 `python3 tools/retention_cleanup.py --db data/pitsentinel.db --apply` 按告警 90 天、监测 180 天、审计/证据 365/90 天清理历史数据；默认 dry-run 只统计不删除，并清理孤儿证据。
- 测试 175 passed / 1 skipped；ruff 通过。


## v1.28.0 细看审计（内部缺陷修复 + 外部对标缺口）

- 修复多项目串台：IFC 构件绑定按项目隔离、`LATEST` 按项目存储、`/api/demo/reset|seed` 只影响指定项目、项目删除有数据时拦截、工单期限可清空。
- 修复导出：`/api/alerts/export.csv` 支持 `project_id/status/domain` 过滤，API 模式前端改为下载后端 CSV。
- 修复数据真实性：真实后端模式下无测点显示“未接入”，空项目风险显示 0 分“暂无实时数据”，不再回退内置演示数值；IFC 上传带当前项目。
- 详细审计与外部对标（YFConstruction、BeaconHS、浙江智安工兵导则、DB34/T 5175—2025、DBJ04/T 528—2026）见 [`docs/AUDIT_V1.28_EXTERNAL_GAP.md`](docs/AUDIT_V1.28_EXTERNAL_GAP.md)；未完成项 R-26 ~ R-32 已写入 ROADMAP，测试 182 passed / 1 skipped。


## v1.29.0 项目成员权限与摄像头项目归属

- **项目成员权限（R-26）**：`project_members` 成员表 + `/api/projects/{id}/members` 管理（仅管理员）；非默认项目访问按成员校验，viewer 只读、operator 可写；告警详情/证据/流转、工单、IFC、GB 通道、摄像头均受控；`/api/projects` 只列出可访问项目。
- **摄像头项目归属（R-30 部分）**：`cameras.project_id` 自动迁移；`/api/cameras?project_id=` 过滤；启动/更新/删除摄像头按项目归属并校验成员权限。真实 RTSP 与 GB/T 28181 网关联调仍未完成，保持 `[~]`。
- 测试 184 passed / 1 skipped；ruff 通过；下一步继续 R-27 人员证书培训、R-28 HSE 完整闭环、R-29 监管编码与 R-30 真实视频联调。


## v1.30.0 人员证书 / HSE 闭环 / 浙江 RSK 编码 / 提醒

- **人员证书（R-27）**：`/api/personnel*` 人员台账（证件仅存后四位）、证书到期状态与 `/api/certificates/expiring`、三级安全教育/培训记录与汇总；不虚构人脸考勤；v1.31 起已提供独立 `/hse` 管理台。
- **HSE 闭环（R-28）**：巡检模板/逐项不符合项/签名、危险源 5×5 风险矩阵、作业票审批/驳回/吊销、事故分级/时间线/根因/纠正措施；工单 CAPA `POST /api/work-orders/{id}/verify` 复核后关闭。
- **监管编码（R-29）**：浙江“智安工兵”18 类 RSK-001~018 映射与 `/api/regulatory/export`（JSON/CSV BOM），`submission_status=not_submitted`，未对接真实监管平台。
- **提醒与审计（R-32 部分）**：`/api/reminders` 聚合证书到期/工单逾期/作业票到期；`/api/audit?project_id=` 按项目过滤。对象存储项目前缀、主动 Webhook 提醒与按项目保留策略待补。
- 全量测试 187 passed / 1 skipped；ruff 通过。


## v1.31.0 收尾：HSE 管理台 + R-32 完成 + RTSP 探测

- **HSE 管理台 `/hse`**：零构建独立页面，覆盖总览提醒、人员证书培训、安全巡检、危险源、作业票、事故调查、整改复核；主站侧边栏新增入口。截图：`docs/assets/screenshots/hse-overview.png`。
- **R-32 完成**：对象存储归档 key 按项目前缀 `evidence/{project_id}/{alert_id}/...`（兼容旧 key）；`POST /api/reminders/dispatch` 通过 Webhook 外发到期证书/逾期工单/到期作业票（配置 `PITSENTINEL_REMINDER_WEBHOOK_URL` 或复用告警 Webhook，未配置时 `delivered=0`）；按项目保留策略 `GET/PUT /api/projects/{id}/retention`，cleanup 支持 `project_id` 只清理该项目告警/审计/证据。
- **R-30 代码侧**：`tools/rtsp_probe.py` 与 `POST /api/cameras/{camera_id}/probe` 调用 ffprobe 探测 RTSP 流编码/分辨率/帧率；现场长稳与 GB/T 28181 联调仍需真实设备验收，保持 `[~]`。
- **外部阻塞**：R-31 抽烟/明火/临时用电模型缺少合规权重与实测样本，保持 `[ ]`，未用假模型。
- 全量测试 192 passed / 1 skipped；ruff、JS 语法、Chromium 实际渲染检查通过。


## v1.32.0 全量收口：剩余项一次清点完成

- 按 `docs/V1.32-FULL-CLOSEOUT-PLAN.md` 一次性完成代码侧剩余项：项目级传感器保留清理、OIDC/JWT 项目 claim、主站/HSE 访问令牌入口与 SSE 鉴权、GB/T 28181 本地 UDP SIP 信令接收器、抽烟/明火/临电/周界行为规则与类别映射适配层、CI E2E 阻断门禁。
- 外部阻塞不伪造：R-01 合规姿态权重、R-10 GPU 训练、R-30 真实 RTSP/GB28181 现场联调、R-31 真实视觉权重与现场评估、真实工地试点、监管平台凭证，边界与恢复条件见计划书 B 节。
- 全量测试 199 项：198 passed / 1 skipped；`ruff`、静态页检查与 `node --check web/hse.js` 通过。


## v1.33.0 代码重构、去旧与鉴权隔离强化

- 前端源码拆分为 `prototype/index.html` + `styles.css` + `app.js` + `twin.js`，`tools/build_web.py` 支持 `@include` 展开与 `--static-out`；`web/index.html` 保持单文件可部署。
- 后端拆出 `pitsentinel/access.py`（鉴权/项目角色策略）、`pitsentinel/api_models.py`（33 个 Pydantic 模型）、`pitsentinel/hse_api.py`（HSE 路由工厂）；`app.py` 只做装配与 include_router，降至约 2350 行（净减 900+ 行）。
- 新增架构文档 `docs/ARCHITECTURE.md`、重构记录 `docs/REAL_ENGINEERING_V1.33.md` 与仓库卫生测试 `tests/test_repo_hygiene_v133.py`。
- 鉴权/隔离强化：项目 claim 仅能在获授权项目内写；修复通配 claim 优先级、评估检测未鉴权、审计未登录读取、告警/HSE/摄像头/BIM/证据列表跨项目泄漏；新增 5 项隔离回归测试。
- 全量测试 208 项：207 passed / 1 skipped；E2E 通过；ruff / node --check 通过。



## v1.34.0 后端继续拆分：摄像头与项目/BIM/国标路由工厂化

- 新增 `pitsentinel/camera_api.py`（`build_camera_router`），承接摄像头配置、启停、RTSP 探测、片段/快照、MJPEG 流与检测结果接口。
- 新增 `pitsentinel/asset_project_api.py`（`build_asset_project_router`），承接项目/成员、保留策略清理、BIM/IFC 导入与绑定、GB/T 28181 通道路由。
- `app.py` 净减 500+ 行（约 1820 行），删除未使用的 `accessible_exists`，保持抽离路由的项目级鉴权与列表过滤。
- 新增 `tests/test_engineering_v134.py` 3 项回归；全量 210 passed / 1 skipped。
- 真实后端演示验收 8/8 场景通过（12 条告警），新增桌面/移动端实测截图 `docs/screenshots/v134-overview.png`、`v134-overview-mobile.png`；计划书 `基坑哨兵_后续完善计划书_v1.34.0.md`。

## v1.35.0 后端模块化继续：告警/证据/工单与 Agent 路由抽离

- 新增 `pitsentinel/alert_api.py`（`build_alert_router`）：工单 CRUD/复核/告警转工单、告警列表/CSV、证据包与归档、告警流转；列表与 CSV 复用统一过滤逻辑。
- 新增 `pitsentinel/agent_api.py`（`build_agent_router`）：Agent 状态/任务/SSE/审批/派单/指标路由。
- `app.py` 收敛至约 1399 行；新增 `tests/test_engineering_v135.py` 3 项回归，全量 213 passed / 1 skipped。


## v1.35.0 告警/工单/证据与 Agent 路由工厂化

- 新增 `pitsentinel/alert_api.py`（`build_alert_router`）：告警列表/CSV 导出/详情/片段/证据包与归档/流转、隐患工单创建/更新/复核/由告警转单；列表与 CSV 共用 `_alert_rows` 筛选与项目读取范围。
- 新增 `pitsentinel/agent_api.py`（`build_agent_router`）：Agent 状态、任务、SSE 流、取消、审批、派单任务与指标路由工厂。
- `app.py` 从 1828 行收敛到约 1399 行，删除已迁出的重复路由块；新增 `tests/test_engineering_v135.py` 3 项；全量 213 passed / 1 skipped。
- `tools/demo_acceptance.py` 截图路径解析修复（相对目录按仓库根解析、目录外路径不再抛 `relative_to` 异常）；真实后端验收 8/8 场景、12 条告警，新增 `docs/screenshots/acceptance-overview.png`、`docs/screenshots/acceptance-overview-mobile.png`。

## v1.36.0 后端模块化继续：运维/传感/资产/审计/指标与配置评估路由抽离

- 新增 `pitsentinel/ops_api.py`（`build_ops_router`）与 `pitsentinel/config_eval_api.py`（`build_config_eval_router`），承接工程域、传感器、图谱、资产、审计、系统指标、检测评估与阈值配置路由。
- `app.py` 收敛至约 1219 行；新增 `tests/test_engineering_v136.py` 3 项回归；全量 216 passed / 1 skipped。


## v1.37.0 全仓 bug 扫描、安全加固与外部库替换

- **外部库替换**：`pitsentinel/ifc_bim.py` 改用 `ifcopenshell` 解析 IFC（含最小样例头补齐与非法 schema 转 `ValueError`），`requirements.txt` 增加 `ifcopenshell>=0.7`；OIDC discovery 改用 `httpx` 并校验 http(s) URL。
- **安全/隔离修复**：`/api/state` 与 `/api/graph` 按项目 + RBAC 可读范围过滤；工单关联告警跨项目校验；告警片段归档新 key `evidence/{pid}/clips/...` 且旧 key 可查；证据传感器序列按项目过滤；`camera_id` 防止路径穿越；MQTT paho-mqtt 2.x `CallbackAPIVersion`；OIDC `project_memberships` 列表解析；通知失败不占用冷却与邮件头注入清理。
- **健壮性修复**：`forecast.sensor_pressure` 绝对速率覆盖、`LineMonitor.reset()` 重建、BIM 摄像头列表空值、RAG 删除陈旧分块、多处类型收窄与 `int(cur.lastrowid or 0)`。
- **质量门禁**：`mypy` 74 文件 0 错误；`bandit` 中高危 0 项；`ruff`、JS 语法检查通过；全量 234 项 233 passed / 1 skipped。
- **真实后端验收与审计**：8/8 场景、12 条告警、version 1.37.0；桌面/移动截图 `docs/screenshots/v137-overview.png`、`v137-overview-mobile.png`；全仓扫描与复核明细见 [`docs/AUDIT_V1.37_FULL_SCAN.md`](AUDIT_V1.37_FULL_SCAN.md)。


## v1.38.0 计划书代码侧收口：合规姿态/行为权重接入与 RF-DETR 真实冒烟训练

- **R-01 合规姿态权重**：`pitsentinel/pose.py` 新增 `RTMPoseEstimator`（`rtmlib 0.0.16` + Apache-2.0 RTMPose Body7/COCO-17 + YOLOX-M HumanArt 人体检测 ONNX，权重不入库）；拆开人体检测与姿态推理，检测不到人返回空避免“整图回退假姿态”；`app.py` 支持 `PITSENTINEL_POSE_BACKEND=rtmpose`/`PITSENTINEL_RTMPOSE_MODEL`，保留旧 YOLO-pose 路径；真图 `samples/ppe_eval_base.jpg` 推理 3 个 Pose 并完成 PPE 归属，截图 `docs/screenshots/live-pose-demo.png`；新增 `models/download_pose_model.sh`。
- **R-31 行为视觉模型**：`pitsentinel/behaviors.py` 新增 `FireSmokeClassifier`（Apache-2.0 Fire-Detection-Engine-ONNX 量化权重，3 类 softmax、阈值 0.45）、`SmokingVisionDetector`（Apache-2.0 Smoking-detection-YOLO26s 权重导出 ONNX，映射 smoking）、`CompositeBehaviorDetector`；`configs/safety_behaviors.json` 新增 `vision.fire_classifier`/`vision.smoking_classifier`，`model_status`/`/api/behaviors` 返回就绪状态；`EdgePipeline` 新增 `behavior_detector`，行为命中转成事件并经 EventGate 门控；明火样例 0.85 触发事件，截图 `docs/screenshots/live-fire-behavior-demo.png`。**边界**：公开 Fire 30+30 集上量化模型泛化有限（fire 21/30 argmax、2/30 >0.5），吸烟仅单图验证，未做工地评估。
- **R-10 RF-DETR 训练链路**：`tools/rfdetr_ppe_pipeline.py` 修复 `num_classes/class_names` 传递与数据集目录校验，补 `--class-names/--num-classes/--grad-accum-steps/--num-workers`、`check` 增 `torch_version/gpu_available`；`RFDETRGenericONNXDetector` 修复导出 ONNX 背景第 0 槽与逐类 sigmoid 多标签 top-k 解码；无 GPU 下完成 3 训练图/1 epoch `RFDETRNano(num_classes=1)` CPU 冒烟训练并导出 109MB ONNX（不入库），样例图得到 17 个低置信 person 框（最高 0.216，非生产精度）。
- **测试与质量**：新增 `tests/test_engineering_v138.py` 8 项；修复 `tests/test_rfdetr_tool.py` 已安装 rfdetr 时子进程超时；`pytest -q` 242 项 **240 passed / 2 skipped**；mypy 74 文件 0 错误；ruff 通过；bandit 中高危 0；`node --check` 与 `tools/build_web.py` 通过；`compileall` 通过。
- **真实后端验收**：`tools/demo_acceptance.py` 8/8 场景、12 条告警、version 1.38.0；桌面/移动截图 `docs/screenshots/v138-overview.png`、`v138-overview-mobile.png`，`docs/ACCEPTANCE_REPORT.md`/`acceptance_result.json` 已刷新。
- **计划与边界**：完整计划/结果/外部边界见 [`docs/V1.38-CLOSEOUT-PLAN.md`](V1.38-CLOSEOUT-PLAN.md)；R-30 现场设备联调、R-23 真实工地数据、监管平台凭证、R-31 现场评估集、R-10 GPU 生产训练仍待外部条件，不伪造。


## v1.39.0 品牌化发布：多语言 README、动态演示与截图门禁

- **品牌资产**：新增 `docs/assets/brand/logo.svg`、`banner.svg` / `banner.png`（1280×420 深色雷达主视觉）与 `logo.png`。
- **动态演示**：新增 `docs/assets/brand/demo.gif`（960×600，约 8 秒，3.2MB），由真实本地 FastAPI + 临时 SQLite + 8 个演示场景经 Playwright 逐帧录制，动线：态势总览 → 三维现场拖拽旋转 → 告警闭环 → 监测数据 → 返回总览；画面标注为合成演示数据。
- **多语言 README**：重写 `README.md`（重点先行、截图墙、30 秒启动、质量与真实边界），新增 `README.en.md`、`README.ja.md`、`README.es.md`，顶部统一四语言切换与版本/许可/技术栈徽章，删除旧长清单式介绍。
- **文档门禁**：新增 `tests/test_readme_v139.py` 2 项（四种语言 README 互相链接、banner/demo.gif/版本号存在、本地图片全部可解析且不再残留旧测试数）；版本号升至 `1.39.0`。
- **验证**：`pytest -q` 244 项 **242 passed / 2 skipped**；mypy 74 文件 0 错误；ruff / bandit 中高危 0 / compileall / node --check / build_web 通过；`tools/demo_acceptance.py` 8/8 场景、12 条告警、version 1.39.0，截图与验收报告已刷新。
- **边界**：v1.38 的外部边界保持不变（现场设备、真实工地数据、GPU 生产训练、行为模型现场评估、监管凭证），README 中如实披露，不宣称现场可用。


## v1.40.0 现场公开集评估与监管上报适配器

- **E1 明火/烟雾评估（R-31）**：`FireSmokeClassifier` 支持 2×2 非重叠分块 + 整帧概率叠加（`tile_grid` / `include_whole_frame`），`configs/safety_behaviors.json` 启用并写入公开集 calibration；新增 `tools/eval_fire_smoke.py`。公开 Fire 800 图 @0.45：整帧 recall 0.5866 / FP 3，分块 0.7772 / FP 4，组合 **0.7933 / FP 4 / F1 0.8821**；火焰组 295/330=0.8939；**烟雾组 3/415=0.0072 不可用**（报告 `docs/FIRE_SMOKE_PUBLIC_EVAL.md`）。
- **E4 施工现场 PPE 评估（R-23 模型侧）**：新增 `tools/eval_public_ppe.py` 映射 5 类评估。test 368 图 @0.45 F1 **0.6504** / mAP@50 **0.3975** / mAP@50-95 0.1953；hardhat AP50 0.5602、safety_vest 0.5414、person 0.5188、no_vest 0.3629、**no_helmet AP50 0.0043 / F1 0.05**；valid 555 图 @0.50 F1 0.6582 / mAP@50 0.4145 一致。真实工地 no_helmet 能力差，R6 未戴帽告警不可靠（报告 `docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md`）。
- **E3 GB28181（R-30）**：`gb28181_gateway.py` 新增可选 SIP Digest 鉴权（RFC 2617 401 challenge、MD5、qop=auth、nonce TTL、stale 判断、鉴权失败统计），`tools/gb28181_gateway.py` 增 `--auth` / `--realm`；仍未实现 INVITE/RTP/PS/TCP，现场未联调。
- **E5 监管上报**：`regulatory.py` 新增环境配置、上报载荷构造与 `submit_payload`（仅 HTTP 2xx 记已受理、`follow_redirects=False`、Bearer 可选）；`store.py` 新增 `regulatory_submissions` 表；`hse_api.py` 新增 `GET /api/regulatory/status`、`GET /api/regulatory/submissions`、`POST /api/regulatory/submit`（dry_run 预览不写历史、未配置不伪造、成功/失败留痕并审计、项目权限隔离）；HSE 新增「08 监管上报」页（导出 JSON/CSV、载荷预览、二次确认正式上报、RSK 映射表、历史上报回执），真实后端截图 `docs/screenshots/v140-hse-regulatory.png`、`v140-hse-regulatory-preview.png`、`v140-hse-regulatory-mobile.png`。
- **HSE 前端修复**：`refresh()` 忙碌时 `pendingRefresh` 排队避免初始加载期间页签点击被吞；统一 `render()` 更新标题/副标题/侧栏高亮；移除 `loadTab()` 重复渲染；`reg-layout` 移动端单列消除 29px 横向溢出。
- **测试与质量**：新增 `tests/test_engineering_v140.py` 9 项、`tests/test_readme_v140.py`；全量 253 项 **251 passed / 2 skipped**；mypy 76 文件 0 错误；ruff / bandit 中高危 0 / compileall / node --check / build_web 通过；`tools/demo_acceptance.py` 8/8 场景、12 条告警、version 1.40.0，截图 `v140-overview.png`、`v140-overview-mobile.png`。
- **外部边界**：E2 GPU 生产训练、E3 现场设备、E4 真实项目资料与 no_helmet 能力、E5 浙江平台接口规范/凭证、E1 现场标注集与烟雾模型均未解决，不伪造；详见 [`docs/V1.40-EVAL-REGULATORY-PLAN.md`](V1.40-EVAL-REGULATORY-PLAN.md)。


## v1.40.1 隐私清理：移除个人云存储直链与内部环境路径

- 清理 `prototype/index.html`、`prototype/twin.js`、`tools/build_web.py` 中 34 个个人云空间对象直链，改为仓库内 `web/assets/` 本地素材相对路径；`tools/build_web.py` 用统一前缀替换，公开仓库不再携带云空间对象 ID。
- 清理 `docs/V1.32-FULL-CLOSEOUT-PLAN.md` 中的内部 Agent 工作区截图脚本绝对路径，改为通用编译检查命令。
- 新增门禁测试：公开仓库文本文件不得包含个人云存储直链或内部 Agent 工作区路径；四语言 README 徽章同步 v1.40.1。
- 验证：全量 254 项 **252 passed / 2 skipped**；`tools/demo_acceptance.py` 8/8 场景、12 条告警、version 1.40.1；`test_repo_hygiene_v133` 构建可复现测试通过。
