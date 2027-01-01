# 基坑哨兵 · 代码架构与模块边界（v1.40.0）

> 本文件是代码结构与扩展约定入口；`app.py` 负责装配与接口层，可复用逻辑全部下沉到 `pitsentinel/` 模块。

## 1. 分层

```
prototype/（前端源码壳）
├── index.html      HTML 骨架 + /* @include:xxx */ 占位
├── styles.css      全部样式（原单文件 <style> 抽出）
├── app.js          主站业务脚本（状态、API 接入、告警/监测/BIM/系统中心）
└── twin.js         Three.js 三维现场模块（原 type=module 脚本抽出）
        │  python3 tools/build_web.py
        ▼
web/index.html      同源单文件构建产物（本地贴图/vendor + backend 标记）
web/hse.html + hse.js  HSE 管理台独立页面

pitsentinel/（后端领域模块）
├── auth.py / access.py              身份解析、JWT/OIDC、项目 claim/成员策略
├── api_models.py                    全部 FastAPI Pydantic 请求/响应模型（从 app.py 抽离）
├── hse_api.py                       HSE 独立路由工厂（人员/证书/培训/巡检/危险源/作业票/事故/提醒/监管导出/监管上报状态·历史·提交）
├── camera_api.py                    摄像头独立路由工厂（配置/启停/探测/片段/快照/MJPEG/检测）
├── asset_project_api.py             项目/BIM-IFC/保留策略/GB-T 28181 通道路由工厂
├── alert_api.py                     告警/证据归档/隐患工单路由工厂（列表与 CSV 导出复用统一过滤）
├── agent_api.py                     Agent 任务/审批/SSE/派单/指标路由工厂
├── ops_api.py                       多工程域/传感器/设备台账/审计/系统指标路由工厂
├── config_eval_api.py               检测评估与规则阈值配置路由工厂
├── store.py                         SQLite 台账（告警/监测/工单/HSE/IFC/项目/审计/保留策略/监管上报表）
├── regulatory.py                    浙江 RSK-001~018 映射、导出、监管上报配置/载荷/HTTP 提交（仅 2xx 记受理）
├── gb28181_gateway.py               GB/T 28181 UDP SIP REGISTER/MESSAGE 网关（可选 Digest 鉴权，不含 INVITE/RTP）
├── behaviors.py                     行为视觉适配器（FireSmokeClassifier 分块/整帧、SmokingVisionDetector、CompositeBehaviorDetector）
├── engine.py / zones.py / temporal.py / tracking.py / ppe.py / detector.py / pose.py  视觉与规则内核（pose.py 含 YOLOv8-pose 解码与 rtmlib RTMPoseEstimator）
├── camera_manager.py / edge_pipeline.py / rtsp.py / clips.py  摄像头、边管线、RTSP 探测、证据片段
├── ifc_bim.py / bim.py              IFC STEP 元数据解析（ifcopenshell）、BIM 构件—监测点/摄像头绑定台账
├── forecast.py / reports.py / behaviors.py  风险预测、周期报告、安全行为规则与模型适配（FireSmokeClassifier / SmokingVisionDetector / CompositeBehaviorDetector）
├── gb28181_gateway.py               GB/T 28181 本地 UDP SIP 信令接收器（代码侧）
├── mqtt_ingest.py / state_backend.py / object_store.py / pg_mirror.py / notify.py / metrics.py  集成与基础设施
├── domains.py / regulatory.py / evaluation.py / review.py / calibration.py / graph.py  工程域与治理辅助
└── agent/                           Agent 服务（工具、编排、MCP、记忆）
        │
        ▼
app.py             FastAPI 路由装配（include_router HSE/摄像头/项目资产/告警工单/Agent/运维/配置评估子路由）、生命周期、演示/导出接口
tools/             构建、验收、基准、RTSP/国标探测、保留清理、演示脚本
tests/             单元/集成/审计/卫生检查（含可选 Playwright E2E）
```

## 2. 关键约定

1. **前端只改 `prototype/` 源码**：改完必须运行 `python3 tools/build_web.py` 重新生成 `web/index.html`；CI 会校验 `web/index.html` 与构建结果一致。
2. **静态发布单文件**：`python3 tools/build_web.py --static-out <path>` 生成展开模块、保留远端字体/贴图 URL 的独立 HTML，不注入后端标记。
3. **鉴权策略只在 `pitsentinel/access.py` / `auth.py`**：新写接口必须挂 `require_write_auth` 或 `require_permission`，并在处理器内对请求体 `project_id` 调用 `_ensure_project_access`；抽离到 `*_api.py` 路由工厂时必须把鉴权依赖作为工厂参数传入，禁止模块级直连 `app.store`。
4. **多项目隔离**：告警、工单、监测读数、IFC 构件/绑定、摄像头配置、审计、保留策略均带 `project_id`；新增表/查询必须带项目维度。
5. **不伪造边界**：外部模型权重、GPU 训练、现场摄像头/GB28181 网关、真实工地数据不在本仓库伪造；接口返回明确 `rule_ready_model_missing` / `field_validated=false` 等状态。
6. **数据目录不入库**：`data/`、`*.db`、`models/*.onnx`、缓存目录均在 `.gitignore`；仓库只保留下载脚本与许可说明。

## 3. 常用验证

```bash
python3 -m pytest -q
ruff check .
node --check prototype/app.js && node --check prototype/twin.js && node --check web/hse.js
python3 tools/build_web.py
python3 tools/demo_acceptance.py
```
