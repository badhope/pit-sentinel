# 基坑哨兵 · 深基坑施工现场安全智能检测

赛题 06「深基坑施工现场安全智能检测」完整程序：**前端页面 + FastAPI 后端 + 多工程场景包 + 确定性规则引擎（深基坑 R1–R8）+ Agent 任务闭环 + 时序/审计/配置版本 + 可选边缘检测管线**。深基坑主线覆盖机械交叉、人员进入回转半径、坡道异常、监测融合，以及临边防护缺失/人员临边作业、个人防护违章、坑边堆载超限+地表沉降融合、暴雨工况地下水位骤升 8 个高频场景；并从深基坑主场景扩展到边坡、高支模、脚手架、塔吊/升降机、隧道/地铁、桥梁/高架、通用工地安全共 8 个工程场景域。

不是只有一个 HTML：前端页面由后端同源托管，页面里的场景触发、风险分、告警列表、告警流转和重置都会走后端 API 并写入 SQLite；3D 数字孪生、视频巡检、总览、告警闭环和监测数据在同一程序里联动。

> 开源参考能力覆盖与验收矩阵见 [`docs/CAPABILITY_MATRIX.md`](docs/CAPABILITY_MATRIX.md)（对照 Construction-PPE-Detection / supervision / rf-detr / full-stack-fastapi-template / frigate 的逐项能力与验收清单）。
> 后续完善计划书见 [`docs/ROADMAP.md`](docs/ROADMAP.md)（把剩余缺口、已有能力优化项、优先级、验收标准全部固化成可执行清单，后续按计划推进）。

## 界面预览

![基坑哨兵 · 夜间指挥总览](docs/screenshots/overview-dark.png)

| 工程安全知识图谱 | 系统中心 |
|---|---|
| ![安全图谱](docs/screenshots/safety-graph.png) | ![系统中心](docs/screenshots/system-center.png) |

| 三维数字孪生 | Agent 安全助手 |
|---|---|
| ![三维现场](docs/screenshots/twin-view.png) | ![Agent 安全助手](docs/screenshots/agent-assistant.png) |

| 告警证据回放 | 设备资产与心跳 |
|---|---|
| ![告警证据回放](docs/screenshots/evidence-replay.png) | ![设备资产与心跳](docs/screenshots/asset-ledger.png) |

| 告警证据片段与触发帧（桌面） | 告警证据片段与触发帧（移动端） |
|---|---|
| ![告警证据片段](docs/screenshots/alert-clips.png) | ![告警证据片段移动端](docs/screenshots/alert-clips-mobile.png) |

| 一键演示验收（R-04，真实后端 8/8 场景） | 一键演示验收 · 移动端 |
|---|---|
| ![一键演示验收](docs/screenshots/acceptance-overview.png) | ![一键演示验收移动端](docs/screenshots/acceptance-overview-mobile.png) |

| 监测数据与异常趋势 | 三路视频巡检 |
|---|---|
| ![监测数据](docs/screenshots/sensors-monitoring.png) | ![视频巡检](docs/screenshots/video-inspection.png) |

| 真实摄像头接入 · MJPEG 实时流与计数 | 摄像头台账 / 启停 / 快照 |
|---|---|
| ![真实摄像头接入与证据片段](docs/screenshots/live-cameras-clips.png) | 由 `/api/cameras` 系列接口驱动，完整程序模式下实时可用 |

### 真实多类 PPE 模型推理（可选 CC-BY-4.0 权重）

![真实 PPE 模型推理](docs/screenshots/live-ppe-demo.png)

> 使用 `models/download_ppe_model.sh` 下载的 CC-BY-4.0 施工 PPE YOLOv8n 权重（640×640 stretch）在摄像头管线中实测：3 名人员均检出安全帽与反光衣，HUD 计数为人员 3 / 安全帽 3 / 反光衣 3 / 机械 1。模型权重不随仓库分发。

| 3D 世界 · 第一人称步行/飞行 | 刚体物理 · 交通锥可被撞倒 |
|---|---|
| ![3D 世界](docs/screenshots/twin-world-mobile.png) | ![刚体物理](docs/screenshots/twin-physics.png) |

| 夜间 HDRI 环境与 PBR 照明 | CC0 扫描材质 / 沥青道路 / 砌块堆 / 刚体道具 |
|---|---|
| ![夜间 PBR](docs/screenshots/twin-night.png) | ![PBR 扩展贴图与刚体](docs/screenshots/twin-pbr-extra.png) |

| 临边防护缺失 / 人员临边（R5） | 个人防护违章 / 机械区（R6） |
|---|---|
| ![临边防护场景](docs/screenshots/twin-edge.png) | ![个人防护场景](docs/screenshots/twin-ppe.png) |

| 坑边堆载超限 + 地表沉降（R7） | 暴雨工况地下水位骤升（R8） |
|---|---|
| ![坑边堆载场景](docs/screenshots/twin-surcharge.png) | ![暴雨场景](docs/screenshots/twin-rain.png) |

## 一键启动（完整程序）

环境：Python 3.10+。

```bash
cd pit-sentinel
python3 -m pip install -r requirements.txt

# Linux / macOS
bash start.sh
# Windows
start.bat
```

默认地址：`http://127.0.0.1:8000/`（可改 `HOST` / `PORT`，如 `PORT=8080 bash start.sh`）。
接口文档：`http://127.0.0.1:8000/docs`

页面右上角会显示连接状态：

- 绿色 **「后端已连接 · SQLite」**：当前是完整程序模式，场景、风险、告警和流转都来自 FastAPI + SQLite；
- 灰色 **「静态演示模式」**：当前打开的是纯静态 HTML 演示页（例如线上 doubao 链接），未接后端。

## 完整程序模式能做什么

