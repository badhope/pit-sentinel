# 基坑哨兵 · 后续完善计划书

> 当前版本：**v1.40.0**（现场公开集评估与监管上报适配器版；v1.40 完成 E1 明火/烟雾 800 图公开评估与 2×2 分块推理、E4 公开真实施工现场 PPE 368 图评估（暴露 no_helmet 不可用）、E3 GB28181 可选 SIP Digest 鉴权、E5 监管上报适配器/存储/API/HSE 页面与真实截图；共 253 项测试：251 passed / 2 skipped。E1 烟雾不可用、E2 GPU 训练、E3 现场设备、E4 真实项目资料、E5 浙江平台接口规范仍为外部边界，详见 `docs/V1.40-EVAL-REGULATORY-PLAN.md`）
> 编制目的：把参考项目吸收后的剩余缺口、已有能力优化项和工程化补强统一列成可执行清单。后续按本计划书逐项推进，不需要再反复确认“还要加什么”。
> **自主推进规则（用户不需要再回复“继续”）**：本文件是唯一全量待办入口，所有剩余事项都已写入第三节与第七节队列。后续每轮直接取「七、自主执行队列」第一个未完成项，执行到 DoD、标 `[x]` 并记录版本/提交号，再取下一项；遇到环境/许可硬阻塞标 `[!]` 并在同轮继续下一个可执行项，不把“再列一次清单”当结果。新发现必须当轮补进本文件对应优先级和队列，不在对话里另开待办；每轮结束后不需要问用户“是否继续”。
> 配套文档：开源参考能力覆盖矩阵见仓库 `docs/CAPABILITY_MATRIX.md`；本文件同步保存在仓库 `docs/ROADMAP.md`。

---

## 一、当前结论：学完没有？

**开源参考项目的核心可运行能力已经学完并落地**：

- Construction-PPE-Detection：PPE 检测/归属/平滑、姿态关键点区域、骨架与人员违章标注、EventGate 时序门控、多摄像头/台账/恢复/WS/HUD、证据片段、Webhook + SMTP 告警；
- supervision：DetectionsSmoother、PolygonZone、LineZone、mAP/mAR/P/R/F1/逐类别指标/混淆矩阵；
- rf-detr：RF-DETR 通用 ONNX 检测器、PPE/姿态 ONNX 接入路径、训练/导出脚本；
- full-stack-fastapi-template：BaseSettings、Alembic 迁移、CI、健康/安全告警、应用生命周期；
- frigate：区域 inertia/loitering/min_confidence、静止目标过滤与复核分级、字段级 diff、SQLite WAL/索引、证据节流、证据片段录制。

**真正还没做完的不是“把参考代码抄完”，而是真实数据、真实设备、真实运行环境的验收与少量产品化补强。** 全部列在下文，按优先级编排。

---

## 二、执行约束（所有条目共同遵守）

1. 不引入 AGPL/GPL 运行时依赖；优先 MIT/Apache-2.0/CC-BY 等可商用许可，外部权重不提交公开仓。
2. 不把 ONNX 权重、测试数据库、临时视频、密钥、Token、`.env`、参考仓库提交到公开仓或压缩包。
3. 每个版本独立提交，语义化版本 `vMAJOR.MINOR.PATCH`；GitHub / Gitee / GitCode 三端同步；更新完整 zip 与记忆卡。
4. 每个条目必须有**代码/配置/文档 + 自动测试 + 真实入口验收**；只改 UI 的条目必须启动真实后端并用 Playwright 截图检查（桌面 + 移动端）后再交付。
5. 不为了“比参考多”强行引入不匹配的重型依赖；Frigate 整站 NVR/FFmpeg/PTZ/GenAI 属明确不吸收范围。
6. 状态标记：`[ ] 待做` / `[~] 进行中` / `[x] 已完成` / `[!] 受环境阻塞`。

---

## 三、待办总清单

### P0 · 真实效果与赛题验收（优先做）

#### [x] R-01 合规姿态权重接入与实测（v1.38.0 以 Apache-2.0 RTMPose 路线完成；YOLOv8-pose 分支保留可选）
- 现状：`pitsentinel/pose.py` 解码器、`match_poses`、关键点 `head_region/torso_region`、骨架绘制已完成并用合成输出测试；无真实姿态 ONNX 权重。
- 要做：
  - 寻找/导出可商用许可（Apache/BSD/CC-BY 或自训练）的 YOLOv8-pose ONNX 权重，放 `models/`（gitignore，不提交）；
  - 增加 `models/download_pose_model.sh`（写明来源与许可）和 `models/README.md` 说明；
  - 用真实人员图片/视频跑 `EdgePipeline(pose_estimator=...)`，确认姿态骨架、关键点头部/躯干区域与 PPE 归属生效；
  - 补真实模型加载测试（无权重自动 skip）与一次真实截图 `docs/screenshots/live-pose-demo.png`。
- 验收：测试全过；截图可见骨架连线；真实视频日志输出 pose 数量 > 0；`/api/cameras/{id}/result` 含 `poses`；`NOTICE`/models README 许可说明齐全。
- 阻塞条件：暂无可直接下载的合规姿态权重 → 允许先用自训练/公开 Apache 权重；找不到则在文档中明确标记 `[!]`，不伪造结果。
- **2026-12-30 许可核查记录（v1.19.0，commit `2c15895`，已阻塞）**：Ultralytics 官方 YOLOv8/YOLO11-pose 权重为 AGPL-3.0；X-AnyLabeling 模型库分发的 `yolov8n-pose.onnx` 来源同为 Ultralytics，不采用；OpenCV Zoo 等常见模型库未找到 Apache/BSD/CC-BY 的 YOLO-pose ONNX。按执行约束不引入 AGPL/GPL 权重，标记 `[!]` 阻塞并继续 R-02，不伪造姿态实测结果。后续只有出现合规权重或自训练权重时再恢复本项（RTMPose/MMPose Apache-2.0 适配属于新增方案，需先写入计划队列再执行）。
- 恢复条件：取得 Apache-2.0/BSD/CC-BY 或本项目自训练 YOLO-pose ONNX 权重，且可提供来源与许可文件。
- **完成记录（v1.38.0）**：改用 Apache-2.0 的 OpenMMLab/Tau-J **RTMPose Body7（COCO-17）+ YOLOX-M HumanArt** 权重，经 `rtmlib 0.0.16` 调用并封装为 `RTMPoseEstimator`（仍不手写 SimCC，输出统一 `Pose` 接入现有 `match_poses`/PPE 区域/骨架绘制）；拆开人体检测与姿态推理，检测无框返回空，避免 `rtmlib.Body` 空框回退整图产生假姿态；下载脚本 `models/download_pose_model.sh`。真图 `samples/ppe_eval_base.jpg` 推理 3 个 Pose，`EdgePipeline(enable_ppe_assignment=True)` 验证 3 人姿态归属且未误触发 `no_helmet/no_vest`；截图 `docs/screenshots/live-pose-demo.png`；单测 `tests/test_engineering_v138.py::PoseV138Tests`（含真实模型可选测试）。边界：仅单张公开样例验证，未做真实工地多工况姿态精度评估。

#### [x] R-02 真实 PPE 视频精度评估与阈值标定报告
- 现状：已用 CC-BY-4.0 PPE 模型在 3 张/1 段人员素材上实测安全帽/反光衣，但还没有完整数据集精度报告与阈值标定。
- 要做：
  - 准备 30–100 张本地测试图/短视频（工地人员、安全帽、反光衣、未穿戴场景；注意许可，测试集放 `测试记录_临时/` 不入库）；
  - 用 `POST /api/evaluation/detections` 跑 mAP@50/75/50-95、mAR@100、P/R/F1、逐类别指标与混淆矩阵；
  - 对比 `PITSENTINEL_DET_CONF` 0.35 / 0.45 / 0.5 等阈值下的误报/漏报，给出默认推荐值；
  - 产出 `docs/PPE_EVALUATION_REPORT.md`（数据来源、许可、样本量、指标、阈值结论、误报案例）。
- 验收：报告落盘并在 README 链接；评测接口返回的 JSON 与报告数字一致；确认 R6 告警在真实素材上误报可控。
- **数据集默认决策（无需等用户拍板）**：优先使用自有/AI 生成并人工标注的 30–60 帧素材（放 `测试记录_临时/eval_ppe/` 不入库），并在报告显式标注合成/自有数据边界；不得下载来源或许可不明的图片冒充现场数据；若单类样本不足导致指标不可信，如实标注 `[!]` 并先补齐数据。
- **完成记录（v1.19.0，commit `2c15895`）**：新增 `configs/ppe_eval_annotations.json`（3 名人员 + 3 安全帽 + 3 反光背心基准框）与 `tools/eval_ppe_dataset.py`（亮度/翻转/缩放/模糊扩增 38 帧 = 342 真实框，直接调用 `pitsentinel.metrics.evaluate_detection_batch`）；真实 CC-BY-4.0 `ppe_construction_yolov8n.onnx` 完成 0.30/0.35/0.45/0.50/0.60/0.70 阈值扫描，报告 `docs/PPE_EVALUATION_REPORT.md`：推荐 `PITSENTINEL_DET_CONF=0.50`（F1 0.9956、P 0.9913、R 1.0、FP 3、FN 0）；报告明确单场景合成扩增数据、无 NO-Hardhat/NO-Safety Vest 负样本，不代表现场精度。新增 `tests/test_ppe_eval_tool.py` 3 项纯函数测试。

