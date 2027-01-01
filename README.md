<p align="center">
  <img src="docs/assets/brand/banner.svg" alt="基坑哨兵 · Pit Sentinel — 深基坑施工现场安全智能检测" width="100%">
</p>

<p align="center">
  <b>把深基坑现场的视频、监测、规则、告警与处置，收进一个能演示、能追问、能闭环的安全智能体。</b>
</p>

<p align="center">
  简体中文 · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <a href="CHANGELOG.md"><img alt="Version" src="https://img.shields.io/badge/version-v1.40.1-e8590c?style=flat-square"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache--2.0-17a398?style=flat-square"></a>
  <a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/badge/Python-3.12-142a36?style=flat-square"></a>
  <a href="https://fastapi.tiangolo.com/"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-SQLite%20%2F%20PG%20mirror-17a398?style=flat-square"></a>
  <a href="https://onnxruntime.ai/"><img alt="ONNX Runtime" src="https://img.shields.io/badge/ONNX-4%20real%20models-e8590c?style=flat-square"></a>
  <a href="https://threejs.org/"><img alt="three.js" src="https://img.shields.io/badge/three.js-r160%20%2B%20physics-d99a24?style=flat-square"></a>
</p>

## 先看 15 秒演示

<p align="center">
  <img src="docs/assets/brand/demo.gif" alt="基坑哨兵动态演示：态势总览 → 三维现场 → 告警闭环 → 监测数据" width="92%">
</p>
<p align="center"><sub><b>态势总览 → 三维现场（拖拽旋转）→ 告警闭环 → 监测数据</b> · 本地真实 FastAPI + 临时 SQLite + 8 个演示场景；画面为合成演示数据，不是真实施工现场记录。</sub></p>

> 想直接打开看？跑 `python3 tools/demo_acceptance.py`，一条命令启动真实后端、灌入 8 个演示场景、抓取证据包并输出桌面/移动端截图与验收报告。

## 这是什么

**基坑哨兵（Pit Sentinel）** 面向赛题 06「深基坑施工现场安全智能检测」：不是静态页面，也不是只会聊天的 Demo，而是 **前端 + FastAPI 后端 + 规则引擎 + 真实 ONNX 视觉模型 + 3D 数字孪生 + HSE/Agent 任务闭环** 的完整可运行程序。

- **8 条深基坑规则 R1–R8**：机械交叉、人员进入回转半径、坡道异常、监测融合、临边防护、个人防护违章、坑边堆载 + 沉降融合、暴雨工况地下水位骤升。
- **真实视觉模型（ONNX Runtime，不依赖 torch）**：人员/机械检测、多类 PPE 归属与平滑、RTMPose 姿态骨架、明火/烟雾分类、吸烟检测；支持视频文件、RTSP、MJPEG 实时流、证据片段。
- **3D 数字孪生**：Three.js + PBR/HDRI + cannon-es 刚体物理，8 大工程场景域、第一人称漫游、R5 围栏缺口 / R6 PPE 部件 / R7 警戒环 / R8 雨幕联动。
- **从告警到闭环**：EventGate 连续帧确认 + 冷却、字段级 diff、证据快照/片段归档、工单 CAPA、HSE 人员证书/巡检/危险源/作业票/事故、Agent 任务/审批/SSE、知识图谱。
- **工业级配套**：RBAC/JWT/OIDC、多项目隔离、API Token、审计、配置版本回滚、对象存储、PostgreSQL 镜像、Prometheus/OTel、MQTT 传感器接入、GB/T 28181 本地信令。

## 界面截图

| 态势总览（夜间工况） | 三维数字孪生（夜景 PBR） |
|---|---|
| ![总览](docs/screenshots/overview-dark.png) | ![三维现场](docs/screenshots/twin-night.png) |

| RTMPose 真实姿态骨架 + PPE 归属 | 明火/烟雾行为识别 |
|---|---|
| ![姿态](docs/screenshots/live-pose-demo.png) | ![明火](docs/screenshots/live-fire-behavior-demo.png) |

