# 基坑哨兵 v1.28.0 细看审计：内部缺陷修复与外部对标缺口

> 结论先说：**之前的“计划项全量收口”只代表内部 ROADMAP 的条目勾完，不等于产品已经完整、没有错误。**
> 本轮按“代码细读 + 真实界面复现 + 外部项目/标准对标”重查，确认并修复 10 类内部缺陷；同时明确列出与外部 HMI/HSE/智慧工地产品相比仍缺的功能，全部写回 ROADMAP，不再用“已完成”掩盖缺口。

## 一、本轮查出并修复的真实错误（v1.28.0）

| # | 问题（修复前） | 影响 | 修复 |
|---|---|---|---|
| 1 | `bim_bindings` 主键只有 `component_id`，IFC 已按项目隔离但绑定没有 | 同一构件 GlobalId 在两个项目互相覆盖；`PUT /api/bim/bindings` 只校验默认项目台账，项目 B 根本无法绑定 | 绑定表改为 `(component_id, project_id)` 复合主键并自动迁移旧表；台账/绑定/删除全部按 `project_id`；补 `tests/test_audit_v128.py` |
| 2 | 最新帧 `LATEST` 是全局单值（state_backend 也只有 `latest` 一个 key） | 多项目下后写入的项目会覆盖前一个项目的最新帧，SSE/看板出现项目错配或最新帧丢失 | `Memory/Sqlite/Redis` 状态后端支持 `project_id` 维度 key；app 按项目读写；新增每项目最新帧测试与 SSE `?project_id=` 校验 |
| 3 | `POST /api/demo/reset` / `seed` 调用全局 `store.clear()` | 点击“恢复初始态势”会清空**所有项目**的告警/监测/证据，并留下孤儿工单 | `store.clear(project_id)` 按项目清理；演示 seed/reset 接受 `project_id` 且只影响该项目；前端 `API.reset()` 带当前项目；补回归测试 |
| 4 | `DELETE /api/projects/{id}` 直接删项目，不检查关联数据 | 告警/工单/监测/GB 通道仍引用已删除项目，统计与界面出现幽灵数据 | 有 `alerts/work_orders/sensor_readings/gb28181_channels/ifc_components` 时返回 400 并列出数量；空项目可删；更新测试 |
| 5 | 工单 `PATCH` 无法把 `due_at` 清空（`v is not None` 跳过） | 责任人无法取消错误的截止时间 | 允许 `due_at: null` 清空并加测试 |
| 6 | `GET /api/alerts/export.csv` 不支持 `project_id`；前端“导出当前台账”在 API 模式下实际下载本地 JSON | 项目隔离下会导出全部项目；导出格式与后端 CSV 不一致 | CSV 接口支持 `project_id`/status/domain 过滤；API 模式前端改为下载后端 UTF-8 BOM CSV；补测试 |
| 7 | API 模式下传感器为空时回退到内置演示数值；`applyRemoteDashboard` 硬编码改 `state.sensors` | 空项目/未接入测点显示 3420 kN、-4.82 m 等假数据，违背真实性 | API 模式无数据即显示“未接入/暂无监测读数”，移除硬编码赋值；空项目实测风险 0/100、`暂无实时数据`、测点卡为空 |
| 8 | 前端上传 IFC 时 payload 未带 `project_id`；`PROJECTUI` 不刷新 | 切换项目后导入 IFC 实际覆盖 `default` 项目 | payload 带入 `state.activeProject`；切换项目时强制刷新 BIM/工单/项目面板 |
| 9 | API 模式下当前项目无最新帧/告警时，`currentRiskInfo()` 回退本地 `riskMap` 默认值 76 分 | 空项目总览仍显示“76 高风险/坡道车辆异常”，与 0 条告警矛盾 | 真实后端模式无 `remoteRisk` 时返回 0 分、`暂无实时数据`；截图见 `docs/screenshots/v128-desktop-empty-project.png`、`v128-mobile-empty-project.png` |
| 10 | 保留清理 dry-run 的 `orphan_evidence` 未计入本次将删除的已关闭告警所带证据 | dry-run 预估偏小，误导运维 | 预估改为“现有孤儿 + 本次将暴露的孤儿证据” |

另外确认：`/api/events` 之前是全局 SSE，现已核对带 `project_id`；所有写接口均核对 `require_write_auth` / `require_permission`（仅 `/api/evaluation/detections` 为纯计算无落库，可后续加限流）。

## 二、跟外部项目/标准对比：我们到底缺什么