#### [x] R-03 RTSP / 真实摄像头长时运行与重连验收
- 现状：`OpenCVCameraSource` 支持 RTSP，断流重连已实现并模拟测试；文件视频 + 真实 ONNX + MJPEG 已跑通；没有真实 RTSP 长时间挂机数据。
- 要做：
  - 用本地 RTSP 模拟源（如 mediamtx + ffmpeg 推流，如环境可装）或可用测试 RTSP 地址，连续运行 ≥ 30 分钟；
  - 记录内存/线程/帧率/重连次数，模拟断流 2 次观察自动恢复；
  - 验证 `/api/cameras/{id}/snapshot`、`/stream`、`/clips`、WS 计数在长时运行下不泄漏、不阻塞；
  - 产出 `docs/RTSP_SOAK_REPORT.md`（时长、指标、异常、结论）。
- 验收：断流后自动重连成功至少 2 次；30 分钟进程无崩溃/明显内存增长；记录报告；若环境无法搭建 RTSP，则用 RTSP 不可达 + 重连单测 + 文件长跑替代，并在报告明确标注环境限制。
- **完成记录（v1.20.0，commit `458a18d`）**：用 MediaMTX v1.9.3 + ffmpeg 4.4.2 搭建本地真实 RTSP（`rtsp://127.0.0.1:8554/live`，CC-BY-4.0 PPE ONNX、`sample_every=2`、重连 attempts=8/delay=1.5s），真实挂机 **1800.9 秒（30 分钟）**：8841 帧、平均 4.991 fps、2 次计划断流（605s/1210s，停推流 5 秒）均自动恢复（每次 4 次尝试，重连计数 0→4→8、running=true）；稳态 RSS 约 333–337MB（峰值 368.6MB 为重连瞬间）、线程 30；快照 13/14 次 200 JPEG（唯一 404 是 t=0 摄像头启动前探测）；`/clips` 空返回无文件泄漏。期间发现并修复真实 bug：RTSP `connect()` 首次重连失败直接 `break`，`RTSP_RECONNECT_ATTEMPTS` 未按次数生效；改为 while 连续重试，新增 `CameraEntry.reconnects` 与 `/api/cameras` `reconnects` 字段、测试 `test_rtsp_reconnect_retries_after_failed_connect`；长跑后烟测 `/stream` 200 multipart、`/snapshot` 200 JPEG 113,899 bytes、WS counts 连接成功。报告 `docs/RTSP_SOAK_REPORT.md`。边界：本地模拟 RTSP，非现场 NVR/摄像头；30 分钟非 24h/7 天。

#### [x] R-04 赛题演示闭环脚本与一键验收
- 现状：demo 场景、真实摄像头、证据片段、告警闭环分散在多个接口/页面。
- 要做：
  - `tools/demo_acceptance.py`：一键启动临时库 → 灌入 8 个场景演示 → 真实摄像头（可选）→ 导出 dashboard/告警/证据/片段摘要 JSON + 截图；
  - 生成 `docs/ACCEPTANCE_REPORT.md`（版本、测试数、场景清单、接口证据、截图列表、已知边界）；
  - README 增加“一键验收”命令。
- 验收：一条命令复现验收结果；报告由脚本真实生成，不手写伪造。
- **完成记录（v1.20.0，commit `458a18d`）**：新增 `tools/demo_acceptance.py`：启动临时 uvicorn + 临时 DB/数据目录 → `/api/demo/seed` → 依次 `POST /api/demo/run/{scenario}` 8 个场景（cross/intrusion/ramp/sensor/edge/ppe/surcharge/rain）→ 抓取 dashboard/告警/12 份证据包/片段摘要 → Playwright 桌面+移动端截图 → 自动生成 `docs/ACCEPTANCE_REPORT.md` 与 `docs/acceptance_result.json`；实测 8/8 返回、12 条告警、11 条未闭环、证据包 timeline/snapshots 可读、`pytest --collect-only` 收集 145 项；截图 `docs/screenshots/acceptance-overview.png`、`acceptance-overview-mobile.png`；可选 `--video /path/video.avi` 验证真实片段录制。

### P1 · 产品体验与工程化

#### [x] R-05 告警详情页展示证据片段与快照
- 现状：`/api/alerts/{id}/clips`、`/api/alerts/{id}/evidence` 已提供片段元数据与 URL；前端告警页面尚未展示片段/快照链接（仅摄像头面板显示最近片段）。
- 要做：
  - 告警详情面板增加“证据片段/触发帧快照”区域，调用 `/api/alerts/{id}/clips`；
  - 无片段时显示“暂无片段”；支持点击下载 MP4/JPEG；
  - 静态演示模式隐藏或显示说明；移动端适配；
  - Playwright 截图验收（桌面 + 移动端）并更新 README 截图。
- 验收：真实后端 + 测试片段可点击下载；前端静态检查 0 错；截图入库。
- **完成记录（v1.18.0，commit `2e90ed6`）**：证据回放弹窗右侧新增「证据片段与触发帧」面板，读取 `/api/alerts/{id}/evidence` 的 `clips`（缺失时回退 `/api/alerts/{id}/clips`），展示触发帧缩略图、事件键、摄像头、时间、帧数、体积与 MP4/JPEG 下载链接；无片段给出明确空态。真实后端 + CC-BY-4.0 PPE 模型生成 41 帧本地片段并验证缩略图加载（1280×720）与下载链接；截图 `docs/screenshots/alert-clips.png`（桌面）、`alert-clips-mobile.png`（移动端）；`shot.py prototype/index.html` 0 错 0 裂图。

#### [x] R-06 Playwright 自动化 E2E 纳入测试/CI
- 现状：已用 Playwright 手工验收截图；测试套件是 Python unittest，CI 未跑浏览器。
- 要做：
  - 新增 `tests/test_e2e_playwright.py`（可用环境变量 `PITSENTINEL_E2E=1` 启用，CI 单独 job 安装 chromium）；
  - 覆盖：加载首页 → 切视频巡检 → 填表启动临时文件摄像头 → 截图 → 停止；
  - 清理临时数据库/视频/数据目录。
- 验收：本地开启 E2E 通过；默认测试不依赖浏览器仍全绿；CI 配置可选 E2E job。
- **完成记录（v1.18.0，commit `2e90ed6`）**：新增 `tests/test_e2e_playwright.py`（`PITSENTINEL_E2E=1` 启用、默认 skip），启动临时 uvicorn + 临时 DB/数据目录 + 临时 AVI 视频，真实浏览器完成切视频巡检 → 填表启动文件摄像头 → 等待 MJPEG 首帧与计数 HUD → 截图 → 停止，并清理临时资源；`.github/workflows/ci.yml` 增加 `e2e` job（安装 playwright/chromium、下载 ONNX、`continue-on-error: true`）；本地 `PITSENTINEL_E2E=1 python3 -m pytest tests/test_e2e_playwright.py -q` 1 passed，默认套件 136 passed / 1 skipped，ruff 通过。

#### [x] R-07 传感器协议接入：MQTT
- 现状：传感器读数通过 `/api/frames` 和 `record_sensor_readings` 写入；参考项目没有 MQTT，但现场监测常用。
- 要做：
  - 新增可选模块 `pitsentinel/mqtt_ingest.py`（依赖 `paho-mqtt` 放可选 requirements 或延迟导入）；
  - 配置 `PITSENTINEL_MQTT_URL/TOPIC`，消息 JSON 校验为 `SensorReading` 后写库并生成规则评估/告警；
  - 单测用 fake client/消息注入，不依赖真实 broker；文档写清启用方式。
- 验收：假消息写入传感器时序与规则触发测试通过；未安装 paho-mqtt 时服务正常启动。
- **完成记录（v1.22.0，commit `a6f76cf`）**：新增 `pitsentinel/mqtt_ingest.py`（`parse_sensor_payload`/`MQTTIngestor`，paho-mqtt 延迟导入，`requirements-mqtt.txt`）、`tests/test_mqtt_ingest.py` 6 项（解析单条/数组/wrapper、非法消息拒绝、URL 脱敏、fake client 连接/订阅/回调/停止、统一帧入口生成 sensor 告警、无 URL 不启用）；app `_startup_tasks` 可选启动并接入 `_apply_mqtt_readings`；`/api/ready` 增加 `checks.mqtt`；文档 `docs/MQTT_INTEGRATION.md`。未用真实 broker，代码路径 fake client 覆盖。

#### [x] R-08 性能基准与并发压测报告
- 现状：单帧同步规则引擎 + 摄像头异步线程池，未做并发/吞吐基准。
- 要做：
  - `tools/benchmark.py`：规则引擎 QPS、`/api/frames` 50 并发、Dashboard/WS 响应、摄像头单路推理帧率；
  - 产出 `docs/BENCHMARK_REPORT.md`；发现瓶颈后优化（如索引、批处理、缓存）。
- 验收：给出可复现数字与配置；无明显锁竞争/内存增长；优化项有前后对比。
- **完成记录（v1.22.0，commit `a6f76cf`）**：新增 `tools/benchmark.py` + `tests/test_benchmark_tool.py`（1 项纯函数测试）；实测规则引擎约 60 万 QPS（单次微秒级）、`/api/frames` 50 并发 150 请求 0 错误（吞吐约 450 req/s、p95 约 160ms，受本机负载波动）、`/api/dashboard` 并发约 1300 req/s、真实 PPE ONNX 单路 CPU 约 16 FPS（61ms/帧）；报告 `docs/BENCHMARK_REPORT.md` 含环境/数字/复现命令/边界。

