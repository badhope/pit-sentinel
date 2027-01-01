# 基坑哨兵 · 开源参考能力覆盖矩阵与验收清单（v1.40.0）

> 目标：对照 5 个参考开源项目逐模块补齐能力、修复错误，确保可运行能力只比参考多、不比参考少；不整库照搬代码，不引入 AGPL/GPL 运行时依赖，不把参考仓库、模型权重或测试数据提交进公开仓。

## 1. 参考项目与许可边界

| 参考项目 | 许可 | 我们吸收的内容 | 明确不吸收 |
|---|---|---|---|
| Construction-PPE-Detection | MIT | CameraSource/CameraManager 思路、PPE 归属/平滑、姿态关键点区域、EventGate 时序门控、告警分发、摄像头台账/WS/HUD、违规导出 | `ppe.pt`（Ultralytics YOLOv8 AGPL 权重） |
| supervision | MIT | `DetectionsSmoother`、`PolygonZone`、`LineZone`、`MeanAveragePrecision` / `ConfusionMatrix` / `Precision` / `Recall` / `F1Score` | 整库二次封装，不重复造轮子 |
| rf-detr | Apache-2.0 | 训练/导出路线、RF-DETR 输出格式与通用 ONNX 检测器、辅助训练脚本 | 运行时 PyTorch/GPU 强依赖；训练不在本机执行 |
| full-stack-fastapi-template | MIT | `pydantic-settings` BaseSettings、Alembic 迁移、CI、健康/配置/安全告警思路 | 模板业务模型与前端框架，不替换现有单页前端 |
| frigate | MIT | Zone inertia/loitering/min_confidence、静止目标过滤/复核分级、字段级 diff 写库、SQLite WAL/索引/证据节流 | 整站 NVR/FFmpeg 录像/PTZ/多进程/GenAI 子系统 |
| RTMPose / rtmlib（v1.38 新增） | Apache-2.0 | `RTMPoseEstimator`：rtmlib 调用 RTMPose Body7 + YOLOX-M HumanArt ONNX，复用现有 COCO-17/PPE 区域/骨架标注 | 不引入 AGPL YOLOv8-pose 权重；不把未验证的工地姿态精度写成已验收 |
| Fire-Detection-Engine / Smoking YOLO26s（v1.38 新增） | Apache-2.0 权重 | `FireSmokeClassifier`、`SmokingVisionDetector`、`CompositeBehaviorDetector` 接入 `EdgePipeline` 行为事件 | 量化明火模型公开集泛化有限、吸烟仅单图验证，现场评估不宣称完成 |

## 2. 能力覆盖矩阵（参考项目 → 基坑哨兵）

### 2.1 Construction-PPE-Detection