1. **首次打开自动初始化演示台账**：4 条告警（人员侵入 / 机械交叉 / 坡道异常 / 监测异常），状态分别为待确认、已确认、处置中、已销项，写入 SQLite。
2. **场景触发走真实规则引擎**：点击「机械交叉 / 人员进入半径 / 坡道异常 / 监测异常 / 临边防护 / 个人防护 / 坑边堆载 / 暴雨水位」8 个场景按钮，或总览「自动演示」、三维「自动巡检」时，前端调用 `POST /api/demo/run/{scenario}`，后端运行 `RiskEngine`（R1–R8）并写入/更新告警，前端再用 `/api/dashboard` 的结果刷新风险分、KPI、监测卡片与告警列表。
3. **告警闭环持久化**：确认告警 → 开始处置 → 确认销项，每一步调用 `POST /api/alerts/{id}/transition`；刷新页面或重启服务后状态仍从 SQLite 读回。
4. **重置演示态势**：「恢复初始态势」调用 `POST /api/demo/reset`，后端清空并重新灌入 4 条初始态势告警（其余 4 个专项场景由按钮/自动演示按需触发）。
5. **SSE 实时联动**：前端连接 `GET /api/events`；边缘端上报、其他标签页触发场景、告警流转或重置后，页面无需刷新自动接收最新 dashboard。
6. **三维现场本地化、PBR 材质与沉浸 3D 世界**：共 8 类高清 PBR 贴图（土壤、喷射混凝土、混凝土地坪、波纹钢板、碎石、防尘绿网、沥青路面、铺路钢板），每类均配套法线贴图与粗糙度贴图；其中混凝土地坪、沥青道路、碎石、波纹钢板来自 **ambientCG CC0 扫描 PBR 材质**，日/夜环境全景来自 **Poly Haven CC0 天空 HDRI**（完整来源与许可见 [docs/ASSETS_AND_LICENSES.md](docs/ASSETS_AND_LICENSES.md)）；车漆、围挡、塔吊、积水与玻璃采用 `MeshPhysicalMaterial` 清漆/透射/高光参数，并叠加径向接触阴影。三维场景加入坑周混凝土作业平台、南北两侧沥青施工道路、材料堆场铺路钢板、防尘绿网覆盖土堆、装配式蓝白波纹围挡、塔吊、材料堆场、照明灯杆、2048/4096 阴影与饱满 PBR 光照；围栏由立柱+两道水平防护栏杆构成，R5 场景中北侧护栏立柱与横杆真实打开形成缺口并叠加警示区、临边人员走位与悬浮标签；R6 场景中人物模型的安全帽与反光背心部件真实隐藏，并显示危险光圈、红色警示标与悬浮标签；R7/R8 增加堆载警戒环/箭头、暴雨雨幕粒子、湿润材质、坑底积水扩大与水位悬浮标签；所有素材与 `cannon-es` 物理引擎放在 `web/assets/`、`web/vendor/`，不依赖外网 CDN。物理模型：cannon-es 刚体世界（重力 9.82 m/s²、碰撞、摩擦、阻尼）放置 **13 件动态刚体**——4 个交通锥、1 个油桶、5 块可倒塌混凝土砌块、3 块坡道滚石，坑底/坡道/挡墙/坑外地面为静态刚体；玩家可用身体撞倒、按 G 施加踢击冲量、按 R 复位，掉出场景自动复位。塔吊吊钩采用风载 + 阻尼单摆模型持续摆动，渣土车加入悬架颠簸与俯仰；相机行走/跑动时塔吊回转、机械臂、渣土车、扬尘、警戒圈与告警动画持续运行。点击「进入 3D 世界」进入全屏第一人称步行/飞行：WASD/方向键移动、Shift 加速、空格跳跃或上升、C/Q 下降、F 切换步行与飞行、G 踢开道具、R 重置道具、鼠标锁定转向、左键拾取设备、移动端触控方向键。画质档位支持极致/高/均衡/流畅与自动适配：硬件 GPU 默认极致档（最高 4096 阴影、16x 各向异性、2x 像素比），无独立显卡的测试环境自动落流畅档；自动模式按帧率动态调分辨率与降档，界面实时显示渲染器与档位。
7. **可选边缘检测**：`pitsentinel/detector.py` 的 YOLOX（人员）+ RF-DETR（挖掘机部件/卡车）、四点透视标定、`trackers` ByteTrack 跟踪、`supervision` 标注、`httpx` 上报、`EdgePipeline` 和 `tools/run_edge_video.py`，用于真实视频/RTSP 接入。
8. **写实监控演示底图与证据回放**：三路视频巡检使用本地 AI 生成演示监控底图并叠加检测框、回转半径、预警标签与 HUD（明确标注为演示素材）；证据回放复用对应摄像头底图、取景角标、检测框/半径示意、生命周期时间线与关联传感器近 6 小时曲线。
9. **Agent 安全助手（Badseed 蓝本）**：页面右下角「安全助手」创建 AgentTask，读取现场/告警/传感器/知识库；SSE 推送任务快照、工具调用时间线与审批卡；唯一写工具 `create_alert_task` 任何模式都需人工审批；没有关闭告警、修改阈值、控制设备的工具；未配置模型或模型全部失败时自动降级本地规则模式；支持只读子智能体 `delegate_investigation` 并行调研。
10. **MCP 只读工具面**：用官方 FastMCP 挂载 `/mcp/`（Streamable HTTP），外部 Agent/IDE 可直接调用 7 个只读现场工具；`create_alert_task` 不经 MCP 暴露，防止绕过人工审批。
11. **多工程场景域**：`configs/domains/*.json` 声明式场景包（深基坑、边坡、高支模、脚手架、塔吊/升降机、隧道/地铁、桥梁/高架、通用工地），新增工程类型改配置即可；页面顶部「工程场景」可切换并触发对应演示。
12. **工业级数据底座**：传感器读数持久化时序表 `sensor_readings`（`/api/sensors`、`/api/sensors/{id}/history`）、不可变审计日志 `audit_log`（告警流转/Agent 审批/配置变更/场景演示）、阈值配置版本 `config_versions`（`GET/PUT /api/config/thresholds`）、就绪探针 `/api/ready`、运行指标 `/api/metrics`。
13. **可选写入鉴权与安全响应头**：设置 `PITSENTINEL_API_KEY` 后写接口需 `X-API-Key` 或 Bearer；`/api/health` 等只读接口仍可访问；响应统一带 `X-Trace-Id`、`X-Process-Time-Ms`、`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`。
14. **工业级主题与交互降噪**：昼间工地 / 夜间指挥 / 跟随系统三档主题与舒适 / 紧凑两档密度；导航按“态势感知 / 风险研判 / 系统治理”三组八视图分级；总览页低频操作收进「更多」菜单；告警页支持搜索、状态筛选、工程域筛选与一键复制摘要；`Ctrl / ⌘ + K` 打开命令面板；系统中心在移动端提供运行概览 / 基础设施 / 阈值配置 / 审计日志 / 版本记录分区标签，避免长页面堆叠。
15. **安全知识图谱与系统中心**：`pitsentinel/graph.py` 用 networkx 把工程场景域、风险规则、告警事件、监测点位、派单任务连成有向图并计算度中心性和 PageRank；前端用 ECharts 力导向图展示，工程域标签常显、告警/测点标签悬停显示并启用 `hideOverlap` 防重叠，点击告警节点跳转告警闭环并自动筛选，点击工程域节点切换图谱范围；系统中心汇总 `/api/ready`、`/api/metrics`、最近审计日志和阈值配置版本。
16. **告警证据回放与可追溯证据链**：`GET /api/alerts/{alert_id}/evidence` 返回结构化证据、帧快照、生命周期时间线与关联传感器近 6 小时时序；前端证据回放弹窗支持快照切换、10 秒时间轴回放、写实监控底图上的检测框/回转半径示意、生命周期时间线、关联监测曲线、证据片段与触发帧缩略图（MP4/JPEG 下载）、证据归档/PNG 导出和证据 JSON 一键复制。
17. **阈值在线治理与设备资产心跳**：系统中心支持 12 项阈值在线编辑、校验、版本回滚（`POST /api/config/thresholds/rollback/{version_id}`），首次修改前自动保存默认基线；设备台账 `GET /api/assets` 管理 3 台摄像头、4 个监测点、8 个边缘网关共 15 台资产，`POST /api/assets/{asset_id}/heartbeat` 按 300s / 900s TTL 判定在线 / 心跳延迟 / 离线并写入审计。
18. **PostgreSQL/PostGIS 可选镜像**：配置 `PITSENTINEL_PG_DSN` 后，告警、传感器读数、审计、配置版本、设备心跳、证据快照与评估样本自动镜像写入 PostgreSQL，告警/设备表带 `geometry(Point, 4326)` 空间列；未配置或连接异常自动降级 SQLite 主链路。`docker-compose.infra.yml` 提供 PostGIS 16 服务。
19. **证据对象存储归档**：`POST /api/alerts/{alert_id}/evidence/archive` 将完整证据包归档为 JSON 对象，`GET /api/evidence/archives` 查询；配置 S3 兼容存储（MinIO/OSS/COS）时走 S3，未配置落本地 `data/objects/`；前端证据弹窗支持「归档证据」与「导出证据图」。
20. **可观测性**：`/metrics` 输出 Prometheus 指标（HTTP 请求/耗时、告警、传感器采样、设备在线/延迟/离线、Agent 任务、评估样本、PostgreSQL 镜像与对象存储状态）；配置 `PITSENTINEL_OTEL_ENDPOINT` 后启用 OTLP/HTTP 追踪，`deploy/otel-collector.yaml` 提供 Collector 配置。
21. **RBAC / OIDC 身份认证与旁路试点评估**：支持 `PITSENTINEL_RBAC_KEYS` 静态 Key、HS256 JWT、OIDC RS256（JWKS/Discovery）三种模式；`viewer / operator / safety_manager / admin` 四级角色分权，`/api/auth/context` 返回当前身份与权限，写操作强制鉴权并写入操作人；`/api/evaluation/cases` 与 `/api/evaluation/summary` 支持按现场标注样本计算混淆矩阵、精确率、召回率、F1、误报率/漏报率；完整现场旁路试点与评估报告模板见 [docs/FIELD_PILOT_AND_EVALUATION.md](docs/FIELD_PILOT_AND_EVALUATION.md)。
22. **边缘事件时序确认与冷却**：`pitsentinel/edge_pipeline.py` 默认接入 `EventGate`（改编自 MIT 项目 Construction-PPE-Detection，见 [NOTICE](NOTICE)）：同一 `dedupe_key` 连续 3 帧命中后才输出事件，同键 10 秒冷却，60 秒未见自动清理状态；`engine.risk_summary()` 在门控后统一重算风险分/等级；演示 API 与直接 `/api/frames` 保持单帧即时触发（供赛题演示与边缘端已确认帧上报）。
23. **PPE 归属与轨迹平滑**：`pitsentinel/ppe.py` 逐条学习并改编 MIT 项目 Construction-PPE-Detection 的 `ppe_assigner.py`（头部/躯干区域、PPE 与人员框重合归属、按 track 多数投票滑窗），适配本项目的字典检测格式；`EdgePipeline(enable_ppe_assignment=True)` 可将原始 Person/Hardhat/Safety Vest 检测转换为 `no_helmet/no_vest` 供 R6 使用并抑制单帧漏检抖动；新增 `YoloV8ONNXDetector`（不依赖 ultralytics/torch，兼容 YOLOv5/v8 ONNX 输出，预置施工 PPE 10 类映射），设置 `PITSENTINEL_PPE_MODEL` 后摄像头管线自动走多类 PPE + 归属平滑。
24. **工程化加固**：SQLite 启用 WAL / `synchronous=NORMAL` / `busy_timeout=5000` 并补 `alerts(dedupe_key,status)`、`(status,created_at)`、`(created_at)`、`(domain)` 索引；`/api/frames` 相同证据按 `PITSENTINEL_EVIDENCE_MIN_INTERVAL_S`（默认 2s）节流写证据快照（参考 Frigate `should_update_db`）；新增 `.github/workflows/ci.yml`（ruff + pytest + 前端构建一致性检查）；新增 `schema_migrations` 迁移台账。
25. **多摄像头管理**：`pitsentinel/camera_manager.py` 提供 `CameraSource`（RTSP / 文件 / 本地摄像头）与 `CameraManager`：每路独立 `EdgePipeline` 异步任务、最新 JPEG 快照/MJPEG 流、最新检测结果与人数/机械/车辆/事件计数、结果回调持久化告警/证据/传感器；接口 `/api/cameras/start`、`/stop`、列表、`/snapshot`、`/stream`、`/result`。设置 `PITSENTINEL_ZONES_FILE` 可为摄像头管线加载危险区域 JSON。
26. **危险区域电子围栏与滞留**：`pitsentinel/zones.py` 基于 `supervision.PolygonZone`（锚点判定、最小越界帧数去抖、缺帧清理、进入/离开计数），叠加按轨迹的 `loitering_seconds` 滞留判定与外部轨迹号映射；可独立使用或挂到 `EdgePipeline(zones=...)` 输出 `result["zones"]`。
27. **supervision 平滑与检测模型评估**：`ByteTrackTracker` 默认接入 `sv.DetectionsSmoother` 按 tracker_id 平滑框与置信度（可 `smooth_boxes=False` 关闭）；新增 `pitsentinel/metrics.py` 基于 `supervision.metrics` 计算 mAP@50/mAP@75/mAP@50-95 与目标检测混淆矩阵，接口 `POST /api/evaluation/detections`。
28. **告警 webhook 通知**：`pitsentinel/notify.py` 支持 `PITSENTINEL_ALERT_WEBHOOK_URL`（逗号分隔多个）、超时与按 `dedupe_key` 冷却，新告警异步外发，不阻塞帧上报与摄像头推理，失败不影响主流程。
29. **配置收敛与生产安全启动校验**：`pitsentinel/config.py` 用 `pydantic-settings` 的 `BaseSettings` 统一 `PITSENTINEL_DB/DATA_DIR/CORS_ORIGINS/EVIDENCE_MIN_INTERVAL_S/CAMERA_JPEG_QUALITY/PRODUCTION/ALLOW_OPEN_AUTH`；生产模式仍开匿名管理员或 CORS `*` 时在 `/api/metrics` 输出 `runtime.warnings`；`PITSENTINEL_PRODUCTION=1` 时启动严格校验匿名管理员、CORS `*`、弱 JWT 密钥与无效鉴权配置，不通过直接报错阻断（R-09）。
30. **摄像头台账 CRUD 与恢复**：SQLite `cameras` 表持久化 `camera_id/name/source_type/source_uri/is_active/environment`；启动时登记并置 `is_active=true`，停止置 false；提供按登记配置启动（`POST /api/cameras/{id}/start`）、修改（PUT）、删除（DELETE）、批量恢复（`POST /api/cameras/restore`）；`GET /api/cameras` 合并台账与运行状态；修复文件视频源 EOF 后无限空转的 bug。
31. **WebSocket 计数推送与画面 HUD**：`CameraManager` 增加订阅队列广播，`WS /api/cameras/{id}/counts/ws` 实时推送检测框/人员/机械/车辆/事件/风险分；摄像头标注画面增加底部计数 HUD；`/stream` 对刚启动尚未出首帧的摄像头最多等待 6 秒再判定 404。
32. **多通道告警通知**：`WebhookNotifier` 之外新增 `EmailNotifier`（标准库 SMTP，支持 STARTTLS/465 SSL、多收件人、按 dedupe_key 冷却、后台线程发送），新告警同时投递已配置的 webhook 与邮件通道，失败不影响主流程。
33. **服务端告警 CSV 导出**：`GET /api/alerts/export.csv` 支持 `status/domain/camera_id/severity` 过滤，UTF-8 BOM 方便 Excel 打开。
34. **检测评估补齐 P/R/F1**：`POST /api/evaluation/detections` 在 mAP@50/75/50-95 与混淆矩阵基础上，增加 Precision / Recall / F1 的 @50 与 @75。
35. **越线与静止目标复核**：`LineMonitor` 基于 `supervision.LineZone` 统计越线进出与轨迹号；`ReviewClassifier` / `StaticObjectFilter` 参考 Frigate `review/severity.py` 识别长时间静止目标并给事件补充 `review/review_severity/review_reasons`；`EdgePipeline` 支持 `lines=` 与 `review=True` 输出 `result["lines"]` / `result["review"]`。
36. **RF-DETR 多类路线**：`RFDETRGenericONNXDetector` 支持 RF-DETR 导出的 `(dets, labels)` ONNX 与自定义类别/schema 映射（`PITSENTINEL_PPE_ARCH=rfdetr`）；新增 `tools/rfdetr_ppe_pipeline.py`（`check` / `train --export`，训练依赖 PyTorch/GPU，按需安装）；前端视频巡检页新增“真实摄像头接入”面板：填写 source_type/URI/抽帧间隔即可启停，实时展示 MJPEG 画面、帧数、检测计数与错误信息。
37. **姿态关键点感知 PPE（ONNX 路线）**：新增 `pitsentinel/pose.py`（COCO-17 关键点常量、`Pose.visible`、IoU 贪心 `match_poses`、通用 `YoloV8PoseONNXDetector` 解码 `(1,56,N)/(1,N,56)`，不依赖 ultralytics/torch）；`head_region`/`torso_region` 在有人体姿态时改用面部/肩髋关键点（对齐 Construction-PPE `pose.py` 与 `ppe_assigner.py` 的思路），无姿态自动退回人体框比例；设置 `PITSENTINEL_POSE_MODEL` 后摄像头管线自动把姿态匹配进 PPE 归属。
38. **Alembic 数据库迁移**：新增 `alembic.ini`、`alembic/env.py`（复用 `PITSENTINEL_DB`）、`alembic/versions/0001_initial_schema.py`（完整建表与索引）；`alembic upgrade head` 可与 `AlertStore` 轻量迁移台账共存；`requirements.txt` 增加 `alembic`，CI 增加迁移校验。
39. **启动恢复与优雅关闭**：FastAPI lifespan 合并 FastMCP 生命周期；`PITSENTINEL_RESTORE_CAMERAS=1` 时启动阶段按摄像头台账恢复 `is_active=true` 的任务，关闭时统一停止所有摄像头任务。
40. **告警查询与写入优化**：`GET /api/alerts` 增加 `domain/camera_id/severity/limit/offset` 过滤与分页（返回 `total`）；`AlertStore.upsert_events` 参考 Frigate `should_update_db` 做字段级 diff，内容完全一致时不再无意义 UPDATE、保留 `updated_at`。
41. **告警证据片段录制**：新增 `pitsentinel/clips.py::ClipRecorder`：环形帧缓冲保留触发前 `PITSENTINEL_CLIP_PRE_SECONDS`（默认 3s），事件触发后继续录制 `PITSENTINEL_CLIP_POST_SECONDS`（默认 5s）自动写 MP4 片段与触发帧 JPEG 快照；文件名安全校验防路径穿越；同一 `dedupe_key` 防抖；停止摄像头/关闭服务时 flush 未完成片段；接口 `/api/cameras/{id}/clips` 与 `/api/cameras/{id}/clips/{name}`；前端摄像头面板展示最近证据片段链接。
42. **逐类别检测评估与默认启动恢复**：`POST /api/evaluation/detections` 新增 `per_class`（AP50 / mAP50-95 / P / R / F1 @50/@75）；`PITSENTINEL_RESTORE_CAMERAS` 默认改为 `1`（设为 `0` 可关闭），启动时默认按台账恢复运行中的摄像头任务。
43. **证据片段索引持久化与 EOF 收尾**：`ClipRecorder` 把片段历史写入 `index.json`，重启/重新打开摄像头后仍可查询已有片段；超出 `max_history` 的旧片段文件同步清理；摄像头自然 EOF/异常退出时 `finally` 也会 `flush()` 未完成片段，不再只依赖手动停止。
44. **告警与片段关联**：`CameraManager.find_clips(dedupe_key)` 跨摄像头按事件查片段；新增 `GET /api/alerts/{alert_id}/clips`，`/api/alerts/{alert_id}/evidence` 证据包自动附带匹配片段及 `clip_url / snapshot_url`。
45. **告警时间过滤与前端 WebSocket 计数**：`GET /api/alerts` 与 `/api/alerts/export.csv` 新增 `since/until` 时间戳过滤；前端真实摄像头面板在选中运行中摄像头时建立 `/api/cameras/{id}/counts/ws` WebSocket 实时刷新计数，断线/不支持时保留 3 秒轮询兜底。
46. **片段目录懒加载与 RTSP 断流重连**：`CameraManager` 在未启动摄像头时按 `data/clips/<camera_id>/index.json` 懒加载历史片段（重启后告警/界面仍可查）；RTSP 源读到 EOF/断流时按 `PITSENTINEL_RTSP_RECONNECT_ATTEMPTS`（默认 3）与 `PITSENTINEL_RTSP_RECONNECT_DELAY_S`（默认 2s）自动重连，重连期间保持同一摄像头台账。
47. **告警片段对象存储归档**：新增 `POST /api/alerts/{alert_id}/clips/archive`（需 `evidence.archive` 权限），把告警关联的本地 MP4 片段与触发帧 JPEG 上传到对象存储（S3 / 本地 `data/objects`），写入审计日志。
48. **界面与验收截图**：修复浅色主题下真实摄像头表单输入框对比度（变量 `--text` 未定义导致浅色字 → 改用 `--ink`）；真实后端恢复运行摄像头、MJPEG 实时流、计数条与“最近证据片段”链接在桌面/移动端均完成截图验收（`docs/screenshots/live-cameras-clips.png`、`live-cameras-clips-mobile.png`）。
49. **画面标注升级（对照 Construction-PPE frame_annotator）**：`CameraManager._annotate` 支持绘制 COCO-17 人体骨架（关键点置信度 ≥0.5）；把 `no_helmet/no_vest` 违章框按 track_id/框 IoU 关联到对应人员框，人员框按违章显示红/橙/绿并标注 `ID P-001 | No Helmet | No Vest`，不再重复绘制两层违章框；`EdgePipeline` 结果新增 `poses` 序列化；`NOTICE` 补充 pose/annotate 归属。
50. **评估与告警细节**：检测评估新增 `mar_100`（supervision `MeanAverageRecall`）；新增 `GET /api/alerts/{alert_id}` 单条告警详情接口。
51. **真实多类 PPE 模型接入与实测**：新增 `models/download_ppe_model.sh`（CC-BY-4.0 施工 PPE 10 类 YOLOv8n，12MB，可选下载不入库）；`YoloV8ONNXDetector` 增加 `resize_mode=letterbox|stretch`（适配 640×640 拉伸训练权重）与小写类别映射；真实人员图片实测输出 Hardhat/Person/Safety Vest/NO-Safety Vest 等，经 `EdgePipeline(enable_ppe_assignment=True)` 触发 R6 未穿反光背心事件；补 stretch 反算与真实模型加载测试；`EdgePipeline` 新增 `ppe_status` 汇总，修复 PPE 归属后摄像头 HUD/WS 的安全帽/反光衣计数为 0 的 bug；真实后端 + 该模型 + 人员视频截图验收见 `docs/screenshots/live-ppe-demo.png`（人员 3 / 安全帽 3 / 反光衣 3）。