| 真实摄像头 MJPEG 与证据片段 | 监测数据与异常趋势 |
|---|---|
| ![摄像头](docs/screenshots/live-cameras-clips.png) | ![监测](docs/screenshots/sensors-monitoring.png) |

| 安全知识图谱 | 一键演示验收（真实后端 8/8 场景） |
|---|---|
| ![知识图谱](docs/screenshots/safety-graph.png) | ![验收](docs/screenshots/acceptance-overview.png) |

| HSE 监管上报（真实后端） | 监管上报移动端 |
|---|---|
| ![HSE 监管上报](docs/screenshots/v140-hse-regulatory.png) | ![监管上报移动端](docs/screenshots/v140-hse-regulatory-mobile.png) |

## 30 秒跑起来

```bash
git clone https://github.com/badhope/pit-sentinel.git
cd pit-sentinel
python3 -m pip install -r requirements.txt
python3 -m uvicorn app:app --host 127.0.0.1 --port 8000
# 打开 http://127.0.0.1:8000
```

一键验收（真实临时 FastAPI + SQLite + 8 场景 + Playwright 截图，需已装 Playwright Chromium）：

```bash
python3 tools/demo_acceptance.py
```

下载可选模型（权重不入库、不随压缩包分发，许可见 [`models/README.md`](models/README.md)）：

```bash
bash models/download_model.sh           # YOLOX-S，Apache-2.0
bash models/download_excavator_model.sh # RF-DETR nano 挖掘机，Apache-2.0
bash models/download_ppe_model.sh       # 多类 PPE YOLOv8n，CC-BY-4.0
bash models/download_pose_model.sh      # RTMPose Body7 + YOLOX-M HumanArt，Apache-2.0
bash models/download_behavior_model.sh  # Fire-Detection-Engine，Apache-2.0
```

## 质量与真实边界（不吹牛版）

| 项目 | 当前结果 |
|---|---|
| 自动测试 | **254 项：252 passed / 2 skipped**（可选 E2E + 已装 rfdetr 时缺依赖分支） |
| 静态与安全 | mypy 74 文件 0 错误；ruff 通过；bandit 中高危 0；compileall / node --check / build_web 通过 |
| 真实后端验收 | 8/8 演示场景、12 条告警、证据包可读；`docs/ACCEPTANCE_REPORT.md` |
| PPE 评估 | 公开真实施工现场集（Roboflow `constructionsite/ppe-fruwx`，MIT，test 368 图）合并 F1 0.6504 / mAP@50 0.3975，`no_helmet` AP@50 仅 0.0043；合成集 F1 0.9956 不代表现场，详见 `docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md` |
| 姿态 | 单张公开真图 3 人骨架 + PPE 归属成功；未做真实工地多工况精度评估 |
| 明火/烟雾 | 公开火灾集 800 图：2×2 分块 + 整帧取最大（`tile_grid=2`、`include_whole_frame=true`）后，阈值 0.45 火焰召回 0.894、正常图误报 4/55；**烟雾仅 3/415（0.007，基本不可用）**；公开室内集非工地，详见 `docs/FIRE_SMOKE_PUBLIC_EVAL.md` |
| 吸烟 | 仅 1 张公开图验证 0.8074；未做工地评估 |
| RF-DETR | CPU 1 epoch / 3 图真实冒烟训练并导出 ONNX（样例最高置信 0.216）；**GPU 生产训练与真实标注集验收未发生** |
| 现场联调 | 本机 MediaMTX + ffmpeg 30 分钟 RTSP soak 通过；国标信令新增可选 SIP Digest（401 挑战 + MD5 校验）本地回环；现场 NVR / GB/T 28181 设备 / 真实工地数据仍待外部条件 |
| 监管上报 | 新增可配置 `PITSENTINEL_REGULATORY_ENDPOINT` 适配：预览不发请求，只有平台 2xx 才记 `submitted` 并存回执/历史，未配置保持 `not_configured`；HSE 管理台新增「监管上报」页；浙江平台账号/接口规范/凭证仍待外部提供 |