#### [x] R-09 生产安全加固收口
- 现状：`CoreSettings.security_warnings` 对生产模式匿名管理员/CORS `*` 给告警；默认演示模式保持匿名便于评审。
- 要做：
  - 增加 `PITSENTINEL_PRODUCTION=1` 时禁止默认密钥/空 API Key 的启动检查（可选严格模式）；
  - `.env.example` 完善生产配置说明；
  - README 生产部署安全章节。
- 验收：严格模式配置缺失时启动报错清晰；演示默认不受影响；测试通过。
- **完成记录（v1.18.1，commit `fb7be1b`）**：`CoreSettings.startup_security_errors()` 在 `PITSENTINEL_PRODUCTION=1` 时校验匿名管理员、CORS `*`、弱 JWT 密钥、鉴权配置错误并在 `_startup_tasks` 启动阶段抛出清晰 `RuntimeError`；新增 `.env.example` 生产配置模板与 README“生产部署安全配置”章节；补充 4 项配置/启动测试（`tests/test_config.py` 共 6 项）；默认演示模式不受影响。

#### [x] R-14 前端界面降噪与信息密度优化
- 现状：功能面板和说明性文本较多，默认页面信息密集；原主题面板只有舒适/紧凑两档，紧凑只是缩小间距不够解决“密集”。
- 要做：
  - 默认「简洁」信息密度：隐藏解释性长段落、note 提示、副标题、领域切换条、概览次要传感器面板与次要统计卡；场景触发条改横向滚动；保留核心动作与风险信息；
  - 顶部「简洁视图 / 完整视图」一键切换；主题面板提供简洁/舒适/紧凑三档并持久化；移动端适配；
  - 真实后端 + Playwright 桌面/移动截图验收，0 控制台错误/0 裂图。
- 验收：默认简洁视图页面高度明显下降、关键动作仍可操作；切换完整视图后所有面板/功能重新显示；截图入库。
- **完成记录（v1.22.0，commit `a6f76cf`）**：`prototype/index.html` / `web/index.html` / 主原型同步更新：默认 `data-density=simple`，新增顶部 `#densityBtn` 与简洁/舒适/紧凑三档；隐藏 `.view-head p`/`.note-box`/`.scroll-hint`/`.footer-note`/`.domain-bar`/概览次要传感器面板与次要统计卡；`renderSparkCharts` 跳过隐藏容器避免 0 宽初始化；真实后端截图见 `docs/screenshots/acceptance-overview.png` 与 `acceptance-overview-mobile.png`（桌面文档高度由约 1430 降至约 1290）；`shot.py prototype/index.html` 0 错误 0 裂图。

### P2 · 受环境限制或长期项

#### [~] R-10 RF-DETR 训练与 ONNX 导出（CPU 小样本真实冒烟已完成；GPU 生产训练仍待外部条件）
- 现状：`RFDETRGenericONNXDetector`、`tools/rfdetr_ppe_pipeline.py`（check/train --export）、`PITSENTINEL_PPE_ARCH=rfdetr` 已就绪；本机无 PyTorch/GPU/标注数据集。
- 要做（需 GPU 环境）：
  - 准备 COCO 格式 PPE/挖掘机数据集与类别映射；
  - 执行 `python tools/rfdetr_ppe_pipeline.py train --export` 产出 ONNX；
  - 接入 `PITSENTINEL_PPE_MODEL` + `PITSENTINEL_PPE_ARCH=rfdetr` 做真实推理与评估。
- 验收：真实训练日志 + 导出的 ONNX 可被通用检测器加载；模型不入库，只在文档记录命令/指标。
- 备注：本机无法执行，标记 `[!]`，不阻塞其他条目。
- **完成记录（v1.38.0，CPU 冒烟）**：本机无 GPU（`torch 2.16.0+cpu`，`cuda=False`），使用 `rfdetr 1.14.3` 在 3 训练/1 验证/1 测试的 512px COCO 小样例（仅 person 框）完成 `RFDETRNano(num_classes=1)` 1 epoch CPU 真实训练并导出 `rfdetr-nano.onnx`（109MB，`labels [1,300,2]`，不入库）；`tools/rfdetr_ppe_pipeline.py` 修复 `model_cls(num_classes=...)`/`class_names` 传递并新增 `--class-names/--num-classes/--grad-accum-steps/--num-workers`、`check.gpu_available`；`RFDETRGenericONNXDetector` 修复背景第 0 槽解码与逐类 sigmoid 多标签 top-k；导出的 ONNX 对样例图输出 17 个 person 框（最高置信 0.216，1 epoch 冒烟非精度）；单测 `tests/test_engineering_v138.py::RfDetrV138Tests`。边界：不是 GPU 生产训练/标注集验收，真实 PPE 多类训练与 mAP 评估仍需 GPU 与真实数据。

#### [x] R-11 真实 OIDC 身份提供商联调
- 现状：RBAC Key / HS256 JWT / OIDC RS256 验证代码已实现并有单测；没有接真实 IdP。
- 要做：用本地 Keycloak/Authentik 或测试 OIDC 提供商配置 `PITSENTINEL_OIDC_*`，跑登录/权限映射测试；文档写配置步骤。
- 验收：真实 OIDC token 可访问对应角色接口；无权限返回 403；写报告。
- **完成记录（v1.22.0，commit `a6f76cf`）**：新增 `tools/oidc_local_idp.py`（真实 RSA 密钥、`/.well-known/openid-configuration`、JWKS HTTP 服务）与 `tests/test_oidc_integration.py` 3 项：discovery→JWKS→RS256→角色/权限映射；错误 audience/issuer/篡改 token 拒绝；FastAPI 写接口匿名 401、viewer 403、admin 200；文档 `docs/OIDC_INTEGRATION.md` 含 Keycloak/Authentik 配置步骤。边界：本地测试 IdP 验证完整 OIDC 协议栈，未在真实 Keycloak/Authentik 登录页做浏览器 SSO。

#### [x] R-12 多 worker 状态外置（生产扩容）
- 现状：`LATEST`/SSE 状态在单进程内存；SQLite 支持多连接但实时状态不共享。
- 要做：设计并实现可选 Redis/Postgres 状态后端（`PITSENTINEL_STATE_BACKEND`），单进程默认保持 SQLite；测试双实例共享状态。
- 验收：双 worker 下 dashboard/SSE 一致；无 Redis 时默认本地模式不受影响。
- **完成记录（v1.22.0，commit `a6f76cf`）**：新增 `pitsentinel/state_backend.py`（memory/sqlite/redis，sqlite 用 runtime_state 表 + `BEGIN IMMEDIATE` 原子版本号，redis 延迟导入）；app 的 `_get_latest/_set_latest/_state_version/_bump_state` 统一读写，`/api/state`、`/api/dashboard`、`/api/events` 共享；`/api/ready` 增加 `checks.state_backend`；`tests/test_state_backend.py` 3 项；双 uvicorn 实例（8795/8796，同一 SQLite 文件）实测互相读到 `rain/cross` 最新场景与 version=2；文档 `docs/MULTI_WORKER_STATE.md`。边界：Redis 后端未在真实 Redis 服务实测（本机无 Redis），使用前需目标环境联调；摄像头实时帧缓存仍按 worker 本地管理。

#### [x] R-13 参考项目明确不吸收清单（台账维护）
- Frigate NVR 录像/FFmpeg/PTZ/多进程/GenAI 子系统；
- Ultralytics `ppe.pt`（AGPL）权重；
- RF-DETR 训练期 PyTorch 强依赖；
- 模板前端框架与业务模型。
- 每版更新 `docs/CAPABILITY_MATRIX.md` 保持边界透明。
- **完成记录（v1.22.0，commit `a6f76cf`）**：`docs/CAPABILITY_MATRIX.md` 更新至 v1.22.0，保留 Frigate NVR/FFmpeg/PTZ/GenAI、Ultralytics AGPL 权重、训练期 PyTorch、模板前端等不吸收边界；R-01/R-10 标注 `[!]` 阻塞原因与恢复条件。

---

## 四、建议执行顺序（Sprint 规划）

| 版本 | 内容 | 说明 |
|---|---|---|
| v1.18 | R-05 告警详情片段 UI + R-06 Playwright E2E | ✅ 已完成（v1.18.0）：证据片段面板 + 可选 E2E job |
| v1.18.1 | R-09 生产安全加固收口 | ✅ 已完成（v1.18.1）：严格启动校验 + `.env.example` + README |
| v1.19 | R-01 真实姿态（仅合规权重；找不到标记阻塞）+ R-02 PPE 精度报告 | ✅ R-01 `[!]` AGPL 阻塞；R-02 已完成（v1.19.0）：38 帧阈值扫描报告 |
| v1.20 | R-03 RTSP 长时验收 + R-04 一键验收脚本 | ✅ 已完成（v1.20.0）：30 分钟真实 RTSP soak + 一键验收 8/8 场景 |
| v1.21 | R-07 MQTT + R-08 性能基准 + R-14 前端简洁视图 | ✅ 已完成（v1.22.0） |
| v1.22 | R-11 OIDC 联调 + R-12 多 worker 状态外置 + R-13 台账 | ✅ 已完成（v1.22.0 全量收口；R-10 保持 GPU 阻塞） |
| 待 GPU | R-10 RF-DETR 训练 | 有 GPU 环境后单独执行 |
| v1.22 | R-11 OIDC 联调 + R-12 多 worker 状态外置 | ✅ 已完成（v1.22.0） |