52. **生产安全加固收口（R-09）**：`PITSENTINEL_PRODUCTION=1` 启动时执行严格安全校验（禁止匿名管理员/CORS `*`/弱 JWT 密钥/无效鉴权配置），错误信息逐条列出修复项；新增 `.env.example` 生产配置模板与 README 生产部署章节；演示默认行为不变。

53. **PPE 检测器精度评估与阈值标定（R-02）**：新增 `tools/eval_ppe_dataset.py` 与 `configs/ppe_eval_annotations.json`，用单张 AI 生成演示素材扩增 38 帧（342 个真实框：person/hardhat/safety_vest），真实 CC-BY-4.0 PPE ONNX 权重跑 0.30/0.35/0.45/0.50/0.60/0.70 阈值扫描；报告见 [`docs/PPE_EVALUATION_REPORT.md`](docs/PPE_EVALUATION_REPORT.md)（推荐 `PITSENTINEL_DET_CONF=0.50`，F1 0.9956；明确标注合成数据边界与无负样本限制）。R-01 真实姿态权重在 v1.19 因只有 AGPL 来源标记阻塞；v1.38.0 已改用 Apache-2.0 RTMPose 路线完成（见下文 61）。

54. **RTSP 真实流长时验收与断流重连（R-03）**：`CameraEntry.reconnects` 累计重连尝试次数并在 `GET /api/cameras` 暴露 `reconnects`；修复 RTSP `connect()` 首次重连失败直接 `break`、不按 `PITSENTINEL_RTSP_RECONNECT_ATTEMPTS` 连续重试的真实 bug（改为 while 循环重试）；本地 MediaMTX v1.9.3 + ffmpeg 真实 RTSP 流连续挂机 **30 分钟**、计划断流 2 次均自动恢复（8841 帧、平均 4.991 fps、稳态 RSS 约 337MB / 线程 30 无泄漏）；报告见 [`docs/RTSP_SOAK_REPORT.md`](docs/RTSP_SOAK_REPORT.md)；新增 `test_rtsp_reconnect_retries_after_failed_connect` 测试。
55. **赛题 06 一键演示验收（R-04）**：新增 `tools/demo_acceptance.py`，一条命令启动临时 FastAPI + SQLite → 灌入并执行 8 个演示场景 → 抓取 dashboard/告警/证据/片段摘要 JSON → Playwright 桌面与移动端截图 → 生成 [`docs/ACCEPTANCE_REPORT.md`](docs/ACCEPTANCE_REPORT.md) 与 `docs/acceptance_result.json`；实测 8/8 场景全部返回、12 条告警/12 份证据包可读取、144 项测试收集；README 命令：`python3 tools/demo_acceptance.py`（可选 `--video /path/video.avi` 验证片段录制）。

