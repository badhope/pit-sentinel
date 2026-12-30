# v1.26.0 计划全量收口：现场试点验收流水线、多项目深化与界面优化

## 1. R-23 现场试点数据接收与验收

```bash
python3 tools/pilot_acceptance.py --pilot-dir samples/pilot --out-dir docs
```

输入目录 `pilot.json`：

- `project`: `{id, name, code, location, owner}`
- `ifc_file`: IFC2X3/IFC4 STEP 文本，走 `parse_ifc_text` 解析并写入 IFC 构件台账
- `sensors_csv`: `timestamp,sensor_id,kind,value,unit,threshold,quality`（时间戳支持 Unix 秒或 ISO8601）
- `channels_file`: GB/T 28181 通道数组（20 位通道/设备编号、网关、UDP/TCP）
- `notes`: 数据来源与边界说明

产物：`FIELD_PILOT_REPORT.md`（检查项表 + 项目态势汇总 + 边界声明）与 `FIELD_PILOT_REPORT.json`。任一检查失败时退出码 1，并列出拒绝行/拒绝通道及原因，不静默吞数据。

样例 `samples/pilot/` 为合成演练包（11 个 IFC 实体 / 3 构件、12 条监测读数 / 4 测点、2 路通道），**不代表真实施工现场**；真实项目数据按同一目录结构替换即可复跑。正式检测/监测报告仍需有资质单位出具，本工具不替代。

## 2. 多项目深化

- `sensor_readings` 自动 `ALTER TABLE` 增加 `project_id`（默认 `default`），`/api/sensors/overview?project_id=` 按项目过滤。
- BIM 构件台账 `build_bim_ledger(..., project_id=...)` 按项目拼接监测点与未闭环告警；`/api/bim/components` 支持 `project_id`。
- 周期报告 `build_periodic_report(..., project_id=...)`、`/api/reports/periodic?project_id=` 按项目统计。
- 告警生成工单继承告警 `project_id`；风险预测、诊断、最新态势归属同步支持项目过滤。

## 3. 界面优化与截图验收

- 修复移动端顶栏（项目选择、后端状态、简洁视图、主题、夜间工况）在 390px 宽度下按钮被裁切：改为整体换行 + 顶栏右侧独立行，按钮缩小高度。
- 修复三维画质栏在移动端与场景标签重叠/裁切：窄屏改为左右通栏并可换行。
- 用 Playwright + 真实 FastAPI 后端（临时 SQLite，写入样例 IFC、项目、工单、国标通道）巡检 9 个视图（总览、三维现场、视频巡检、监测数据、告警闭环、安全图谱、系统中心、设备台账、原型说明）桌面 1440×900 与移动 390×844：0 pageerror、0 文档横向溢出；截图 `docs/screenshots/v126-desktop-*.png`、`v126-mobile-*.png`。

## 4. 验证

- 全量测试：173 passed / 1 skipped；ruff 通过；前端内联脚本 `node --check` 通过。
- 仍保留外部阻塞：R-01（无合规许可的姿态权重，不采用 AGPL 权重）、R-10（无 GPU 训练环境）；其余计划项完成。