| 核心能力 | 参考实现 | 基坑哨兵对应 | 超出项 / 验收 |
|---|---|---|---|
| PPE 多类检测 | `PPEDetector`（Ultralytics YOLOv8，10 类） | `YoloV8ONNXDetector` + `PPE_CLASSES` 10 类（letterbox/stretch 两种预处理）、`RFDETRGenericONNXDetector`、`YoloXDetector`/`ExcavatorRFDetector` 双模型 | 不依赖 ultralytics/torch；支持 YOLOv5/v8 与 RF-DETR ONNX；**真实 CC-BY-4.0 PPE YOLOv8n 权重实测** Hardhat/Person/Safety Vest/NO-Safety Vest 并触发 R6；下载脚本 `models/download_ppe_model.sh`（权重不入库） |
| 跟踪与平滑 | `IoUTracker` | `ByteTrackTracker`（类别感知）+ `supervision.DetectionsSmoother` | 用 ByteTrack 替代 IoU tracker，平滑框/置信度可开关；补抖动/禁用测试 |
| PPE 归属 | `ppe_assigner.py` bbox 比例区域 | `pitsentinel/ppe.py` `head_region/torso_region/overlap_fraction/assign_ppe/PPEStatusSmoother` | 同逻辑按字典检测改写；`min_item_overlap=0.3`；保持 11 项归属/平滑测试 |
| 姿态关键点 | `PoseEstimator`（YOLO pose） | `pitsentinel/pose.py` COCO-17 + `RTMPoseEstimator`（rtmlib + Apache-2.0 RTMPose/YOLOX ONNX）+ `YoloV8PoseONNXDetector` + IoU 贪心 `match_poses` | ONNX 解码 + 姿态区域（面部 5 点/肩髋 4 点），无姿态自动回退 bbox；v1.38 真图 3 人骨架 + PPE 归属，截图 `live-pose-demo.png`；真实工地多工况精度未评估 |
| 违规时序确认 | `ViolationChecker` persist/cooldown | `EventGate`（3 帧确认/10s 冷却/60s TTL） | 泛化为任意 `dedupe_key`；`risk_summary` 门控后重算风险分 |
| 摄像头源与多路管理 | `CameraSource/RTSPSource/FileSource/WebcamSource`、`CameraManager` | `pitsentinel/camera_manager.py` 同等抽象 + 每路独立 `EdgePipeline`、异步任务、MJPEG/JPEG | 修复文件源 EOF 无限空转；`/stream` 首帧等待 6 秒；自然结束回写台账 `is_active=false`；RTSP 断流按配置自动重连 |
| 摄像头台账 CRUD/恢复 | SQLAlchemy Camera 表、启动恢复 | SQLite `cameras` 表 + CRUD API + `restore` + lifespan 默认自动恢复（`PITSENTINEL_RESTORE_CAMERAS=0` 可关） | 比参考多：`PUT/DELETE` 运行中保护、按配置启动、`on_stopped` 回写 |
| 实时计数推送 | WebSocket 广播 | `CameraManager` 订阅队列 + `WS /api/cameras/{id}/counts/ws` | 15 秒心跳；前端轮询 + MJPEG 面板；HUD 增加安全帽/反光衣/未戴帽/未穿背心计数 |
| 告警通知 | `AlertDispatcher` + DB/Email/Webhook Handler | SQLite 告警闭环 + `WebhookNotifier` + `EmailNotifier`（SMTP/TLS/冷却/后台线程） | 双通道并行，失败不影响主流程；新告警去重触发 |
| 违规查询/导出 | `/violations` 分页 + CSV 导出 | `/api/alerts` 状态/域/摄像头/等级/limit/offset 过滤分页 + `/api/alerts/export.csv` | 字段更全（状态标签/证据/处置建议），UTF-8 BOM |
| 画面标注 | `frame_annotator.py` 骨架/人员违章标签/计数面板/告警 | `CameraManager._annotate` 检测框 + 姿态骨架 + 人员 No Helmet/No Vest 状态框 + 告警横幅 + 三行 HUD（含 PPE 计数） | 无需额外依赖，JPEG 压缩质量可配；补标注单测 |
| 视频文件处理 | `FileSource` | `FileSource` + `EdgePipeline.process_video` + 摄像头异步任务 | EOF 停止测试；`max_frames`/`sample_every` |
| 违规帧/证据片段 | 保存违规帧 `frame_path` | `ClipRecorder` 环形缓冲：触发前/后 MP4 片段 + 触发帧 JPEG 快照 + `index.json` 历史持久化/重启懒加载 + EOF/停止 flush + 告警按 dedupe_key 关联片段 + API/前端链接 + 对象存储归档 | 对应 Frigate event clips 思路；`tests/test_clips.py`（索引重启/清理/EOF 关联/懒加载/重连）+ 摄像头事件集成测试 |

### 2.2 supervision

