# v1.25.0 现实工程化 III：多项目隔离与 GB/T 28181 通道台账

## 1. 本版目标

- **R-21 多项目隔离**：新增项目台账（`projects`），告警与工单贯穿 `project_id`，支持按项目过滤告警/工单/仪表盘并汇总项目态势。
- **R-22 GB/T 28181 通道台账**：登记国标设备/通道编号、所属项目、SIP 网关地址端口、传输协议、启用状态与最近心跳；**只做台账与心跳登记，不实现 SIP 信令与媒体流网关**。

## 2. 项目台账接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/projects` | 项目列表 + 每个项目的告警/工单统计 `summaries` |
| POST | `/api/projects` | 新增或更新项目：`id`（字母/数字/-/_）、`name`、`code`、`location`、`owner`、`status`（active/paused/archived）、`meta` |
| DELETE | `/api/projects/{id}` | 删除项目（默认项目 `default` 不可删） |
| GET | `/api/alerts?project_id=` | 按项目过滤告警，`stats` 返回该项目统计 |
| GET | `/api/dashboard?project_id=` | 按项目返回告警、统计、风险预测、工单统计、`projects` 与 `active_project` |
| POST | `/api/demo/run/{scenario}?project_id=` | 把演示场景写入指定项目的告警台账 |
| POST | `/api/frames` | `FrameIn` 新增可选 `project_id`（默认 `default`），告警去重按项目隔离 |

- 老库在启动时通过 `PRAGMA table_info(alerts)` 自动 `ALTER TABLE alerts ADD COLUMN project_id`，历史数据归入 `default`，不丢数据。
- 工单：创建时校验 `project_id` 存在；`GET /api/work-orders?project_id=` 过滤。

## 3. GB/T 28181 通道台账接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/gb28181/channels?project_id=` | 通道列表；响应明确 `signaling: "registry_only"` |
| POST | `/api/gb28181/channels` | 新增/更新通道：`channel_id`、`device_id` 必须为 20 位数字，`parent_id` 可空或 20 位数字；`gateway_host`、`gateway_port`、`transport`（UDP/TCP）、`enabled` |
| POST | `/api/gb28181/channels/{id}/heartbeat` | 网关/设备心跳回写 `last_heartbeat` |
| DELETE | `/api/gb28181/channels/{id}` | 删除通道 |

## 4. 验证与边界

- 新增 `tests/test_engineering_v125.py` 2 项；全量 **167 passed / 1 skipped**，ruff 通过，前端内联脚本 `node --check` 通过。
- 前端：三维现场页新增「项目台账与国标视频通道」面板，展示项目告警/工单汇总与通道心跳状态。
- 边界：项目隔离只覆盖告警、工单、仪表盘与 GB 通道台账；监测时序 `sensor_readings`、摄像头运行态、证据包尚未强制按项目分区；R-23 现场试点仍需真实项目 IFC、真实监测数据与摄像头联调，不伪造。