56. **MQTT 传感器接入（R-07，可选依赖）**：新增 `pitsentinel/mqtt_ingest.py`（延迟导入 `paho-mqtt`，`requirements-mqtt.txt`）；`PITSENTINEL_MQTT_URL/TOPIC` 配置后订阅 JSON 消息（单条/数组/`{"readings":[...]}`），校验为 `SensorReading` 后进入统一 `FrameIn` 入口写时序+规则评估+告警；未配置不启用、未装依赖不影响启动；`GET /api/ready` 的 `checks.mqtt` 暴露连接/消息/解析错误状态并脱敏 URL；fake client 测试 6 项；见 [`docs/MQTT_INTEGRATION.md`](docs/MQTT_INTEGRATION.md)。
57. **性能基准与并发压测（R-08）**：新增 `tools/benchmark.py`：规则引擎单进程 QPS、`/api/frames` 50 并发、`/api/dashboard` 读取延迟、真实 PPE ONNX 单路推理 FPS；报告 [`docs/BENCHMARK_REPORT.md`](docs/BENCHMARK_REPORT.md)（本机 50 并发 p95 约百毫秒级、PPE 单路 CPU 约十几 FPS，报告里给复现命令与边界）。
58. **前端简洁视图与信息降噪（R-14）**：默认信息密度改为「简洁」——隐藏解释性长段落、note 提示、副标题、领域切换条、概览次要传感器面板与次要统计卡，把 8 个场景触发收成横向滚动单行，页面高度明显降低；顶部「简洁视图 / 完整视图」一键切换，主题面板新增简洁/舒适/紧凑三档并持久化；E2E/静态检查 0 错，真实后端桌面与移动端截图见 `docs/screenshots/acceptance-overview*.png`。
59. **真实 OIDC RS256 联调（R-11）**：新增本地测试 OIDC 提供商 `tools/oidc_local_idp.py`（真实 RSA 签名 + `/.well-known/openid-configuration` + JWKS HTTP 服务）与 `tests/test_oidc_integration.py` 3 项——验证 discovery→JWKS→RS256 验签、admin/viewer 角色映射、错误 audience/issuer/篡改 token 拒绝、FastAPI 写接口匿名 401 / viewer 403 / admin 200；配置步骤与 Keycloak/Authentik 生产配置见 [`docs/OIDC_INTEGRATION.md`](docs/OIDC_INTEGRATION.md)。边界：本地测试 IdP 验证完整 OIDC 协议栈，未在真实 Keycloak 登录页做浏览器 SSO。
60. **多 worker 状态外置（R-12）**：新增 `pitsentinel/state_backend.py`（`memory` 默认 / `sqlite` 共享表原子版本号 / `redis` 可选延迟导入）；`app.py` 的 `/api/frames`、摄像头入库、演示场景、seed/reset、`/api/state`、`/api/dashboard`、`/api/events` 统一走共享最新态与版本号；`/api/ready` 暴露 `checks.state_backend`；`tests/test_state_backend.py` 3 项；双 uvicorn 实例共享 SQLite 实测互读最新场景与版本号；说明见 [`docs/MULTI_WORKER_STATE.md`](docs/MULTI_WORKER_STATE.md)。
61. **合规姿态权重 RTMPose（R-01，v1.38.0）**：新增 `pitsentinel.pose.RTMPoseEstimator`（`rtmlib 0.0.16` + Apache-2.0 RTMPose Body7 + YOLOX-M HumanArt 人体检测 ONNX），不手写 SimCC 解码；拆开人体检测与姿态推理，无人体框时返回空避免假姿态；`PITSENTINEL_POSE_BACKEND=rtmpose` 或 `PITSENTINEL_RTMPOSE_MODEL` 启用，旧 YOLO-pose 路径保留；真图实测 3 人骨架与 PPE 归属正常，截图 `docs/screenshots/live-pose-demo.png`；下载脚本 `models/download_pose_model.sh`。
62. **行为视觉权重：明火/烟雾与吸烟（R-31，v1.38.0）**：新增 `FireSmokeClassifier`（Apache-2.0 `Fire-Detection-Engine-ONNX` 量化权重，3 类 softmax）与 `SmokingVisionDetector`（Apache-2.0 `Smoking-detection-YOLO26s` 权重导出 ONNX）；`configs/safety_behaviors.json` 新增 `vision.fire_classifier`/`vision.smoking_classifier`，`/api/behaviors` 返回就绪状态；`EdgePipeline` 支持 `behavior_detector` 并把行为命中转为告警事件（经 EventGate 门控）；明火样例命中 0.85 并生成事件，截图 `docs/screenshots/live-fire-behavior-demo.png`。**边界**：公开 Fire 30+30 评估集上量化模型泛化有限（fire 仅 21/30 argmax 正确、2/30 >0.5），吸烟仅单图验证，均未做真实工地评估，不可宣称现场可用。
63. **RF-DETR CPU 小样本真实训练与导出（R-10 代码侧，v1.38.0）**：`tools/rfdetr_ppe_pipeline.py` 修复 `num_classes/class_names` 传递，新增 `--class-names/--num-classes/--grad-accum-steps/--num-workers` 与 `check` 的 `torch_version/gpu_available`；`RFDETRGenericONNXDetector` 修复背景第 0 槽解码与逐类 sigmoid 多标签 top-k；无 GPU 环境下完成 3 张训练图/1 epoch 的 `RFDETRNano(num_classes=1)` CPU 冒烟训练并导出 109MB ONNX（未入库），加载样例图得到 17 个低置信 person 框（最高 0.216）。**边界**：不是生产 GPU 训练/精度验收，真实标注数据与 GPU 训练仍待外部条件。