| 核心能力 | 参考实现 | 基坑哨兵对应 | 验收 |
|---|---|---|---|
| 检测框/置信度平滑 | `DetectionsSmoother` | `ByteTrackTracker(smooth_boxes=True, smooth_length=5)` | 抖动平滑/关闭平滑测试 |
| 多边形区域计数/进出 | `PolygonZone` | `ZoneMonitor`（锚点判定、去抖、缺帧清理、in/out、滞留） + `EdgePipeline(zones=...)` | 区域进出/滞留/低置信过滤测试 |
| 越线计数 | `LineZone` | `LineMonitor` + `EdgePipeline(lines=...)` | 越线进出/轨迹号测试 |
| 模型评估 | `MeanAveragePrecision` / `MeanAverageRecall` / `ConfusionMatrix` / `Precision` / `Recall` / `F1Score` | `pitsentinel/metrics.py` + `POST /api/evaluation/detections` | mAP@50/75/50-95、mAR@100、P/R/F1@50/75、逐类别指标、混淆矩阵、FP/FN 测试 |
| 标注工具 | Box/Label/Polygon Annotator | 自研轻量 OpenCV HUD（不额外引入绘制依赖） | 真实视频帧截图验证 |

### 2.3 rf-detr

| 核心能力 | 参考实现 | 基坑哨兵对应 | 状态 |
|---|---|---|---|
| Apache-2.0 检测模型路线 | RF-DETR Nano/Small/Medium/Large | `ExcavatorRFDetector`（RF-DETR nano 部件聚合）、`RFDETRGenericONNXDetector`（通用多类/schema 映射，背景槽 + 逐类 sigmoid top-k） | 真实 excavator ONNX 推理通过；v1.38 合成与多类测试通过 |
| 训练/导出流程 | Lightning CLI + `model.export(format="onnx")` | `tools/rfdetr_ppe_pipeline.py`（`check` / `train --export`，类别名/类别数/梯度累积/worker 参数） | v1.38 无 GPU 下 3 图/1 epoch CPU 小样本真实训练并导出 109MB ONNX（不入库），样例图 17 个低置信 person 框；**GPU 生产训练与真实标注集验收未发生** |
| 导出 ONNX 接入 | — | `PITSENTINEL_PPE_MODEL` + `PITSENTINEL_PPE_ARCH=rfdetr` 接入摄像头管线 | 接入代码就绪，真实权重需训练/导出 |

### 2.4 full-stack-fastapi-template

| 核心能力 | 参考实现 | 基坑哨兵对应 | 验收 |
|---|---|---|---|
| 配置管理 | `pydantic-settings` BaseSettings | `pitsentinel/config.py::CoreSettings` + `pitsentinel/agent/config.py` | 环境变量覆盖/路径解析/生产告警测试 |
| 数据库迁移 | Alembic `env.py` + versions | `alembic.ini` + `alembic/env.py` + `versions/0001_initial_schema.py` + `schema_migrations` 轻量台账 | `alembic upgrade head` 子进程测试 + CI 步骤 |
| CI 流水线 | GitHub Actions lint/test | `.github/workflows/ci.yml`（ruff + alembic + pytest + 前端构建一致性；可选下载 ONNX） | 本地 123 项测试 + ruff 通过 |
| 鉴权/安全 | JWT/OAuth/OIDC | RBAC Key/HS256 JWT/OIDC RS256 + 角色权限 + 安全响应头 + CORS 白名单/生产告警 | 既有鉴权测试 + 安全头测试 |
| 测试分层 | pytest fixtures + Playwright | unittest 测试 123 项 + 真实后端/Playwright 前端截图验收 | 截图 `docs/screenshots/live-cameras-panel.png` |

### 2.5 frigate