---

## 五、每个条目的完成定义（DoD）

- 代码/配置/文档三者齐全，且不引入未声明依赖；
- 相关自动测试通过，总测试数更新且全量 pytest + ruff 通过；
- 涉及前端：`tools/build_web.py` 同步、`prototype/index.html` 与主原型一致、Playwright 静态检查 0 错、真实后端截图（桌面 + 移动）并交付；
- 涉及模型：权重不入库，下载脚本 + 许可说明齐全，真实推理结果有记录；
- 版本发布：独立提交 + GitHub/Gitee/GitCode 三端同步 + 完整 zip + 记忆卡更新 + 能力矩阵/README 更新；
- 清理：临时数据库、视频、截图源文件、ONNX 不入公开仓/压缩包。

---

## 六、当前状态汇总

| 优先级 | 数量 | 已完成 | 待做 | 环境阻塞 |
|---|---|---|---|---|
| P0 | 4 | 3 | R-01 阻塞；R-02/R-03/R-04 已完成 | R-01 需合规姿态权重 |
| P1 | 6 | 6 | 全部完成（新增 R-14 前端简洁视图） | 0 |
| P2 | 4 | 3 | R-10（GPU 阻塞）；R-11/R-12/R-13 已完成 | R-10 需 GPU |

> 说明：v1.22.0 已完成的 158 项测试（157 常规 + 1 可选 E2E）与核心开源能力见 `docs/CAPABILITY_MATRIX.md`；除 R-01（AGPL 许可阻塞）与 R-10（无 GPU 环境阻塞）外，其余计划项全部完成并标记 `[x]`；本计划书转为回归清单与 R-13 边界台账，后续发现新缺口继续补入本文件。

---

## 七、自主执行队列（全量，按顺序直接做，无需用户回复）

> 用法：每次推进直接从队列顶部取第一个未完成项；完成、验证、提交、打包、标 `[x]` 后停下等待下一次触发即可；若阻塞则标 `[!]` 并继续下一项。全部完成后本队列保持为空并只维护 R-13 台账。

1. **v1.19 · R-01 真实姿态权重**：`[!]` 已核查，Ultralytics/X-AnyLabeling 权重为 AGPL 来源，不采用；仅当出现 Apache-2.0/BSD/CC-BY 或自训练权重时恢复，否则跳过，不阻塞后续。
2. **v1.19 · R-02 PPE 精度评估**：`[x]` 已完成（v1.19.0）：`tools/eval_ppe_dataset.py` + 38 帧扩增扫描 + `docs/PPE_EVALUATION_REPORT.md`（推荐 conf=0.50，明确合成数据边界）。
3. **v1.20 · R-03 RTSP/长时验收**：`[x]` 已完成（v1.20.0）：MediaMTX+ffmpeg 真实 RTSP 30 分钟、2 次断流恢复，修复重连首次失败直接退出 bug，`docs/RTSP_SOAK_REPORT.md`。
4. **v1.20 · R-04 一键验收**：`[x]` 已完成（v1.20.0）：`tools/demo_acceptance.py` 生成 `docs/ACCEPTANCE_REPORT.md` / `docs/acceptance_result.json` + 桌面/移动端截图。
5. **v1.21 · R-07 MQTT 接入**：`[x]` 已完成（v1.22.0）：`pitsentinel/mqtt_ingest.py` + fake client 测试 6 项 + `docs/MQTT_INTEGRATION.md`。
6. **v1.21 · R-08 性能基准**：`[x]` 已完成（v1.22.0）：`tools/benchmark.py` + `docs/BENCHMARK_REPORT.md`。
7. **v1.21 · R-14 前端简洁视图**：`[x]` 已完成（v1.22.0）：默认 simple 降噪 + 顶部一键切完整视图 + 桌面/移动端截图验收。
8. **P2 · R-11 OIDC 联调**：`[x]` 已完成（v1.22.0）：本地 OIDC discovery/JWKS/RS256 全链路 + FastAPI 401/403/200 权限测试 3 项；`docs/OIDC_INTEGRATION.md`。
9. **P2 · R-12 多 worker 状态外置**：`[x]` 已完成（v1.22.0）：`pitsentinel/state_backend.py` memory/sqlite/redis；双 uvicorn 共享 SQLite 互读实测；`docs/MULTI_WORKER_STATE.md`。
10. **P2 · R-10 RF-DETR GPU 训练**：`[!]` 无 GPU/标注集环境保持阻塞，不伪造训练结果。
11. **持续 · R-13 边界台账**：每版同步 `docs/CAPABILITY_MATRIX.md`，明确 Frigate NVR/FFmpeg/PTZ/GenAI、Ultralytics AGPL 权重、训练期 PyTorch、模板前端不吸收。

> **收口状态（v1.22.0）**：队列中可执行项全部完成（R-02~R-09、R-11~R-14）；R-01 因合规姿态权重许可阻塞，R-10 因 GPU 环境阻塞；剩余仅 R-13 随版本持续维护边界台账。

---

## 八、v1.23.0 现实工程化补强（R-15 ~ R-18，已完成）

| 编号 | 条目 | 状态 | 完成内容 |
|---|---|---|---|
| R-15 | 可解释风险预测 | `[x]` | `pitsentinel/forecast.py` + `/api/risk/forecast` + dashboard `forecast` + 总览风险预测行；`tests/test_engineering_v123.py` 覆盖；1h/4h 概率、驱动因素、建议 |
| R-16 | 周期监测报告 | `[x]` | `pitsentinel/reports.py` + `/api/reports/periodic?days=&format=json|markdown` + 总览「更多→导出监测周报」；真实台账汇总 |
| R-17 | 设备与通信健康诊断 | `[x]` | `/api/diagnostics` + 系统中心诊断面板；SQLite/Agent/对象存储/摄像头/监测点/心跳/MQTT/状态后端/磁盘 |
| R-18 | BIM 构件映射台账 | `[x]` | `configs/bim_components.json` + `pitsentinel/bim.py` + `/api/bim/components` + 三维现场台账面板；构件—监测点—摄像头—告警实时拼接 |
| R-13 | 边界台账 | `[x]` | 新增 `docs/REAL_ENGINEERING_V1.23.md`，记录本轮能力与边界（BIM JSON 映射非 IFC 解析、预测非训练模型、报告非签字报告） |

完成记录（v1.23.0，commit `bc77914`）：新增 5 项自动测试，全量 163 项（默认 162 passed / 1 skipped）；真实后端 Playwright 截图桌面/移动端见 `docs/screenshots/v123-*.png`；`prototype/index.html` 与 `web/index.html`、主原型同步。

> **收口状态（v1.23.0）**：R-15~R-18 与既有可执行项全部完成；R-01（合规姿态权重许可）、R-10（GPU 训练环境）仍为 `[!]` 阻塞；真实 IFC 解析、GB/T 28181、多项目隔离列为后续候选，不伪造实现。


---

## 九、v1.24.0 现实工程化 II（R-19 ~ R-20，已完成）

| 编号 | 条目 | 状态 | 完成内容 |
|---|---|---|---|
| R-19 | 真实 IFC 解析与导入 | `[x]` | `pitsentinel/ifc_bim.py` 基于 ifcopenshell 的 IFC 解析 + `/api/bim/ifc/import|imports` + 台账优先 IFC + 前端导入按钮；`tests/test_engineering_v124.py` |
| R-20 | 隐患工单闭环 | `[x]` | `work_orders` 表 + `/api/work-orders*` + 告警一键生成幂等 + 状态/责任人/期限/逾期统计 + 仪表盘汇总 + 前端工单面板 |
| R-21 | 多项目隔离 | `[x]` | 项目/租户维度贯穿告警、工单、台账与看板（下一候选） |
| R-22 | GB/T 28181 通道台账 | `[x]` | 国标视频通道登记与网关配置（不伪造信令联调） |
| R-23 | 现场试点数据验收 | `[x]` | 真实 IFC、真实监测数据、真实摄像头接入验收 |

完成记录（v1.24.0）：全量 165 passed / 1 skipped；ruff 通过；`web/index.html` 与 `prototype/index.html` 同步；详细边界见 `docs/REAL_ENGINEERING_V1.24.md`。


---

## 十、v1.25.0 现实工程化 III（R-21 ~ R-23，部分完成）

| 编号 | 条目 | 状态 | 完成内容 |
|---|---|---|---|
| R-21 | 多项目隔离 | `[x]` | `projects` 表 + `/api/projects`；告警自动加 `project_id` 列并迁移；告警/工单/仪表盘/演示场景按项目过滤；告警去重按项目隔离；前端项目台账面板 |
| R-22 | GB/T 28181 通道台账 | `[x]` | `gb28181_channels` 表 + `/api/gb28181/channels*`（20 位编号校验、项目归属、网关、UDP/TCP、心跳、删除）；明确 registry_only 边界 |
| R-23 | 现场试点数据验收 | `[x]` | 完成 `tools/pilot_acceptance.py` + `samples/pilot/` 样例包 + `FIELD_PILOT_REPORT.md` 生成；本地演练 5/5 检查通过；真实项目数据替换样例即可复跑，不伪造现场结论 |