## 深基坑 R1–R8 规则场景

| 规则 | 场景 / 触发帧 | 判定与分级 | 前端与 3D 联动 |
|---|---|---|---|
| R1 | 人员进入机械旋转半径（`intrusion`） | 人员进入默认 6.5 m 回转半径 → 高风险 | 夜间作业面视频框 + 回转半径 + 人员危险光圈 |
| R2 | 机械交叉作业（`cross`） | 挖掘机与渣土车间距低于 5 m → 高风险 | CAM-01 间距连线 + 危险连线 |
| R3 | 坡道车辆状态异常（`ramp`） | 速度 > 15 km/h 或横向偏移 > 0.35 m → 高风险 | CAM-02 坡道轨迹 + 坡道行驶动画 |
| R4 | 监测读数异常/融合升级（`sensor`） | 轴力/锚索变化速率、沉降/水位超阈值；同帧存在视频违章升级高风险 | 监测曲线 + 测点标记 + 告警证据曲线 |
| R5 | 临边防护缺失 / 人员临边作业（`edge`） | 护栏缺失/临边敞开；人员距危险点 ≤ 3 m 升级高风险，否则中风险 | CAM-01 临边缺口 + 人员框；3D 北侧临边缺口警示区与人员 |
| R6 | 个人防护违章（`ppe`） | 未佩戴安全帽/未穿反光背心；机械回转半径内或夜间缺反光衣升级高风险 | CAM-03 检测框；3D 人员危险光圈 + 红色警示标 |
| R7 | 坑边堆载超限 + 地表沉降融合（`surcharge`） | 堆载 > 20 kPa 或距坑边 < 2 m 触发；同帧地表沉降超阈值/速率异常升级高风险 | 沉降卡片实时更新；3D 坑边砌块堆警戒环与箭头 |
| R8 | 暴雨工况地下水位骤升（`rain`） | 雨雾工况下地下水位 1h 变化 ≥ 0.45 m（1.5 倍预警速率）→ 高风险 | 视频雨幕 + 水位/沉降标签；3D 雨幕粒子、湿润材质与积水扩大 |

> R6 在低照度/夜间工况下对未穿反光背心自动升级；R7/R8 的判定阈值可在「系统中心 → 阈值配置」在线编辑并保留版本历史。三维现场中 R5 会真实打开围栏缺口、R6 会隐藏人员模型的安全帽与反光背心，并为 R5–R8 显示悬浮告警标签。

## 目录结构

```text
pit-sentinel/
├── app.py                  # FastAPI 装配层：页面托管、生命周期、核心接口与路由挂载
├── pitsentinel/
│   ├── access.py           # 身份/项目角色/写权限白名单/项目读取范围策略
│   ├── auth.py             # RBAC Key / HS256 JWT / OIDC RS256 身份与权限
│   ├── api_models.py       # FastAPI 请求/响应 Pydantic 模型
│   ├── hse_api.py          # HSE 路由工厂（人员证书/巡检/危险源/作业票/事故/提醒/监管导出）
│   ├── store.py            # SQLite 台账：告警/监测/工单/HSE/IFC/项目/审计/保留策略
│   ├── engine.py / domains.py / graph.py / regulatory.py / evaluation.py   # 规则、场景包、知识图谱与评估
│   ├── detector.py / tracking.py / ppe.py / pose.py / zones.py / calibration.py   # 视觉检测与跟踪内核
│   ├── camera_manager.py / edge_pipeline.py / rtsp.py / clips.py   # 摄像头、边管线、RTSP 探测与证据片段
│   ├── ifc_bim.py / bim.py / forecast.py / reports.py / behaviors.py   # BIM、预测、报告、行为规则/模型适配
│   ├── gb28181_gateway.py  # 本地 UDP SIP 国标信令接收器（代码侧，field_validated=false）
│   ├── notify.py / object_store.py / observability.py / pg_mirror.py / state_backend.py / metrics.py
│   └── agent/              # Agent 任务机/工具/审批/上下文压缩/注入防护/RAG/VLM/MCP
├── prototype/              # 前端源码壳（修改入口）
│   ├── index.html          # HTML 骨架 + @include 占位
│   ├── styles.css / app.js / twin.js   # 样式、主站脚本、Three.js 三维现场模块
├── web/
│   ├── index.html          # 由 tools/build_web.py 生成的单文件主站
│   ├── hse.html / hse.js   # 独立 HSE 管理台
│   ├── assets/ / vendor/   # 本地贴图、模型与 Three.js / ECharts 依赖
├── tests/                  # 217 项自动测试（pytest；含 1 项可选 Playwright E2E）
├── tools/                  # 构建、验收、基准、RTSP/国标探测、演示与保留清理脚本
├── configs/ knowledge/ deploy/ docs/ models/ alembic/
├── docs/ARCHITECTURE.md    # 模块边界与扩展约定
├── docs/ROADMAP.md         # 外部对标计划、完成项与外部阻塞
├── docker-compose.infra.yml # 可选 PostgreSQL/PostGIS + MinIO + OTel Collector
├── requirements.txt
└── start.sh / start.bat
```