| 核心能力 | 参考实现 | 基坑哨兵对应 | 验收 |
|---|---|---|---|
| 区域配置 | `ZoneConfig` inertia/loitering/filters | `ZoneMonitor` 的 `minimum_crossing_threshold`（inertia）、`loitering_seconds`、`min_confidence` | 区域/滞留/低置信过滤测试 |
| 静态目标复核 | `review/severity.py` 静止目标过滤 | `StaticObjectFilter` + `ReviewClassifier`（`EdgePipeline(review=True)`） | 静止时长/IoU、复核原因测试 |
| 事件写库 diff | `should_update_db` | 证据快照签名节流 + 告警字段级 diff 更新 + `latest_evidence` | 相同 upsert 保留 `updated_at`、变化才更新测试 |
| 存储加固 | SQLite WAL/indexes | `AlertStore/AgentStore/RagStore` WAL、`synchronous=NORMAL`、`busy_timeout=5000`、alerts 索引 | `test_storage.py` 全通过 |
| 多摄像头/WS | 相机状态/回调 | 台账+CRUD+恢复+WS 订阅+HUD | 真实 ONNX+测试视频+Playwright 跑通 |
| 未吸收 | 录像/FFmpeg/PTZ/GenAI | — | 与赛题 / 轻量部署目标不匹配，明确不照搬 |

## 3. 自有超出项（相对参考项目）

- **深基坑规则引擎 R1–R8**：机械交叉/回转半径/坡道异常/监测融合/临边防护/PPE/坑边堆载沉降融合/暴雨水位，参考项目均无。
- **8 个工程场景包**：深基坑、边坡、高支模、脚手架、塔吊升降机、隧道、桥梁、通用工地。
- **三维数字孪生**：Three.js + PBR/HDRI + cannon-es 刚体物理 + 第一人称漫游 + 8 场景 3D 标记/R5 围栏缺口/R6 PPE 部件隐藏/R7 警戒环/R8 雨幕。
- **Agent 闭环**：任务状态机、审批、SSE、持久化、提示注入防护、上下文压缩、RAG/VLM、FastMCP 只读工具面。
- **工业级配套**：证据回放与对象存储归档、SQLite/PostgreSQL 镜像、Prometheus/OTel、RBAC/OIDC、资产心跳、知识图谱、误报漏报评估、配置版本回滚、审计日志。
- **告警/台账**：告警状态闭环、CSV 导出、分页过滤、字段级 diff、SMTP+Webhook 双通道。

## 4. 验收清单（v1.38.0）

