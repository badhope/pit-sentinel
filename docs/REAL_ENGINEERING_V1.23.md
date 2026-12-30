# 基坑哨兵 v1.23.0 · 现实工程化补强记录（R-15 ~ R-18）

> 面向真实深基坑监测场景补齐四类高频能力：风险预测、周期报告、设备/通信健康诊断、BIM 构件映射台账。均基于当前真实 SQLite 台账与 API 运行，不伪造训练模型或现场实测。

## 1. R-15 可解释风险预测

- **入口**：`GET /api/risk/forecast?horizon_hours=1|4`；`GET /api/dashboard` 同时返回 `forecast`（1h）。
- **实现**：`pitsentinel/forecast.py` 的 `build_risk_forecast()`，融合当前综合风险分、未闭环告警（高/中风险数量）、监测点超限/关注数量与 1h 变化率、雨雾/低照度环境，输出 `probability_1h`、`probability_4h`、`level`、`drivers` 与 `action`。
- **定位**：可解释加权 logistic 预测（规则兜底，非训练模型）；只做提前关注，告警裁决仍由确定性规则引擎负责。
- **界面**：总览「风险研判」卡片新增未来 1h 风险预测行（概率、等级、前两位驱动因素，悬停显示方法与建议）。

## 2. R-16 周期监测报告

- **入口**：`GET /api/reports/periodic?days=7&format=json|markdown`。
- **实现**：`pitsentinel/reports.py` 从真实台账汇总周期内告警（按规则/严重度/状态）、闭环率、监测点超限/关注清单、设备在线/延迟/离线统计、未来 4h 风险预测，渲染 Markdown 周报/月报。
- **界面**：总览「更多 ▾ → 导出监测周报」，真实下载 `基坑哨兵_监测周报_YYYYMMDD.md`。
- **边界**：用于试点复盘与周期性汇报，不替代按监测规范需签字的正式报告。

## 3. R-17 设备与通信健康诊断

- **入口**：`GET /api/diagnostics`。
- **检查项**：SQLite 主库、Agent 服务、证据对象存储、摄像头接入（运行/错误）、监测点（超限/关注）、设备心跳台账（在线/延迟/离线）、MQTT 通道、多 worker 状态后端、磁盘空间。
- **输出**：`status=ok|warn|error`、`summary` 与逐项 `detail/action` 建议。
- **界面**：系统中心「设备与通信健康诊断」面板，固定展示各检查项状态与处置建议。

## 4. R-18 BIM 构件—监测点—摄像头—告警映射台账

- **配置**：`configs/bim_components.json`（6 个演示构件，含 `component_id`、`ifc_class`、`sensor_ids`、`camera_ids`、`risk_rules`、`anchor_3d`）。
- **入口**：`GET /api/bim/components`。
- **实现**：`pitsentinel/bim.py` 将构件与当前监测点状态、摄像头运行状态、未闭环告警实时拼接，输出每个构件的风险等级、关联告警数与原因。
- **界面**：三维现场页底部「BIM 构件映射台账」面板。
- **边界**：当前以 JSON 构件台账模拟 IFC 映射，`component_id` 可替换为真实 IFC GlobalId；尚未实现 IfcOpenShell/IFC 文件解析与真实 BIM 模型加载。

## 5. 验收与截图

- 自动测试：新增 `tests/test_engineering_v123.py` 5 项（预测函数、dashboard/预测接口、周期报告 JSON+Markdown、诊断接口、BIM 台账）。
- 全量测试：**163 项**（默认 162 passed / 1 skipped 可选 E2E；`PITSENTINEL_E2E=1` 时 E2E 通过）；`ruff check .` 通过。
- 真实后端截图（Playwright + 本地 uvicorn + 临时 SQLite，桌面 1440×1000 / 移动 390×844）：
  - `docs/screenshots/v123-overview.png` / `v123-overview-mobile.png`（风险预测行）
  - `docs/screenshots/v123-twin.png`（BIM 构件映射台账）
  - `docs/screenshots/v123-system.png` / `v123-system-mobile.png`（设备与通信健康诊断）
  - `docs/screenshots/v123-alerts.png`（告警闭环回归）
- 边界说明：本轮未实现真实 IFC 文件加载、GB/T 28181 国标视频接入与多项目数据隔离；继续保持 R-01（姿态权重 AGPL 阻塞）与 R-10（无 GPU 训练环境阻塞）。