完整边界与计划见 [`docs/V1.40-EVAL-REGULATORY-PLAN.md`](docs/V1.40-EVAL-REGULATORY-PLAN.md)、[`docs/V1.38-CLOSEOUT-PLAN.md`](docs/V1.38-CLOSEOUT-PLAN.md)、[`docs/ROADMAP.md`](docs/ROADMAP.md)。

## 核心能力一览

| 模块 | 你能看到什么 |
|---|---|
| 态势总览 / 多项目 | 综合风险分、未闭环告警、3D 观测核心、视频识别、规则研判、Agent 建议、项目切换 |
| 三维现场 | 8 场景域、PBR/HDRI、刚体物理、第一人称漫游、BIM 台账、雨幕/警戒环/围栏缺口 |
| 视频巡检 | 文件/RTSP/摄像头启停、MJPEG 实时流、WS 计数、PPE/姿态/行为标注、证据片段与快照 |
| 告警闭环 / HSE | 告警列表/详情/证据包/CSV、工单 CAPA、人员证书/巡检/危险源/作业票/事故、浙江 RSK 编码导出；监管上报页支持载荷预览、正式提交、真实回执与历史（未配置端点只导出/预览） |
| 监测数据 | 地表沉降/轴力/水位/支撑轴力曲线、异常规则、MQTT 接入、传感器历史与保留策略 |
| 安全图谱 / 设备台账 | 知识图谱、设备资产心跳、离线告警 |
| 系统中心 / 平台化 | RBAC/OIDC、API Token、Agent 任务/审批/SSE、审计、阈值版本回滚、诊断、指标、对象存储、PostgreSQL 镜像 |
| 真实验收工具 | `tools/demo_acceptance.py`、`tools/pilot_acceptance.py`、`tools/benchmark.py`、`tools/eval_ppe_dataset.py`、`tools/eval_public_ppe.py`、`tools/eval_fire_smoke.py`、`tools/rfdetr_ppe_pipeline.py` |

## 架构速览

```text
prototype/ + web/                零构建前端（总览 / 三维 / 视频 / 告警 / 监测 / HSE）
app.py                          FastAPI 装配、生命周期、演示与实时帧入口
pitsentinel/
├── engine.py zones.py temporal.py ppe.py pose.py behaviors.py   规则 / 跟踪 / 姿态 / 行为
├── detector.py tracker.py metrics.py evaluation.py             ONNX 检测 / 评估
├── camera_manager.py edge_pipeline.py clips.py rtsp.py          摄像头 / 边管线 / 证据片段
├── store.py auth.py access.py alert_api.py agent_api.py ...     台账 / 鉴权 / 路由工厂
├── forecast.py reports.py graph.py regulatory.py hse_api.py     预测 / 报告 / 图谱 / HSE
└── agent/                                                       Agent 编排 / RAG / MCP
docs/                            验收报告、架构、能力矩阵、计划与审计
models/ + tools/                 模型下载脚本与训练/验收工具（权重不入库）
```

详细模块边界见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

## 文档导航

- [版本变更](CHANGELOG.md) · [架构与模块边界](docs/ARCHITECTURE.md) · [开源能力覆盖矩阵](docs/CAPABILITY_MATRIX.md)
- [后续计划与外部边界](docs/ROADMAP.md) · [v1.38 计划收口与边界](docs/V1.38-CLOSEOUT-PLAN.md)
- [一键验收报告](docs/ACCEPTANCE_REPORT.md) · [PPE 评估报告](docs/PPE_EVALUATION_REPORT.md) · [RTSP 长时验收](docs/RTSP_SOAK_REPORT.md)
- [模型许可与实测](models/README.md) · [素材许可](docs/ASSETS_AND_LICENSES.md) · [第三方声明](NOTICE)

## 许可证

Apache License 2.0，详见 [LICENSE](LICENSE)。模型权重不随仓库分发，使用前请阅读 [`models/README.md`](models/README.md) 与 [`NOTICE`](NOTICE) 中的许可与署名要求。

<p align="center"><sub>基坑哨兵 · Pit Sentinel / 06 — 让现场风险被看见、被解释、被处置。</sub></p>