- 自动测试：**242 项收集（240 passed / 2 skipped）**：2 项跳过为需 `PITSENTINEL_E2E=1` 的可选 Playwright E2E，以及本机已安装 rfdetr 时跳过的“缺 rfdetr”子进程分支；v1.38 新增 `tests/test_engineering_v138.py` 8 项（RTMPose、明火/吸烟/复合行为、行为事件 EventGate、RF-DETR 背景槽多类解码）
- 静态与安全扫描：`mypy app.py pitsentinel tools` 74 文件 0 错误；`bandit -r app.py pitsentinel tools` 0 高危 / 0 中危（30 条 LOW 均复核归类为固定命令参数、环境变量名与有意忽略异常等）；`ruff check .` 通过；`node --check` 与 `tools/build_web.py` 通过
- 静态检查：`ruff check .` 通过；`tools/build_web.py` 与 `web/index.html` 一致；`shot.py prototype/index.html` 0 控制台错误 / 0 裂图
- 生产安全：`PITSENTINEL_PRODUCTION=1` 严格启动校验（匿名管理员/CORS */弱 JWT/无效鉴权配置阻断）+ `.env.example` + README 章节（R-09）
- PPE 评估：`tools/eval_ppe_dataset.py` 合成扩增 38 帧 / 342 框阈值扫描，报告 `docs/PPE_EVALUATION_REPORT.md`（推荐 conf=0.50，F1 0.9956，明确合成数据边界；R-02）
- 姿态权重（R-01，v1.38.0 完成）：改用 Apache-2.0 RTMPose Body7 + YOLOX-M HumanArt（rtmlib），真图推理 3 个 Pose 并完成 PPE 归属，`docs/screenshots/live-pose-demo.png`；不采用 AGPL YOLO-pose 权重
- RTSP 长时验收：MediaMTX + ffmpeg 真实 RTSP 流 30 分钟、2 次断流恢复（`docs/RTSP_SOAK_REPORT.md`）；修复重连首次失败直接退出 bug，`/api/cameras` 暴露 `reconnects`（R-03）
- 一键演示验收：`tools/demo_acceptance.py` 8/8 场景 + 12 告警/证据摘要 + 桌面/移动端截图，生成 `docs/ACCEPTANCE_REPORT.md` 与 `docs/acceptance_result.json`（R-04）
- MQTT 接入：可选 paho-mqtt 延迟导入 + SensorReading 校验 + 统一帧入口 + `/api/ready` 状态，fake client 测试 6 项（R-07）
- 性能基准：`tools/benchmark.py` 输出 `docs/BENCHMARK_REPORT.md`（规则 QPS/50 并发 frames/dashboard 延迟/PPE 单路 FPS）（R-08）
- 前端简洁视图：默认 simple 降噪，顶部一键切完整视图，主题面板简洁/舒适/紧凑，桌面+移动端真实截图（R-14）
- 真实 OIDC RS256 联调：本地 OIDC discovery + JWKS + RS256 验签 + 角色/权限走通，测试 3 项，文档 `docs/OIDC_INTEGRATION.md`（R-11）
- 多 worker 状态外置：memory/sqlite/redis 后端；双 uvicorn 共享 SQLite 互读 latest/版本号；测试 3 项，文档 `docs/MULTI_WORKER_STATE.md`（R-12）
- 真实端到端：真实后端 + `yolox_s.onnx`/`excavator_rfdetr_nano.onnx` + 18 帧测试视频，API 启停摄像头、`/snapshot` 200 JPEG、`/result` 返回 machinery/risk、Playwright 点击启动并显示 MJPEG 画面与计数
- 迁移：`alembic upgrade head` 可在空 SQLite 建全表，AlertStore 可继续使用
- 版本：v1.38.0；三端同步 GitHub/Gitee/GitCode；完整包已打包；R-15~R-23 见 `V1.23`~`V1.26`，v1.27 绑定/保留清理见 `REAL_ENGINEERING_V1.27.md`，v1.28 细看审计与外部缺口见 `AUDIT_V1.28_EXTERNAL_GAP.md`，v1.37 全仓 bug 扫描与外部库替换见 `AUDIT_V1.37_FULL_SCAN.md`；v1.37 全量 234 项：233 passed / 1 skipped（含 1 项可选 E2E）；外部对标未完成项 R-26~R-32 见 ROADMAP 十三节
- v1.37 真实后端验收：8/8 演示场景、12 条告警、version 1.37.0，桌面/移动截图 `docs/screenshots/v137-overview.png`、`docs/screenshots/v137-overview-mobile.png`
- v1.38.0 真实后端验收：8/8 演示场景、12 条告警、version 1.38.0，桌面/移动截图 `docs/screenshots/v138-overview.png`、`docs/screenshots/v138-overview-mobile.png`；行为模型接入与 RF-DETR CPU 冒烟见 `docs/V1.38-CLOSEOUT-PLAN.md`
- 界面截图：`docs/screenshots/live-cameras-clips.png`（桌面）、`live-cameras-clips-mobile.png`（移动端）、`live-ppe-demo.png`（真实 CC-BY-4.0 PPE 模型推理：3 人员/3 安全帽/3 反光衣）、`alert-clips.png`（告警证据片段与触发帧，桌面）、`alert-clips-mobile.png`（移动端）
- 清理：ONNX 权重（`models/*.onnx`）与临时测试 DB 不入公开仓/压缩包；参考仓库仅本地学习不提交

## 5. 已知边界（如实记录）