| 对标对象 | 对方有、我们目前没有/不够 | 差距级别 |
|---|---|---|
| **YFConstruction（开源智慧工地，Java 微服务+UniApp）** | 实名制/考勤、视频监控多模型（安全帽/反光背心/抽烟等）、按钮级权限、移动端小程序/H5/APP、Redis 队列高可用 | 高：我们没有人员台账/考勤/证书，没有抽烟/明火等模型，RBAC 只到全局角色不到项目成员，缺小程序/APP |
| **BeaconHS（开源工业施工 HSE 平台，AGPL）** | 巡检标准库/逐项不符合项/签名、危险源评估与风险矩阵、事故调查（5-why/时间线）、CAPA 整改验证与老化报表、培训/证书到期、许可证/作业票、多租户 PostgreSQL RLS | 高：我们只有“告警→工单→销项”的简化闭环；没有巡检表、危险源评估、事故调查、作业票、培训证书，也没有项目级 RLS |
| **浙江省“智安工兵”数据接入导则** | 统一 18 类隐患编码（RSK-001~018：围挡缺失、未戴安全帽、堆载、临边防护基础/主体阶段、电焊/脚手架不规范、抽烟等）+ 标准上报接口 | 中高：我们的 R1–R8 自建规则名未映射监管编码，无法直接对接监管平台；缺 RSK-006 电焊、RSK-009 圆盘锯、RSK-010 管线拖地、RSK-011 吸烟等 |
| **DB34/T 5175—2025《智慧工地建设标准》** | 未戴安全帽/反光背心/抽烟/明火、临时用电过载/漏电/线缆断开、周界入侵、洞口临边监测、重大隐患治理归档、三级安全教育拍照/视频取证 | 中高：视频只覆盖安全帽/反光背心/临边/堆载等；无临时用电、周界、明火、安全教育档案 |
| **DBJ04/T 528—2026 / T/GDCSDA 6—2025** | 安全员委派与证书到期预警、专项施工方案交底、安全检查、危大工程管理、危险作业管理、安全资料归档 | 中：缺安全员/证书/交底/危大工程台账，这些是项目级落地刚需 |
| **ThingsBoard / OpenRemote** | 设备档案/Provisioning、规则链、告警/仪表盘、设备上下行控制 | 中：我们 MQTT 仅单向上报，GB28181 只有台账无 SIP/媒体网关，摄像头配置无 `project_id` 归属，缺设备生命周期与下行控制 |
| **IfcOpenShell** | 完整 IFC schema、几何引擎、属性集/BCF/IDS | 中：我们的内置解析器只读空间层级与构件名称/类，不做几何、属性集、构件关系完整性，只适合台账级接入 |
| **Frigate** | 多进程、NVR/录像/PTZ/硬件加速 | 范围外：明确不吸收；但我们的 RTSP 真实长稳仍只做过本地文件/一次 30 分钟合成流验证，不能宣称等同生产 NVR |

## 三、内部仍未完全做透的点（不回避）

1. **摄像头/视频链路的项目归属仍缺**：`cameras` 表无 `project_id`，`CameraStartPayload` 无项目；多项目时摄像头仍全局共享，`api/cameras` 不按项目过滤，这是 R-21 多项目隔离尚未覆盖的最后一块主链路。
2. **RBAC 不是多租户**：只有 admin/operator/viewer 全局角色，没有“项目 A 管理员只能看项目 A”的成员关系；OIDC/JWT 也没有项目 claim 校验。
3. **告警/工单与通知未闭环**：工单创建/逾期没有站内通知或邮件/Webhook；告警转工单后没有整改前后对比照片、复核人二次确认；CSV/JSON 证据归档与对象存储有基础但未强制按项目分区。
4. **前端仍是单文件 5500+ 行**：交互测试只有默认跳过的手工 Playwright E2E；CI 的 E2E 不是阻断门禁；API 模式个别区域仍带演示文案/占位图，必须标明“演示底图”而不是现场截图。
5. **数据真实性边界**：PPE 评估来自合成扩增数据（F1 0.9956 不代表现场）；风险预测是加权 logistic 不是训练模型；IFC 只做元数据解析；GB28181 只有台账；这些边界必须在对外演示/申报材料中主动说明，不能写成“已实现”。
6. **文档口径漂移**：CAPABILITY_MATRIX 之前仍写 v1.26.0 / 158 项测试，与代码不一致；本轮同步为 v1.28.0 / 182 passed。

## 四、优先级建议（已写入 ROADMAP 十三节，不再口头挂账）

- **P0（先做才有项目级可信度）**：R-26 项目成员权限/多租户；R-30 摄像头按项目归属 + GB28181 台账绑定到真实网关前不做虚假联调；R-27 人员/证书/培训与安全员台账。
- **P1（跟开源 HSE/智慧工地对齐）**：R-28 巡检/危大工程/作业票/整改复核（对标 BeaconHS）；R-29 浙江 18 类隐患编码映射与标准上报；R-31 抽烟/明火/临时用电等模型扩展。
- **P2（工程化）**：R-32 证据/审计按项目分区、到期提醒与 SLA；真实 RTSP/GB28181 现场联调；前端模块化与 E2E 门禁。

外部参考链接：YFConstruction <https://github.com/yingfengxinxi/yfconstruction>；BeaconHS <https://github.com/braedonsaunders/beaconhs/>；浙江智安工兵接入导则（浙江省住建厅公开 PDF）；DB34/T 5175—2025（安徽省住建厅）；DBJ04/T 528—2026（山西省住建厅）。