## API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 同源前端页面 `web/index.html` |
| GET | `/api/health` | 服务健康检查 |
| GET | `/api/dashboard` | 前端聚合状态：最新帧结果 + 告警 + 统计 |
| GET | `/api/events` | SSE 实时推送 dashboard（`sse-starlette`） |
| POST | `/api/demo/run/{scenario}` | 执行一次演示场景：cross / intrusion / ramp / sensor / edge / ppe / surcharge / rain |
| POST | `/api/demo/seed` | 清空并重新灌入初始演示数据 |
| POST | `/api/demo/reset` | 恢复初始演示态势（同 seed） |
| GET | `/api/demo/{scenario}` | 返回示例边缘帧（供手工 POST `/api/frames` 调试） |
| POST | `/api/frames` | 接收边缘端检测帧，运行规则引擎并写台账 |
| POST | `/api/cameras/start` | 启动一路 RTSP/文件/摄像头并登记台账（`camera_id`, `name`, `source_type`, `source_uri`, `sample_every`, `environment`） |
| POST | `/api/cameras/restore` | 按台账 `is_active=true` 批量恢复摄像头任务 |
| POST | `/api/cameras/{id}/start` | 按已登记配置启动摄像头（`?sample_every=`） |
| PUT / DELETE | `/api/cameras/{id}` | 修改（运行中拒绝）/ 删除摄像头配置 |
| POST | `/api/cameras/{id}/stop` | 停止摄像头推理任务并标记台账 `is_active=false` |
| GET | `/api/cameras` | 合并台账与运行状态：帧数、最新计数、错误、是否 running |
| WS | `/api/cameras/{id}/counts/ws` | WebSocket 实时推送计数与风险分（15s 心跳） |
| GET | `/api/cameras/{id}/snapshot` | 最新标注 JPEG 快照 |
| GET | `/api/cameras/{id}/stream` | MJPEG 实时流（首帧等待最多 6s） |
| GET | `/api/cameras/{id}/result` | 最新检测/规则结果（含 zones / lines / review） |
| GET | `/api/cameras/{id}/clips` | 最近证据片段列表（MP4/快照/事件/帧数/时间） |
| GET | `/api/cameras/{id}/clips/{name}` | 下载证据片段 MP4 或触发帧 JPEG 快照 |
| GET | `/api/state` | 最近一帧结果 + 告警 + 统计 |
| GET | `/api/alerts/{alert_id}` | 单条告警详情（不存在返回 404） |
| GET | `/api/alerts` | 告警列表，支持 `status/domain/camera_id/severity/since/until/limit/offset` 过滤分页并返回 `total` |
| GET | `/api/alerts/export.csv` | 告警台账 CSV 导出（支持 status/domain/camera_id/severity 过滤） |
| GET | `/api/alerts/{alert_id}/evidence` | 告警证据包：结构化证据、帧快照、生命周期时间线、关联传感器时序、匹配证据片段 |
| GET | `/api/alerts/{alert_id}/clips` | 按告警 `dedupe_key` 查询关联的证据片段与快照 URL |
| POST | `/api/alerts/{alert_id}/clips/archive` | 将告警关联的 MP4/JPEG 片段归档到对象存储并写审计 |
| POST | `/api/alerts/{alert_id}/evidence/archive` | 归档告警证据包到对象存储（S3/本地），写审计 |
| GET | `/api/evidence/archives` | 查询证据归档列表，可按 `?alert_id=` 过滤 |
| POST | `/api/alerts/{alert_id}/transition` | 告警流转：`confirm` / `start` / `close` |
| GET | `/api/agent/status` | Agent 模型/工具/降级状态 |
| POST | `/api/agent/tasks` | 创建 AgentTask（`prompt`, `mode`: plan/confirm/auto, `role`） |
| GET | `/api/agent/tasks/{id}` | 任务快照：状态、事件时间线、审批、结果 |
| GET | `/api/agent/tasks/{id}/stream` | SSE `event: task` 完整快照（`X-Pitsentinel-SSE-Schema: pitsentinel.agent.v1`） |
| POST | `/api/agent/tasks/{id}/cancel` | 取消任务 |
| POST | `/api/agent/tasks/{id}/events/{event_id}/approval` | 审批：`{"decision":"allow"|"deny"}` |
| GET | `/api/agent/dispatch-tasks` | 查看 Agent 创建的派单任务 |
| GET | `/api/agent/metrics` | Agent 任务/工具/降级/注入/派单统计 |
| GET | `/api/domains` | 列出 8 个工程场景包及规则摘要 |
| POST | `/api/domains/{id}/demo` | 触发该工程场景域演示并写入台账/时序 |
| GET | `/api/sensors` / `/api/sensors/{id}/history` / `/api/sensors/overview` | 传感器通道、持久化时序与测点总览（最新值/变化率/阈值/小时序） |
| GET | `/api/audit` | 告警流转/Agent 审批/配置变更/场景演示审计日志 |
| GET/PUT | `/api/config/thresholds` | 深基坑阈值配置与版本历史 |
| POST | `/api/config/thresholds/rollback/{version_id}` | 回滚到指定阈值配置版本并生成新版本/审计 |
| GET | `/api/assets` | 设备资产台账与在线/心跳延迟/离线汇总，可按 `kind` / `domain` / `status` 过滤 |
| POST | `/api/assets/{asset_id}/heartbeat` | 上报设备心跳并更新台账状态、写入审计 |
| GET | `/api/auth/context` | 当前身份上下文：subject / role / permissions / 认证模式 |
| GET | `/api/evaluation/summary` | 误报漏报评估汇总：混淆矩阵、Precision/Recall/F1/FAR/准确率、分规则结果 |
| GET/POST | `/api/evaluation/cases` | 查询/录入现场标注评估样本（需 `evaluation.write` 权限） |
| POST | `/api/evaluation/detections` | 检测模型级评估：批量预测/真值 → mAP@50/75/50-95、P/R/F1、逐类别指标与混淆矩阵 |
| GET | `/metrics` | Prometheus 文本指标（HTTP、告警、资产、Agent、评估、基础设施状态） |
| GET | `/api/graph?domain=` | 工程安全知识图谱（nodes/links/categories/summary/top_nodes） |
| GET | `/api/ready` / `/api/metrics` | 就绪探针与运行指标 |
| POST | `/mcp/` | FastMCP Streamable HTTP 只读工具面（7 个只读工具，无写工具） |

动作顺序：`pending --confirm--> confirmed --start--> in_progress --close--> closed` → 中文状态：待确认 → 已确认 → 处置中 → 已销项。

## 测试

```bash
python3 -m pip install -r requirements.txt
python3 -m pytest -q
python3 -m ruff check .
node --check prototype/app.js && node --check prototype/twin.js && node --check web/hse.js
```

当前 **242 项自动测试（240 passed / 2 skipped）**：2 项跳过分别为需 `PITSENTINEL_E2E=1` 的可选 Playwright E2E，以及本机已安装 rfdetr 时跳过的“缺 rfdetr 依赖”子进程分支；`PITSENTINEL_E2E=1 python3 -m pytest tests/test_e2e_playwright.py -q` 可运行真实浏览器 E2E。覆盖规则引擎 R1–R8、场景域、时序/冷却、摄像头与 RTSP 探测、PPE/姿态/行为规则适配、GB/T 28181 本地 SIP 信令、SQLite/PostgreSQL 镜像、对象存储证据归档、RBAC/JWT/OIDC 与项目级隔离、HSE 人员证书/巡检/危险源/作业票/事故、浙江 RSK 导出、提醒/保留策略、Agent 与 MCP、前端模块化构建与仓库卫生门禁。

## 前端修改后的同步方式

主站源码已模块化为 `prototype/index.html` + `styles.css` + `app.js` + `twin.js`，只改 `prototype/` 源文件，然后重新构建：

```bash
cd pit-sentinel
python3 tools/build_web.py                         # 生成 web/index.html（本地依赖 + 后端标记）
python3 tools/build_web.py --static-out out.html   # 可选：独立静态发布页（远端资源、无后端标记）
```

`web/index.html` 必须与构建结果一致（仓库卫生测试会校验）；线上纯静态演示页使用 `--static-out` 产物，不依赖后端。

## 边缘检测与真实视频接入

```bash
cd pit-sentinel
bash models/download_model.sh          # YOLOX-S，OpenCV Zoo，Apache-2.0
bash models/download_excavator_model.sh # RF-DETR nano，Apache-2.0
bash models/download_ppe_model.sh       # 可选：CC-BY-4.0 施工 PPE 10 类 YOLOv8n ONNX（12MB）
bash models/download_pose_model.sh      # 可选：RTMPose Body7 + YOLOX-M HumanArt 姿态/人体检测 ONNX（Apache-2.0，约 149MB）
bash models/download_behavior_model.sh  # 可选：Fire-Detection-Engine 明火/烟雾 ONNX（Apache-2.0）；已装 ultralytics 时导出吸烟 ONNX
python3 tools/infer_image.py samples/excavator_cc0.jpg --out /tmp/detected.jpg
```