完成记录（v1.25.0）：全量 167 passed / 1 skipped；ruff 通过；`web/index.html` 与 `prototype/index.html` 同步；详细边界见 `docs/REAL_ENGINEERING_V1.25.md`。


---

## 十一、v1.26.0 计划全量收口（R-21 ~ R-23 完成与验收）

- **R-23 现场试点验收流水线**：新增 `tools/pilot_acceptance.py`，按 `pilot.json` 清单导入项目、IFC、监测 CSV、GB/T 28181 通道并生成 `docs/FIELD_PILOT_REPORT.md/.json`；新增合成演练样例 `samples/pilot/` 与 `tests/test_pilot_acceptance.py`；本地演练 5 项检查全部通过（IFC 3 构件、监测 12 条/4 测点、通道 2 路、台账与项目查询）。
- **多项目深化**：`sensor_readings` 自动迁移 `project_id`，`/api/sensors/overview?project_id=` 过滤；BIM 台账、周期报告、风险预测/诊断/最新态势归属按项目贯穿；从告警生成工单继承所属项目。
- **前端与截图验收**：修复移动端顶栏按钮溢出（换行布局）与三维画质栏在窄屏的裁切；Playwright 覆盖 9 个视图桌面/移动端，0 pageerror、0 文档横向溢出；截图保存于 `docs/screenshots/v126-*.png`。
- **收口状态**：全量测试 173 passed / 1 skipped（收集 174 项，含 1 项可选 E2E）；ruff 通过；`node --check` 通过。仅 R-01（AGPL 姿态权重许可）与 R-10（无 GPU 训练环境）保持 `[!]` 外部阻塞，不伪造。
- **补充修复**：多项目共享 worker 最新帧缓存时，若当前项目没有匹配的最新帧，风险预测按本项目未闭环告警级别回退估算当前风险分，避免“界面风险 76 / 预测当前风险 0”的割裂。


---

## 十二、v1.27.0 现实工程化 IV（R-24 ~ R-25，已完成）

| 编号 | 条目 | 状态 | 完成内容 |
|---|---|---|---|
| R-24 | IFC 构件—监测点/摄像头/风险规则绑定台账 | `[x]` | `bim_bindings` 表 + `GET /api/bim/bindings` + `PUT/DELETE /api/bim/bindings/{component_id}`；校验构件存在与风险规则合法性；绑定写入后 `GET /api/bim/components` 台账即时生效（合并传感器/摄像头/告警匹配） |
| R-25 | 历史数据保留清理 | `[x]` | `AlertStore.cleanup_retention()` 按告警/监测/审计/证据四类保留天数清理；默认 dry-run；`POST /api/admin/retention/cleanup` 与 `tools/retention_cleanup.py --apply`；清理已关闭告警孤儿证据 |

完成记录（v1.27.0）：新增 `tests/test_engineering_v127.py` 2 项；全量 175 passed / 1 skipped；ruff 通过；只读与破坏性操作分离（API/CLI 默认 dry-run）。仍仅 R-01（AGPL 姿态权重许可）、R-10（无 GPU 训练环境）保持 `[!]` 外部阻塞。


---

## 十三、v1.28.0 细看审计：修正“已完成”口径 + 外部对标缺口（未完成项保留）

> **口径修正**：前文“计划全量收口”只代表当时内部 ROADMAP 的条目已落地，不代表产品对标外部 HSE/智慧工地平台没有缺口。以下 10 项真实缺陷已在本版修复，其余外部差距保留为 `[ ]`，进入后续队列。

### 13.1 本版修复（已落地，均有测试）

- IFC 构件绑定按 `(component_id, project_id)` 隔离（旧表自动迁移）；`GET/PUT/DELETE /api/bim/bindings`、`/api/bim/components` 与台账全部按项目。
- 最新帧 `LATEST` 按项目存储（memory/sqlite/redis 后端统一支持 `project_id` key），SSE 与 `/api/dashboard?project_id=` 不再跨项目串台。
- `/api/demo/reset|seed` 只清指定项目的告警/监测/证据/工单，不再清空其他项目；前端“恢复初始态势”携带当前项目。
- `DELETE /api/projects/{id}` 有关联数据时返回 400 并列出数量，空项目可删，避免孤儿数据。
- 工单 `due_at` 可用 `null` 清空；`/api/alerts/export.csv` 支持 `project_id/status/domain` 过滤；前端 API 模式导出改为后端 CSV。
- 真实后端模式下无测点显示“未接入”，无最新帧/告警显示 0 分“暂无实时数据”，移除 `applyRemoteDashboard` 的硬编码监测值；上传 IFC 带当前 `project_id`。
- 保留清理 dry-run 的孤儿证据预估补全；新增/更新 `tests/test_audit_v128.py` 等测试。

### 13.2 外部对标缺口（仍未完成，`[ ]` 保留，禁止口头宣称完成）

| 编号 | 条目 | 状态 | 对标依据与验收要点 |
|---|---|---|---|
| R-26 | 项目成员权限与多租户 | `[x]` | 项目成员表 `project_members` + `GET/POST/DELETE /api/projects/{id}/members`（仅管理员）；中间件拦截非默认项目 query/header 访问；告警详情/证据/流转、工单、IFC、GB 通道、摄像头等请求体 project_id 也做成员校验；项目列表按成员过滤；项目角色 viewer 只读、operator 可写；未做 OIDC/JWT project claim 与按项目细分权限矩阵（边界如实保留） |
| R-27 | 人员实名/考勤/培训证书/安全员台账 | `[x]` | 已完成：`personnel/certificates/training_records` 表，人员 CRUD（证件仅存后四位）、证书增删查与 expired/expiring/valid 动态状态、到期提醒接口、三级安全教育/培训记录与汇总；不虚构人脸考勤；独立 `/hse` 前端页已提供人员证书/培训/巡检/危险源/作业票/事故/整改复核全流程操作 |
| R-28 | HSE 完整闭环（巡检/危险源/事故/作业票/整改复核） | `[x]` | 已完成核心：巡检模板编号+逐项 criterion/result/action_taken+签名、findings_count；危险源 5×5 矩阵自动 risk_score/risk_level 与受控状态；作业票 hot_work/confined_space/height/lifting/excavation/electrical 审批/驳回/吊销；事故近失/轻/重/死亡分级+时间线+根因/纠正措施；工单 CAPA 复核接口 verify（复核人+复核说明+整改后证据引用，复核后关闭）；证据字段为引用文本，不含文件上传存储；独立 `/hse` 前端页已提供全流程操作 |
| R-29 | 监管隐患编码映射与标准上报 | `[x]` | v1.29 完成 RSK-001~018 本地映射与 JSON/CSV 导出；v1.40 新增通用 JSON POST 上报适配器（`regulatory_config_from_env`/`build_submission_payload`/`submit_payload`）、`regulatory_submissions` 历史表、`/api/regulatory/status|submissions|submit` 与 HSE「监管上报」页（导出/预览/二次确认上报/回执与审计）；未配置端点不伪造、仅 HTTP 2xx 记已受理；浙江平台真实字段/签名/凭证未提供，未发送真实上报，`submission_status` 仍为 `not_submitted` |
| R-30 | 摄像头按项目归属 + 真实视频链路 | `[~]` | 已完成：摄像头项目归属隔离、RTSP 探测与 30 分钟 soak、本地 GB28181 UDP 注册/心跳/可选 SIP Digest 鉴权（401 challenge + MD5 + nonce TTL，v1.40）；未完成：现场 NVR/平台联调、INVITE/RTP/PS/TCP 与目录订阅/点播，`field_validated=false`，暂不宣称“视频已生产级纳管” |
| R-31 | 安全行为模型扩展（抽烟/明火/临时用电/周界） | `[~]` | v1.38 接入明火/烟雾与吸烟模型；v1.40 完成公开 Fire 800 图完整评估并启用 2×2 分块+整帧组合（@0.45 二分类 recall 0.7933 / FP 4/55 / F1 0.8821；火焰组 0.8939；**烟雾组仅 0.0072 不可用**），报告 `docs/FIRE_SMOKE_PUBLIC_EVAL.md`；吸烟仍未做公开集评估，仅单图 0.8074；真实工地评估集仍未解决，不宣称现场可用 |
| R-32 | 证据/审计按项目分区与到期提醒 | `[x]` | `audit_log` 增 `project_id` 并可按项目过滤；对象存储归档 key 改为 `evidence/{project_id}/{alert_id}/...` 与 clips 前缀并兼容旧 key；`/api/reminders` 聚合 + `POST /api/reminders/dispatch` Webhook 外发（需配 `PITSENTINEL_REMINDER_WEBHOOK_URL` 或复用告警 Webhook）；`project_retention` 按项目保留策略与 `/api/projects/{id}/retention`、cleanup 支持项目清理（sensor_readings 无项目维度跳过并提示） |

### 13.3 当前真实状态

- 自动测试：`182 passed / 1 skipped`（含本轮 4 项审计回归）；ruff 通过；前端脚本 `node --check` 通过；空项目移动端/桌面端实测风险 0、测点为空、0 overflow、0 pageerror。
- 仍阻塞（`[!]`）：R-01 AGPL 姿态权重许可、R-10 无 GPU 训练环境。
- 仍缺（`[ ]`）：R-26 ~ R-32 如上；真实工地数据/摄像头/GB28181 网关尚未联调，对外材料必须如实写“演示/试点数据”。