1. RF-DETR **生产训练**仍需 GPU、真实标注数据集；v1.38 仅完成无 GPU 下 3 图/1 epoch CPU 小样本真实冒烟训练与 ONNX 导出（置信度最高 0.216，非精度验收）；PPE 多类模型现使用 CC-BY-4.0 外部 ONNX 权重（下载脚本可选，不入库）。
2. 姿态已接入 Apache-2.0 RTMPose 并在单张公开真图验证 3 人骨架/PPE 归属；未做真实工地多工况姿态精度评估。明火/烟雾量化模型在公开 30+30 评估集上泛化有限（fire 21/30 argmax、2/30 >0.5），吸烟模型仅单图验证，均未做工地评估，不宣称现场可用。
3. 真实 RTSP 网络摄像头未做现场长时稳定性测试，仅完成文件视频源 + 真实推理模型的端到端验证；RTSP 走同一 `OpenCVCameraSource` 实现。
4. Frigate 的 NVR 录像/FFmpeg/PTZ/GenAI 子系统不在本项目范围，未吸收。


## 5. v1.40.0 现场公开集评估与监管上报补充

| 领域 | v1.40.0 新增/结论 | 证据 |
|---|---|---|
| R-31 明火/烟雾公开评估 | `FireSmokeClassifier` 支持 2×2 分块 + 整帧叠加；公开 Fire 800 图 @0.45 组合 recall 0.7933 / FP 4/55 / F1 0.8821，火焰组 0.8939，**烟雾组仅 0.0072 不可用**；吸烟仍未做公开集评估 | `docs/FIRE_SMOKE_PUBLIC_EVAL.md`、`docs/fire_smoke_public_eval.json`、`tools/eval_fire_smoke.py` |
| 真实施工现场 PPE 评估（R-23 模型侧） | 公开 Roboflow `constructionsite/ppe-fruwx` v5 test 368 图 @0.45 合并 F1 0.6504 / mAP@50 0.3975 / mAP@50-95 0.1953；valid 555 图 @0.50 F1 0.6582 / mAP@50 0.4145；**no_helmet AP50 0.0043 / F1 0.05 不可用**，R6 未戴帽告警需重训/换权重后复评 | `docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md`、`docs/construction_ppe_public_eval.json`、`docs/construction_ppe_public_valid_eval.json`、`tools/eval_public_ppe.py` |
| R-30 GB28181 信令 | UDP SIP REGISTER/MESSAGE 增可选 SIP Digest（401 challenge + MD5 + qop=auth + nonce TTL + stale），本地 UDP 环回测试；仍未实现 INVITE/RTP/PS/TCP，现场未联调 | `pitsentinel/gb28181_gateway.py`、`tools/gb28181_gateway.py`、`tests/test_engineering_v140.py` |
| 监管上报（R-29 / E5） | 通用 JSON POST 适配器 + `regulatory_submissions` 表 + `/api/regulatory/status|submissions|submit` + HSE「监管上报」页（导出/预览/确认上报/历史回执）；未配置返回 `not_configured`，仅 2xx 记受理，dry_run 不写历史；浙江平台真实 schema/签名/凭证未提供，未发送真实上报 | `pitsentinel/regulatory.py`、`pitsentinel/hse_api.py`、`web/hse.js`、`docs/screenshots/v140-hse-regulatory*.png`、`docs/V1.40-EVAL-REGULATORY-PLAN.md` |
| HSE 前端修复 | 初始加载期页签点击排队不丢、标题/侧栏高亮每次刷新同步、移动端监管布局单列无 29px 溢出 | `web/hse.js`、`web/hse.html`、`docs/screenshots/v140-hse-regulatory-mobile.png` |

**v1.40.0 验收**：全量 253 项收集（251 passed / 2 skipped）；新增 `tests/test_engineering_v140.py` 9 项、`tests/test_readme_v140.py`；mypy 76 文件 0 错误；ruff / bandit 中高危 0；真实后端 `tools/demo_acceptance.py` 8/8 场景、12 条告警、version 1.40.0；HSE 监管页桌面/移动/预览三张真实后端截图已查看。外部边界仍为 E1 现场标注集与烟雾模型、E2 GPU 生产训练、E3 现场设备联调、E4 真实项目资料与 no_helmet 能力、E5 浙江监管平台接口规范与凭证。