视频/RTSP 入口：

```bash
PYTHONPATH=. python3 tools/run_edge_video.py /path/to/video.mp4 \
  --calibration configs/camera_01.example.json \
  --api-url http://127.0.0.1:8000 --max-frames 150
```

`configs/camera_01.example.json` 为示例标定，现场使用时须用工地 4 个已知控制点的像素坐标与地面坐标替换。

后端摄像头管理相关环境变量：

| 变量 | 说明 |
|---|---|
| `PITSENTINEL_PPE_MODEL` | 多类 PPE YOLOv5/v8 ONNX 模型路径（PPE 10 类：Hardhat/Mask/NO-Hardhat/NO-Mask/NO-Safety Vest/Person/Safety Cone/Safety Vest/Machinery/Vehicle）；设置后自动启用 PPE 归属平滑 |
| `PITSENTINEL_PERSON_MODEL` | 未配置 PPE 模型时的人员检测模型（默认 `models/yolox_s.onnx`） |
| `PITSENTINEL_DET_CONF` / `PITSENTINEL_CONFIRM_FRAMES` / `PITSENTINEL_EVENT_COOLDOWN_S` | 检测置信度、连续确认帧数、事件冷却秒数 |
| `PITSENTINEL_ZONES_FILE` | JSON 区域配置（数组或 `{"zones":[...]}`），字段 `name/polygon/labels/minimum_crossing_threshold/max_absent_frames/loitering_seconds` |
| `PITSENTINEL_ALERT_WEBHOOK_URL` | 告警 webhook 地址（多个用逗号分隔），默认关闭 |
| `PITSENTINEL_ALERT_WEBHOOK_COOLDOWN_S` / `PITSENTINEL_ALERT_WEBHOOK_TIMEOUT` | 同一 `dedupe_key` 冷却秒数（默认 30）与单次超时（默认 3s） |
| `PITSENTINEL_PPE_ARCH` | `PITSENTINEL_PPE_MODEL` 的模型架构：`yolo`（默认 YOLOv5/v8）或 `rfdetr`（RF-DETR 导出 ONNX） |
| `PITSENTINEL_PPE_RESIZE` | PPE 模型预处理：`letterbox`（默认）或 `stretch`（如 `mancalazure/construction-ppe-safety` 权重使用 640×640 拉伸训练） |
| `PITSENTINEL_POSE_MODEL` / `PITSENTINEL_POSE_CONF` | YOLOv8-pose ONNX 路径与置信度（默认 0.5）；配置后 PPE 归属自动使用姿态关键点区域 |
| `PITSENTINEL_POSE_BACKEND` / `PITSENTINEL_RTMPOSE_MODEL` / `PITSENTINEL_RTMPOSE_DET_MODEL` | 设为 `rtmpose` 或指定 RTMPose ONNX 时优先走 Apache-2.0 RTMPose（默认 `models/rtmpose_m_body7.onnx` + `models/yolox_m_humanart.onnx`）；RTMPose 权重缺失会明确报错 |
| `PITSENTINEL_FIRE_MODEL` / `PITSENTINEL_SMOKING_MODEL` / `PITSENTINEL_BEHAVIOR_MODEL` | 明火烟雾分类 ONNX、吸烟 YOLO ONNX、通用行为 YOLO ONNX 路径；均不配置则行为检测器不启用，`/api/behaviors` 如实显示模型缺失 |
| `PITSENTINEL_RESTORE_CAMERAS` | 默认 `1`：FastAPI 启动阶段按摄像头台账恢复 `is_active=true` 任务；设为 `0` 关闭 |
| `PITSENTINEL_RTSP_RECONNECT_ATTEMPTS` / `PITSENTINEL_RTSP_RECONNECT_DELAY_S` | RTSP 断流重连次数（默认 3，0 关闭）与重连间隔秒数（默认 2.0） |
| `PITSENTINEL_CLIP_FPS` / `PITSENTINEL_CLIP_PRE_SECONDS` / `PITSENTINEL_CLIP_POST_SECONDS` | 证据片段录制帧率（默认 10）与触发前/后时长（默认 3s / 5s）；片段写 `data/clips/<camera_id>/` 并保存 `index.json` 历史索引 |
| `PITSENTINEL_LINES_FILE` | 越线配置 JSON（数组或 `{"lines":[...]}`），字段 `name/start/end/labels/minimum_crossing_threshold` |
| `PITSENTINEL_REVIEW` | 设为 `1` 启用静止目标过滤与事件复核分级（`result["review"]`） |
| `PITSENTINEL_SMTP_HOST/PORT/USER/PASSWORD/TLS` | SMTP 邮件告警服务器配置（端口 465 自动 SSL，其余可用 STARTTLS） |
| `PITSENTINEL_ALERT_EMAIL_FROM/TO` | 邮件发件人与收件人（多个逗号分隔）；未配置时邮件通道关闭 |
| `PITSENTINEL_STATE_BACKEND` / `PITSENTINEL_REDIS_URL` | `memory`（默认）/ `sqlite`（多 worker 共享同库 runtime_state 表）/ `redis`（需 `pip install redis` + Redis URL）；多 worker 共享最新帧状态与 SSE 版本号 |
| `PITSENTINEL_OIDC_ISSUER` / `PITSENTINEL_OIDC_AUDIENCE` / `PITSENTINEL_OIDC_JWKS_URL` | 真实 OIDC RS256 身份认证（discovery/JWKS/角色映射）；Keycloak/Authentik 配置见 `docs/OIDC_INTEGRATION.md` |
| `PITSENTINEL_MQTT_URL` / `PITSENTINEL_MQTT_TOPIC` | 可选 MQTT 传感器接入（如 `mqtt://host:1883` / `pitsentinel/sensors/+`）；未设置不启用；需 `pip install -r requirements-mqtt.txt` |
| `PITSENTINEL_MQTT_USERNAME` / `PITSENTINEL_MQTT_PASSWORD` / `PITSENTINEL_MQTT_CLIENT_ID` | MQTT 账号、密码、客户端 ID（可选；URL 凭据在 `/api/ready` 中脱敏） |
| `PITSENTINEL_PRODUCTION` / `PITSENTINEL_ALLOW_OPEN_AUTH` | 生产模式严格启动校验：`PITSENTINEL_PRODUCTION=1` 时若仍为匿名管理员（未配置 RBAC/JWT/OIDC）、`PITSENTINEL_CORS_ORIGINS=*`、`PITSENTINEL_JWT_SECRET` 少于 32 字符或鉴权配置无效，启动直接报错并列出修复项；默认演示模式（未设置 PRODUCTION）不受影响，`/api/metrics` 的 `runtime.warnings` 仍保留提示 |

## 生产部署安全配置（R-09）

本地演示无需任何环境变量即可启动。生产部署请复制 `.env.example` 为 `.env` 并按实际环境修改：

```bash
cp .env.example .env
```

生产模式启动时会执行严格校验，任一不满足即拒绝启动并打印具体原因：

1. 必须配置鉴权（`PITSENTINEL_RBAC_KEYS` / `PITSENTINEL_JWT_SECRET` / `PITSENTINEL_OIDC_*` 之一），禁止匿名管理员；
2. `PITSENTINEL_CORS_ORIGINS` 必须是明确的逗号分隔白名单，禁止 `*`；
3. 若使用 HS256 JWT，`PITSENTINEL_JWT_SECRET` 至少 32 个字符且不能是常见弱密钥；
4. 鉴权配置解析失败（如 `PITSENTINEL_RBAC_KEYS` 非合法 JSON）时阻断启动。

`GET /api/ready` 与 `/api/metrics` 仍可观测运行状态；演示模式默认行为保持不变。

## Agent 助手配置（可选）

不配置模型也能启动，安全助手走本地规则模式（`degraded=true`）；配置 OpenAI-compatible 模型后启用多轮工具调用与主备回退：

```bash
cp configs/agent.example.env .env
# 编辑 .env 填入 PITSENTINEL_LLM_BASE_URL / API_KEY / MODEL 及备用模型
```

- 权限模式：`plan` 只读、`confirm` 默认（写操作需审批）、`auto`（`create_alert_task` 仍强制审批）。
- 安全边界：Agent 不能确认/关闭告警、不能改阈值、不能控制设备；所有工具输出包在 `<untrusted_tool_output>` 中并做提示注入检测。
- 模型端点失败/超时会按 `PITSENTINEL_LLM_FALLBACK_MODELS` 依次切换，全部失败自动降级本地规则回复。
- 详细实现见 `pitsentinel/agent/` 与仓库 `docs/` 说明。