---

## 十四、v1.29.0 P0 推进：项目成员权限（R-26 完成）与摄像头项目归属（R-30 部分）

- **R-26 项目成员权限**：新增 `project_members(project_id, subject, role)` 表与成员管理 API（仅 admin）；在鉴权配置启用时，非默认项目的 query/header 请求由中间件校验成员身份，请求体携带的 project_id 由 `_ensure_project_access` 再做一次校验；viewer 成员只读、operator 及以上可写；`/api/projects` 只返回当前身份可访问的项目；告警详情/证据/流转、告警转工单、IFC 导入/清空、GB 通道写操作、摄像头启动/更新/删除/停止均覆盖。边界：未做 OIDC/JWT `project` claim 校验，权限仍是“全局角色 ∩ 项目角色”，没有按钮级细粒度权限。
- **R-30 摄像头项目归属**：`cameras` 表自动迁移 `project_id`；`GET /api/cameras?project_id=` 按项目返回配置并隐藏无配置运行时；`POST /api/cameras/start`、`PUT /api/cameras/{id}` 支持并校验 `project_id`；启动/停止/更新/删除均做项目成员/写权限校验。真实 RTSP 现场长稳与 GB/T 28181 网关联调仍未完成，R-30 保持 `[~]`。
- **验证**：新增 `tests/test_engineering_v129.py` 2 项（成员越权 401/403、成员授权/移除、viewer 只读、告警按 ID 越权、摄像头按项目过滤与迁移）；全量 184 passed / 1 skipped，ruff 通过。
- **未完成（保持 `[ ]`）**：R-27 人员/证书/培训、R-28 HSE 巡检/危险源/作业票/整改复核、R-29 浙江 RSK 编码、R-31 安全行为模型扩展、R-32 证据审计项目分区与到期提醒；真实工地/摄像头/GB28181 网关未联调。


---

## 十五、v1.30.0 继续补齐：R-27 / R-28 / R-29 完成、R-32 部分

- **R-27 人员/证书/培训**：新增 `personnel`、`certificates`、`training_records` 表与 `/api/personnel*`、`/api/certificates/expiring`、`/api/personnel/{id}/training`；证书状态按 `expires_at` 动态计算 valid/expiring/expired；证件仅存后四位；不虚构人脸考勤。边界：暂无独立前端页面。
- **R-28 HSE 闭环**：新增 `inspections/inspection_items`、`hazards`、`work_permits`、`incidents` 表与 `/api/inspections*`、`/api/hazards*`、`/api/work-permits*`、`/api/incidents*`；危险源 5×5 自动风险分级；工单增加 `source_type/source_id/evidence_before/evidence_after/verified_by/verified_at`，新增 `POST /api/work-orders/{id}/verify` 要求复核人+复核说明后才能关闭。边界：证据为引用文本无文件上传；暂无独立前端页面。
- **R-29 浙江 RSK 编码**：`pitsentinel/regulatory.py` 18 类编码 + 规则映射；`/api/regulatory/codes`、`/api/regulatory/export`（JSON/CSV BOM），`submission_status` 恒为 `not_submitted`，不伪造上报成功。
- **R-32 部分**：审计日志增 `project_id` 并支持 `/api/audit?project_id=` 过滤；`/api/reminders` 聚合到期证书/逾期工单/即将到期作业票；未完成对象存储项目前缀、主动通知推送与按项目保留策略配置，保持 `[~]`。
- **验证**：新增 `tests/test_engineering_v130.py` 3 项；全量 187 passed / 1 skipped；ruff 通过。R-30 保持 `[~]`（真实 RTSP/GB28181 未联调）、R-31 保持 `[ ]`（需合规权重与实测报告）。


---

## 十六、v1.31.0 收尾：HSE 前端、R-32 完成、R-30 代码侧探测

- **HSE 前端**：新增 `/hse` 管理台（`web/hse.html` + `web/hse.js`），覆盖总览提醒、人员证书培训（含个人档案弹窗）、安全巡检、危险源、作业票、事故调查、整改复核；主站导航加“HSE 管理台”入口；截图 `docs/assets/screenshots/hse-overview.png`。
- **R-32 完成**：对象存储 key 按 `evidence/{project_id}/{alert_id}/...` 归档并支持按项目列出；`ReminderNotifier` + `POST /api/reminders/dispatch` 提醒 Webhook 外发；`project_retention` 表 + `GET/PUT /api/projects/{id}/retention`，cleanup 支持 `project_id` 并沿用项目策略，按项目只清理告警/审计/证据（`sensor_readings` 无项目维度时跳过并提示）。
- **R-30 代码侧**：`pitsentinel/rtsp.py` + `tools/rtsp_probe.py`（ffprobe 探测 RTSP 编码/分辨率/帧率）+ `POST /api/cameras/{camera_id}/probe`。真实摄像头长稳与 GB/T 28181 网关仍需现场验收，R-30 保持 `[~]`。
- **外部阻塞保持 `[ ]`**：R-31 抽烟/明火/临时用电模型需要合规权重、标注数据与现场样本，当前环境无法真实训练/验收，未用假模型充数。
- **验证**：新增 `tests/test_engineering_v131.py` 5 项；全量 192 passed / 1 skipped；ruff、`node --check web/hse.js` 通过；Chromium 无头实际渲染 `/hse` 截图确认。


## 十七、v1.32.0 全量收口：剩余项一次清点完成（`docs/V1.32-FULL-CLOSEOUT-PLAN.md`）

- **A1 项目级传感器保留清理**：`cleanup_retention(project_id=)` 现在同时按项目清理 `sensor_readings`，移除“跳过”提示。
- **A2 OIDC/JWT 项目 claim**：`AuthManager` 解析 `projects` / `project_roles` / `project_memberships` claim；项目角色由 JWT/RBAC claim 与成员表解析，项目内读写按项目角色控制（全局 viewer 可在已授权项目内拥有 operator 写权限），全局管理接口仍要求全局权限；中间件、`_ensure_project_access`、`/api/projects` 列表、SSE 统一使用；`/api/events` 支持 `api_key` query 校验。
- **A3 前端访问令牌**：主站系统中心新增令牌输入框（localStorage），API 请求/CSV 导出/周报下载带 `X-API-Key`，SSE 带 `api_key`；HSE 管理台新增“设置令牌”；配套静态检查通过。
- **A4 R-30 代码侧国标信令**：`pitsentinel/gb28181_gateway.py` + `tools/gb28181_gateway.py` 实现本地 UDP SIP REGISTER/MESSAGE Keepalive、设备白名单与心跳回调；`/api/gb28181/gateway` 说明能力与边界；真实 UDP 环回测试通过。现场设备联调仍 `[~]` 外部阻塞。
- **A5 R-31 规则/适配层**：`configs/safety_behaviors.json` + `pitsentinel/behaviors.py` + `GET /api/behaviors`；临电传感器规则（漏电/线缆温度/电压）、视觉类别→规则/RSK 编码映射（含 fire→open_flame、cigarette→smoking 等别名）、`BehaviorVisionDetector` ONNX 适配器与模型就绪探测；无合规权重时明确返回 `rule_ready_model_missing`，不伪造准确率。真实视觉模型仍 `[ ]` 外部阻塞。
- **A6 CI E2E 门禁**：`.github/workflows/ci.yml` e2e job 去掉 `continue-on-error`，改为阻断检查。
- **验证**：新增 `tests/test_engineering_v132.py` 6 项；全量 199 项：198 passed / 1 skipped；`ruff check .` 通过；`node --check web/hse.js` 与静态页检查通过。
- **外部阻塞保持**：R-01 合规姿态权重、R-10 GPU 训练、R-30 真实 RTSP/GB28181 现场联调、R-31 真实行为模型权重与现场评估、R-23 真实工地数据、监管平台凭证；详见 `docs/V1.32-FULL-CLOSEOUT-PLAN.md` B 节。


## 十八、v1.33.0 代码重构与清理：模块化、去旧、优化

- **前端模块化**：`prototype/index.html` 从 383KB 单文件拆成 HTML 外壳 + `styles.css` + `app.js` + `twin.js`；`tools/build_web.py` 支持 `@include` 展开和 `--static-out` 独立静态产物；`web/index.html` 可复现构建。
- **后端模块化**：身份/项目授权抽到 `pitsentinel/access.py`；33 个 Pydantic 模型抽到 `pitsentinel/api_models.py`；HSE 人员/证书/巡检/危险源/作业票/事故/提醒/监管导出拆为 `pitsentinel/hse_api.py` 路由工厂；`app.py` 净减 900+ 行（约 2350 行），只做路由装配。
- **旧内容清理**：删除原型中的巨型内联 style/script（保留到独立源文件）；移除 app.py 重复模型/内联策略实现；无运行时产物入库。
- **鉴权强化**：`access.py` 收紧项目角色写权限——全局 viewer 仅能在获得项目写角色的项目范围接口写入，禁止借项目 claim 创建项目/恢复摄像头/写帧/写评估等全局操作；修复通配 claim 覆盖显式项目角色；修复 `/api/evaluation/detections` 未鉴权与 `/api/audit` 未登录可读；摄像头/告警/证据归档/BIM 绑定/IFC 清理补齐项目归属校验；告警/HSE/摄像头/审计/证据归档列表未传 `project_id` 时按可读项目集合过滤（非管理员不再返回全项目）。
- **回归测试**：新增 `tests/test_engineering_v133.py` 5 项，覆盖项目角色不提权、wildcard claim 优先级、跨项目告警/摄像头/HSE/BIM 隔离、模块边界。
- **仓库卫生门禁**：新增 `tests/test_repo_hygiene_v133.py` 4 项，校验前端构建可复现、静态产物无后端标记、git 不跟踪 db/onnx/缓存、架构文档覆盖核心模块。
- **文档**：新增 `docs/ARCHITECTURE.md` 与 `docs/REAL_ENGINEERING_V1.33.md`。
- **验证**：全量 208 项 207 passed / 1 skipped；E2E 1 passed；ruff、node --check、静态检查通过。
- **外部阻塞保持不变**：R-01、R-10、R-30 现场联调、R-31 真实权重/现场评估、真实工地试点、监管平台凭证；不伪造。


