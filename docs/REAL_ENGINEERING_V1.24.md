# v1.24.0 现实工程化 II：真实 IFC 解析导入与隐患工单闭环

## 1. 本版目标

把 v1.23 的两处“演示级占位”推进到可接入真实资料的形态：

- **R-19 真实 IFC 解析**：从 `configs/bim_components.json` 演示映射升级为可导入真实 IFC2X3/IFC4 STEP 文本，解析空间层级与主要工程构件并接入 BIM 台账。
- **R-20 隐患工单闭环**：告警不再止于“已销项”，可从告警一键生成工单，指派责任人、限期、记录处置说明并完成销项；仪表盘统计逾期工单。

## 2. 新增接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/bim/ifc/import` | 提交 `{filename, content}`（IFC STEP 文本，≤5MB），解析并替换当前 IFC 构件台账，写审计 |
| GET | `/api/bim/ifc/imports` | 查看最近导入历史与当前 IFC 构件数量 |
| DELETE | `/api/bim/ifc/imports` | 清空 IFC 台账，回退到配置演示台账 |
| GET | `/api/work-orders` | 工单列表，支持 `status` / `alert_id` / `project_id` / `limit`，返回统计 |
| POST | `/api/work-orders` | 手工创建工单（可绑定已有告警） |
| POST | `/api/work-orders/from-alert/{alert_id}` | 从告警生成工单；同一告警已有未关闭工单时幂等返回 |
| PATCH | `/api/work-orders/{id}` | 更新状态（`open`/`in_progress`/`closed`）、责任人、优先级、截止时间、备注 |

`GET /api/bim/components` 优先返回已导入的 IFC 构件（`source: "ifc"`），否则回退配置台账（`source: "config"`）；`GET /api/dashboard` 新增 `work_orders` 统计。

## 3. IFC 解析范围与边界

- 零额外依赖的内置 STEP 词法解析器，识别 `IFCPROJECT`、`IFCSITE`、`IFCBUILDING`、`IFCBUILDINGSTOREY`、`IFCSPACE` 空间层级，以及墙、板、梁、柱、桩、基础、支撑、钢筋、门、窗、屋盖、楼梯、坡道、栏杆等构件类别。
- 通过 `IFCRELCONTAINEDINSPATIALSTRUCTURE`、`IFCRELAGGREGATES`、`IFCRELFILLSELEMENT` 推断构件所属楼层与空间。
- **边界**：只读取 GlobalId、名称、类型与空间归属，不做三维几何重建、坐标变换、IfcOpenShell 全量属性集解析；IFC 构件暂不自动绑定监测点/摄像头，后续可在台账基础上加绑定配置。

## 4. 工单状态机

- `open`（待处置）→ `in_progress`（处置中）→ `closed`（已销项）；接口允许修正状态，但只接受三个合法值。
- 关闭时写入 `closed_at`，重新打开会清空 `closed_at`。
- 逾期：未关闭且 `due_at` 早于当前时间，统计在 `stats.overdue`。

## 5. 验证

- 新增 `tests/test_engineering_v124.py` 3 项：IFC 解析、IFC 导入/切换台账/清空、告警→工单→处置→销项全链路。
- 全量测试：165 passed / 1 skipped；ruff 通过；前端内联脚本 `node --check` 通过。
- 前端：三维现场页新增「导入 IFC」文件选择与「隐患工单闭环」面板，支持开始处置/标记销项。

## 6. 下一步候选

- R-21 多项目隔离：项目/租户维度贯穿告警、工单、台账与看板。
- R-22 国标视频 GB/T 28181 通道台账与网关配置（不在本机伪造信令联调）。
- R-23 现场试点：真实项目 IFC 文件、真实监测数据与真实摄像头接入验收。