## 使用的开源生态组件

- **FastAPI / Pydantic / Uvicorn**：HTTP 接口、请求校验与运行服务。
- **OpenCV**：四点透视标定、视频读取、YOLOX ONNX 推理。
- **ONNX Runtime**：RF-DETR nano 挖掘机部件/卡车模型推理。
- **supervision**：检测结果标注（`BoxAnnotator` / `LabelAnnotator`）与统一 `Detections` 结构。
- **trackers**：`ByteTrackTracker` 做卡尔曼预测 + 两阶段匈牙利匹配，替代手写 IoU 跟踪；`pitsentinel/tracking.py` 只保留多类别隔离与首帧临时 ID 映射。
- **httpx**：边缘检测结果 HTTP 上报，替代手写 `urllib.request`。
- **Three.js + GLTFLoader + RoomEnvironment**：三维现场渲染、glTF 模型加载与 PBR 环境反射（`PMREMGenerator`）；本地 `web/vendor/` 托管。
- **Grab3D Cozy Vehicles Kit（CC0 1.0）**：`excavator-light.glb`、`dump-truck.glb`；**3DAssets.dev Line Worker（CC0 1.0）**：`worker-line.glb`；授权文件与 manifest 在 `web/assets/models/`；程序化低模保留为加载失败兜底。
- **SQLite（标准库 sqlite3）**：告警台账；状态机简单且强事务，未引入 ORM。
- **sse-starlette**：`/api/events` 实时推送告警和状态变化。
- **ECharts 5.5.1**：传感器迷你趋势图，本地 `web/vendor/echarts.min.js` 托管，支持 tooltip 和响应式缩放。
- **PocketMind `agentd/harness.py`（自有项目，直接搬代码）**：`TurnGuard` 单轮墙钟/连续重复调用拦截、`fit_context` 上下文硬裁剪。
- **Badseed（自有项目，Go → Python 同构移植）**：`agent_untrusted.go`（不可信边界/注入检测/taint）、`agent_compact.go`（摘要压缩）、`agent_stream.go`（任务 SSE 快照）、`agent.go`（工具审批/多轮循环/预算）、`agenteval`（黄金评测方法）。
- **SQLite FTS5 trigram**：知识库中文检索，零新增依赖。
- **FastMCP（基于官方 `mcp` Python SDK）**：`/mcp/` Streamable HTTP 只读工具面，供外部 Agent/IDE 直接接入。

未用 `ultralytics` 替代 YOLOX ONNX：它会引入 PyTorch 等重型依赖且模型许可证为 AGPL；当前 ONNX 推理更轻量，适合边缘端部署。

## 生产化基础设施（全部可选）

不配置以下任何环境变量时，程序仍以 SQLite + 本地对象目录 + 开放演示模式运行；生产环境按 `configs/infra.example.env` 启用：

```bash
cp configs/infra.example.env .env   # 填入 PITSENTINEL_PG_DSN / S3 / RBAC 或 OIDC / OTEL 配置
docker compose -f docker-compose.infra.yml up -d   # 可选：PostGIS 16 + MinIO + OTel Collector
```

- **PostgreSQL/PostGIS 镜像**：`PITSENTINEL_PG_DSN`；表 `ps_alerts` / `ps_assets` 含 `geometry(Point,4326)`，其余日志表为 JSONB。
- **对象存储**：`PITSENTINEL_S3_ENDPOINT`、`PITSENTINEL_S3_BUCKET`、`PITSENTINEL_S3_ACCESS_KEY`、`PITSENTINEL_S3_SECRET_KEY`；未配置时为 `data/objects/`。
- **身份与权限**：`PITSENTINEL_RBAC_KEYS`（JSON 映射）优先，其次 `PITSENTINEL_JWT_SECRET`，再次 `PITSENTINEL_OIDC_ISSUER` + `PITSENTINEL_OIDC_AUDIENCE`；角色为 `viewer` / `operator` / `safety_manager` / `admin`，也兼容原 `PITSENTINEL_API_KEY`（视为管理员）。
- **可观测性**：`PITSENTINEL_OTEL_ENDPOINT` 启用 OTLP/HTTP；Prometheus 直接抓取 `/metrics`。
- **试点与评估**：`docs/FIELD_PILOT_AND_EVALUATION.md` 给出旁路部署、样本设计、标注口径、指标定义、验收阈值和报告模板。

## 当前边界

- 二维监控画面与三维场景仍是演示数据驱动的可交互原型；真实视频检测管线已单独跑通，但尚未接真实工地视频流。
- 三维场景的土壤、支护墙贴图与背景为 AI 生成，机械/人员为 CC0 glTF 模型（加载失败时回退程序化低模），物理效果是运动学与粒子模拟，不是现场实测或 CFD/FEM 结果。
- Agent 的 `knowledge/内置处置手册.md` 是规则建议整理出的演示知识，不是国家/行业规范原文；正式比赛前应补充经确认的规范与施工方案。
- 模型未配置时 Agent 为本地规则模式；配置模型后仍建议仅在测试环境验证真实模型输出，不把 LLM 输出当作安全裁决。
- 模型尚未用真实工地夜间、雨雾、多挖机样本做准确率评估；预赛技术方案中应如实写明。
- 演示 API 的 CORS 仍为 `*`，仅适合本地/内网演示；正式部署需要鉴权与 origin 白名单。

## 许可证

Apache License 2.0，详见 [LICENSE](LICENSE)。


## 版本记录

- v1.35.0：后端继续收敛，告警/证据/隐患工单路由抽到 `alert_api.py`（列表与 CSV 共用筛选逻辑），Agent 任务/审批/SSE 路由抽到 `agent_api.py`；`app.py` 降至约 1399 行，抽离后跨项目隔离与转单幂等回归通过。
- v1.34.0：后端继续拆分，摄像头路由抽到 `camera_api.py`，项目/成员/BIM-IFC/保留策略/GB28181 路由抽到 `asset_project_api.py`；`app.py` 收敛到约 1820 行，抽离后跨项目鉴权与列表过滤回归通过。
- v1.35.0：告警/证据/工单路由抽到 `alert_api.py`（列表与 CSV 复用过滤逻辑），Agent 任务/审批/SSE 路由抽到 `agent_api.py`；`app.py` 收敛到约 1399 行，新增跨项目隔离回归 `tests/test_engineering_v135.py`。
- v1.36.0：运维/传感/设备台账/审计/系统指标路由抽到 `ops_api.py`，检测评估与阈值配置路由抽到 `config_eval_api.py`；`app.py` 收敛到约 1219 行，新增 `tests/test_engineering_v136.py` 回归。
- v1.38.0：计划书代码侧收口：合规 RTMPose 姿态权重真图接入（R-01）、Apache-2.0 明火/烟雾与吸烟视觉模型接入 `EdgePipeline` 行为事件（R-31 适配/模型侧，现场精度边界见文档）、RF-DETR CPU 小样本真实训练导出与 ONNX 背景槽/多类解码修复（R-10 代码侧）；修复 `test_rfdetr_tool` 超时；新增 `tests/test_engineering_v138.py` 8 项；242 项测试 240 passed/2 skipped；真实后端 8/8 场景 12 告警与桌面/移动截图 `v138-overview*.png`；计划与边界见 [`docs/V1.38-CLOSEOUT-PLAN.md`](docs/V1.38-CLOSEOUT-PLAN.md)。
- v1.37.0：全仓 bug 扫描与安全加固（越线重置/跨项目隔离/路径穿越/MQTT paho 2.x/OIDC 成员列表/RAG 陈旧索引等修复），IFC 解析改用 ifcopenshell，mypy 74 文件 0 错误、bandit 中高危 0 项，新增 v1.37 回归 17 项；审计详见 [`docs/AUDIT_V1.37_FULL_SCAN.md`](docs/AUDIT_V1.37_FULL_SCAN.md)。
- v1.33.0：前端拆分为 `prototype/` 四文件并可复现构建；后端拆出 `access.py` / `api_models.py` / `hse_api.py`；强化项目级读写隔离（项目 claim 不再提权到全局写，告警/HSE/摄像头/BIM/审计/证据列表按可读项目过滤）；清理旧目录名与过期说明。
- 完整历史变更见 [`docs/CHANGELOG.md`](docs/CHANGELOG.md)，架构约定见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)，最新计划与外部阻塞见 [`docs/ROADMAP.md`](docs/ROADMAP.md)。