---

## 十九、v1.34.0 后端继续拆分：摄像头与项目/BIM/国标路由工厂化

- **新增 `pitsentinel/camera_api.py`**：摄像头启动/恢复/注册启动/配置更新/删除/停止/列表/WS 计数/片段/快照/MJPEG 流/检测结果/RTSP 探测全部路由抽为 `build_camera_router` 工厂，仍沿用 `write_auth`、`_ensure_project_access` 与 `_read_scope` 实现项目隔离。
- **新增 `pitsentinel/asset_project_api.py`**：项目 CRUD/成员、保留策略与清理、BIM 构件/绑定、IFC 导入/清理、GB/T 28181 通道台账路由抽为 `build_asset_project_router` 工厂，`list_projects` 按可读项目集合过滤。
- **清理与收敛**：`app.py` 由约 2350 行降到约 1820 行（净减 500+ 行），仅保留路由装配与剩余领域接口；移除 `access.py` 中未使用的 `accessible_exists`；修复拆出后 `probe_rtsp` 测试补丁目标与模块边界。
- **回归测试**：新增 `tests/test_engineering_v134.py` 3 项，覆盖模块边界、抽离后摄像头/项目/BIM/国标接口的跨项目 403 与列表过滤。
- **验证**：全量 211 项 210 passed / 1 skipped；`ruff check .`、`node --check`、`python3 tools/build_web.py` 一致性通过。
- **外部阻塞保持**：R-01、R-10、R-30 现场联调、R-31 真实权重/现场评估、R-23 真实工地数据、监管平台凭证；不伪造。
- **真实后端验收**：修复 `tools/demo_acceptance.py` 相对/绝对截图目录路径处理，真实 uvicorn + 临时 SQLite 跑通 8/8 演示场景（12 条告警，version 1.35.0），Playwright 桌面/移动截图 `docs/screenshots/acceptance-overview.png`、`docs/screenshots/acceptance-overview-mobile.png`。
- **真实界面验收（2026-12-31）**：`tools/demo_acceptance.py` 真实 uvicorn + 临时 SQLite 跑通 8/8 演示场景（12 条告警），Playwright 桌面 1440×1000 / 移动 390×844 截图确认抽离后摄像头/项目/BIM 路由仍驱动总览正常渲染（后端已连接 · SQLite）；截图 `docs/screenshots/v134-overview.png`、`docs/screenshots/v134-overview-mobile.png`。

---

## 二十、v1.35.0 后端模块化继续：告警/证据/工单与 Agent 路由抽离

- **新增 `pitsentinel/alert_api.py`**：隐患工单 CRUD/CAPA 复核/告警转工单、告警列表/筛选/CSV 导出、告警详情/片段/证据包/对象存储归档/流转，抽为 `build_alert_router` 工厂；列表与 CSV 导出共用 `_alert_rows` 过滤逻辑，减少重复代码。
- **新增 `pitsentinel/agent_api.py`**：Agent 状态/任务创建/任务列表/详情/SSE 快照流/取消/审批/派单任务/指标，抽为 `build_agent_router` 工厂；写接口继续挂 `write_auth` / `require_permission("agent.task")`。
- **装配层继续收敛**：`app.py` 从约 1828 行降到约 1399 行，仅保留装配、生命周期、实时帧/摄像头写帧、演示与系统/传感/评估/阈值等剩余接口。
- **回归测试**：新增 `tests/test_engineering_v135.py` 3 项，覆盖模块边界、告警/工单跨项目 403 与列表过滤、本项目告警转工单幂等/流转/复核、Agent 路由响应。
- **验证**：全量 214 项 213 passed / 1 skipped；E2E 1 passed；`ruff check .`、`node --check`、`python3 tools/build_web.py` 一致性通过；真实后端 `tools/demo_acceptance.py` 8/8 场景、12 条告警并重拍桌面/移动端截图。
- **真实界面验收（2026-12-31）**：真实 uvicorn + 临时 SQLite 跑完 8/8 演示场景（12 条告警），Playwright 桌面 1440×1000 / 移动 390×844 确认告警/工单/Agent 路由抽离后总览与告警列表正常渲染；截图 `docs/screenshots/v135-overview.png`、`docs/screenshots/v135-overview-mobile.png`。
- **真实界面验收（2026-12-31）**：真实 uvicorn + 临时 SQLite 跑完 8/8 演示场景（12 条告警），Playwright 桌面 1440×1000 / 移动 390×844 截图正常渲染“后端已连接 · SQLite”总览；截图 `docs/screenshots/v136-overview.png`、`docs/screenshots/v136-overview-mobile.png`。
- **外部阻塞保持不变**：R-01、R-10、R-30 现场联调、R-31 真实权重/现场评估、R-23 真实工地数据、监管平台凭证；不伪造。


---

## 二十、v1.35.0 告警/工单/证据与 Agent 路由工厂化

- **新增 `pitsentinel/alert_api.py`**：告警列表/CSV 导出/详情/片段/证据包/归档/流转与隐患工单 CRUD/复核/转单全部路由抽为 `build_alert_router` 工厂；列表与 CSV 导出复用 `_alert_rows` 统一项目读取范围与筛选条件，避免重复过滤逻辑。
- **新增 `pitsentinel/agent_api.py`**：Agent 状态、任务创建/列表/详情/SSE 流/取消、审批、派单任务与指标路由抽为 `build_agent_router` 工厂，依赖 `get_store` / `get_agent_service` / `write_auth` / `require_permission` 注入。
- **清理与收敛**：`app.py` 从 1828 行降到约 1399 行（净减 400+ 行），移除重复的告警筛选与 Agent 路由块，仅保留装配层、帧接入/演示/事件/传感器/评估/配置等接口。
- **回归测试**：新增 `tests/test_engineering_v135.py` 3 项，覆盖模块边界、抽离后告警/工单跨项目隔离与幂等转单、Agent 路由可响应。
- **验证**：全量 214 项 213 passed / 1 skipped；`ruff check .`、`node --check`、`python3 tools/build_web.py` 一致性通过。
- **外部阻塞保持**：R-01、R-10、R-30 现场联调、R-31 真实权重/现场评估、R-23 真实工地数据、监管平台凭证；不伪造。

---

## 二十一、v1.36.0 后端模块化继续：运维/传感/资产/审计/指标与配置评估路由抽离

- **新增 `pitsentinel/ops_api.py`**：多工程域列表/演示、传感器列表/概览/历史、知识图谱、设备资产列表/心跳、审计列表、`/api/metrics` 聚合指标，抽为 `build_ops_router` 工厂；全部依赖（Store、DomainRegistry、AgentService、Engine、ObjectStore、PgMirror、AuthManager、Observability 等）通过 getter 注入，保持测试可替换。
- **新增 `pitsentinel/config_eval_api.py`**：检测评估 summary/detections/cases 与规则阈值读取/更新/回滚，抽为 `build_config_eval_router` 工厂；阈值写操作继续要求 `config.edit` / `config.rollback` 权限。
- **装配层继续收敛**：`app.py` 从约 1399 行降到约 1219 行，保留装配、生命周期、健康检查、实时帧接入、态势/预测/报告/诊断与演示主流程。
- **回归测试**：新增 `tests/test_engineering_v136.py` 3 项，覆盖模块边界、传感器/审计项目隔离与指标版本、阈值与评估权限校验。
- **验证**：全量 217 项 216 passed / 1 skipped；`ruff check .`、`node --check`、`python3 tools/build_web.py` 一致性通过；真实后端演示验收与截图见下。
- **外部阻塞保持不变**：R-01、R-10、R-30 现场联调、R-31 真实权重/现场评估、R-23 真实工地数据、监管平台凭证；不伪造。


---

## 二十二、v1.37.0 全仓 bug 扫描、安全加固与外部库替换

- **外部库替换**：`pitsentinel/ifc_bim.py` 重写为基于开源 `ifcopenshell`（requirements.txt 增加 `ifcopenshell>=0.7`），移除手写 STEP 词法解析器；OIDC discovery 改用已依赖的 `httpx` 并限制 http(s) 与超时。
- **跨项目隔离修复**：`/api/state` 增加 `Request`/`project_id` 与 RBAC 可读范围校验；`/api/graph` 按可读项目过滤告警与派单任务；工单创建/改项目校验关联告警项目归属；告警片段归档 key 统一 `evidence/{pid}/clips/...` 并兼容旧 key 查询；告警证据传感器时序按告警项目过滤。
- **安全与健壮性修复**：`camera_id` 增加正则/路径穿越校验（Pydantic + CameraManager + ClipRecorder 安全目录键）；`mqtt_ingest.py` 适配 paho-mqtt 2.x `CallbackAPIVersion.VERSION1`；`auth.py` 项目角色支持 OIDC `project_memberships` 列表；`WebhookNotifier`/邮件通知失败不占用冷却并清理邮件头；`forecast.sensor_pressure` 绝对速率不被小百分比速率阻塞；`zones.LineMonitor.reset()` 重建 `LineZone`；`bim.py` 摄像头列表空值防护；`agent/rag.py` 清理已删除文档的陈旧分块。
- **静态检查清零**：`python3 -m mypy app.py pitsentinel tools --ignore-missing-imports` → 74 files, 0 errors；`python3 -m bandit -q -r app.py pitsentinel tools --severity-level medium` → 0 中危/高危（SQL 动态子句均经白名单/固定片段并标注 nosec）；`ruff check .` 通过；`node --check` 通过。
- **回归测试**：新增 `tests/test_engineering_v137.py`（8 项）与 `tests/test_audit_v137_security.py`（9 项）；全量 234 项 233 passed / 1 skipped。
- **真实后端验收**：`tools/demo_acceptance.py` 8/8 场景、12 条告警、version 1.37.0；Playwright 桌面 1440×1000 / 移动 390×844 截图 `docs/screenshots/v137-overview.png`、`docs/screenshots/v137-overview-mobile.png`，确认「后端已连接 · SQLite」与总览正常渲染。
- **审计归档**：完整扫描方法、逐模块缺陷与修复、外部库替换、剩余 LOW 项复核、真实截图与外部边界见 [`docs/AUDIT_V1.37_FULL_SCAN.md`](AUDIT_V1.37_FULL_SCAN.md)。
- **外部阻塞保持不变**：R-01、R-10、R-30 现场联调、R-31 真实权重/现场评估、R-23 真实工地数据、监管平台凭证；不伪造。


---

## 二十三、v1.38.0 计划书代码侧收口：合规姿态/行为权重接入与 RF-DETR 真实冒烟训练

- **R-01 完成（合规姿态）**：`pitsentinel/pose.py` 新增 `RTMPoseEstimator`（`rtmlib 0.0.16` + RTMPose Body7 + YOLOX-M HumanArt，Apache-2.0，权重不入库）；`app.py` 支持 `PITSENTINEL_POSE_BACKEND=rtmpose`/`PITSENTINEL_RTMPOSE_MODEL`；真图 3 人骨架 + PPE 归属验证，截图 `docs/screenshots/live-pose-demo.png`；旧 YOLO-pose 路径保留。
- **R-31 适配/模型侧完成（现场评估仍外部边界）**：`pitsentinel/behaviors.py` 新增 `FireSmokeClassifier`、`SmokingVisionDetector`、`CompositeBehaviorDetector`；`configs/safety_behaviors.json` 新增 `vision.fire_classifier`/`vision.smoking_classifier`；`EdgePipeline` 行为命中转事件并经 EventGate；明火样例 0.85 生成事件截图 `docs/screenshots/live-fire-behavior-demo.png`。**如实记录**：公开 Fire 验证集抽 30 fire + 30 normal，fire 集 argmax `[21,9,0]`、`fire>0.5` 仅 2/30，normal 集 29/30 正确；吸烟仅 1 张公开网页图 0.8074（不提交、不宣称工地可用）。
- **R-10 代码侧/CPU 冒烟完成（GPU 生产训练仍外部边界）**：修复 `tools/rfdetr_ppe_pipeline.py` 类别数/类名参数与数据集目录校验；修复 `RFDETRGenericONNXDetector` 背景槽与多类 sigmoid 解码；CPU 1 epoch 3 图小样本真实训练导出 109MB ONNX（不入库），样例图 17 个低置信 person 框（最高 0.216）；新增 `tests/test_engineering_v138.py` 8 项。
- **验证**：`pytest -q` 242 项 **240 passed / 2 skipped**；mypy 74 文件 0 错误；ruff 通过；bandit 中高危 0；compileall、`node --check`、`tools/build_web.py` 通过；`tools/demo_acceptance.py` 8/8 场景、12 条告警、version 1.38.0；桌面/移动真实后端截图 `docs/screenshots/v138-overview.png`、`v138-overview-mobile.png`。
- **外部边界**：R-30 现场 RTSP/GB28181 设备联调、R-23 真实工地 IFC/监测/摄像头数据、监管平台正式上报凭证、R-31 真实工地评估集、R-10 GPU 生产训练与真实标注集；不伪造结果。
- **详细计划/结果/边界**：见 [`docs/V1.38-CLOSEOUT-PLAN.md`](V1.38-CLOSEOUT-PLAN.md)。


---

## 二十四、v1.40.0 现场公开集评估与监管上报适配器（E1/E3/E4/E5 代码侧收口）

- **E1 明火/烟雾公开集评估**：`FireSmokeClassifier` 支持 `tile_grid` 非重叠分块与 `include_whole_frame` 概率叠加，`predict_probabilities` 返回逐类最大概率；`configs/safety_behaviors.json` 启用 `tile_grid=2` / `include_whole_frame=true` / `threshold=0.45` 并写入公开集 calibration；新增 `tools/eval_fire_smoke.py`（整帧/分块/组合 × 阈值 0.30–0.60 × 分组与二分类 + `--from-json`）。公开 Fire valid 800 图（330 火焰 / 415 烟雾 / 55 正常）：@0.45 整帧 recall 0.5866 / FP 3、分块 0.7772 / FP 4、组合 **0.7933 / FP 4 / F1 0.8821**；组合分组火焰 295/330=0.8939、烟雾 **3/415=0.0072（不可用）**、argmax 正常 0.946。报告 `docs/FIRE_SMOKE_PUBLIC_EVAL.md` + JSON。
- **E4 公开真实施工现场 PPE 评估**：新增 `tools/eval_public_ppe.py` 将公开集 8 类映射到现有 10 类模型可评的 5 类（boots/no boots 排除），候选低阈值一次推理扫 0.25–0.60。test 368 图 @0.45 合并 F1 **0.6504** / mAP@50 **0.3975** / mAP@50-95 0.1953；hardhat AP50 0.5602、safety_vest 0.5414、person 0.5188、no_vest 0.3629、**no_helmet AP50 0.0043 / F1 0.05**；valid 555 图 @0.50 F1 0.6582 / mAP@50 0.4145 / no_helmet AP50 0.0032 一致。人工查看 test 样例确认左侧 no helmet 被误判 hardhat 0.887。报告 `docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md` 与 JSON。
- **E3 GB28181 信令增强**：`pitsentinel/gb28181_gateway.py` 新增可选 SIP Digest（RFC 2617 MD5、`qop="auth"`、nonce TTL 300s、401 challenge + stale 判断、`auth_challenges/auth_failures` 统计）；`tools/gb28181_gateway.py` 增 `--auth USER:PASSWORD` / `--realm`；`/api/gb28181/gateway` 能力说明同步。仍未实现 INVITE/RTP/PS/TCP，现场未联调。
- **E5 监管上报适配器与 HSE 页面**：`pitsentinel/regulatory.py` 增 `regulatory_config_from_env`（不回显令牌）、`build_submission_payload`（`pit-sentinel-regulatory-v1`）、`submit_payload`（httpx POST、不跟随重定向、Bearer 可选、仅 2xx 记 submitted）；`store.py` 新增 `regulatory_submissions` 表；`hse_api.py` 新增 `/api/regulatory/status|submissions|submit`（dry_run 不写历史，未配置 `not_configured` 不伪造，成功/失败留痕并审计，项目权限隔离）；`web/hse.html` + `web/hse.js` 新增「08 监管上报」页（四指标卡、通道/导出 JSON/CSV/预览/正式上报、RSK 记录表、上报历史）。真实 uvicorn + 临时 SQLite 截图 `docs/screenshots/v140-hse-regulatory.png`、`v140-hse-regulatory-preview.png`、`v140-hse-regulatory-mobile.png`。
- **HSE 前端交互修复**：`refresh()` 忙碌时改 `pendingRefresh` 排队，修复初始加载期间点击页签被吞；每次刷新统一 `render()` 更新标题、副标题与侧栏高亮；`loadTab()` 不再重复渲染；`reg-layout` CSS 类补移动端单列，消除 29px 横向溢出；Playwright 实测桌面/移动标题与激活导航正确、`overflow=0`、无 pageerror。
- **测试/门禁**：新增 `tests/test_engineering_v140.py` 9 项、`tests/test_readme_v140.py`；版本号 1.40.0；全量 253 项（251 passed / 2 skipped）；mypy 76 文件 0 错误；ruff / bandit 中高危 0 / compileall / `node --check web/hse.js` / `build_web.py` 通过；`tools/demo_acceptance.py` 8/8 场景、12 条告警、version 1.40.0，截图 `docs/screenshots/v140-overview.png`、`v140-overview-mobile.png`。
- **外部边界（不伪造）**：E1 烟雾类别不可用且缺真实施工现场标注集；E2 无 GPU 与真实标注 COCO 集，生产训练未做；E3 无现场 NVR/GB28181 平台凭证；E4 无真实项目 IFC/监测/摄像头资料；E5 浙江“智安工兵”平台接口 schema/签名/账号未提供，未发送任何真实上报。详见 [`docs/V1.40-EVAL-REGULATORY-PLAN.md`](V1.40-EVAL-REGULATORY-PLAN.md)。
