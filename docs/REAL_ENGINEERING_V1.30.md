# v1.30.0：人员证书培训（R-27）、HSE 闭环（R-28）、浙江 RSK 映射（R-29）与提醒/审计（R-32 部分）

## R-27 人员 / 证书 / 培训
- 表：`personnel`、`certificates`、`training_records`；人员仅保存证件后四位，不存完整身份证、不做虚构人脸考勤。
- API：`GET/POST/PATCH /api/personnel`，`GET/POST/DELETE /api/personnel/{id}/certificates`、`/api/certificates/expiring?days=&project_id=`，`GET/POST /api/personnel/{id}/training`。
- 证书状态按 `expires_at` 动态返回 `valid/expiring/expired`；人员列表带 `cert_worst`；`GET /api/personnel` 返回人员/证书汇总。

## R-28 HSE 核心闭环
- 巡检：`POST /api/inspections`（模板编号、逐项 criterion/result/action_taken/severity、签名、findings_count 自动统计），`GET /api/inspections`、`GET /api/inspections/{id}`。
- 危险源：`POST/GET/PATCH /api/hazards`，5×5 矩阵自动计算 `risk_score = likelihood × severity` 与 `risk_level`（≥15 high、≥8 medium、否则 low），支持 open/controlled/closed。
- 作业票：`POST/GET /api/work-permits`、`POST /api/work-permits/{id}/decision`（approve/reject/revoke），类型限 hot_work/confined_space/height/lifting/excavation/electrical，校验有效期。
- 事故：`POST/GET/PATCH /api/incidents`，级别 near_miss/minor/major/fatal，时间线 JSON 数组、根因与纠正措施。
- CAPA：工单新增 `source_type/source_id/evidence_before/evidence_after`；`POST /api/work-orders/{id}/verify` 必须填写复核人，记录复核时间与整改后证据引用后关闭。
- 边界：证据字段是路径/编号引用文本，不含文件上传与图像审核；当前无独立前端页面（API 管理）。

## R-29 浙江“智安工兵”RSK 编码
- `pitsentinel/regulatory.py` 内置 RSK-001 ~ RSK-018 共 18 类名称。
- 只映射语义明确项：`ppe → RSK-005`、`surcharge → RSK-012`、`edge → RSK-013（基础/土方）或 RSK-018（主体）`；其余工程规则不乱映射。
- `GET /api/regulatory/codes`、`GET /api/regulatory/export?project_id=&format=json|csv`；每条记录 `submission_status` 恒为 `not_submitted`，不伪造已上报。

## R-32 部分完成
- `audit_log.project_id` 自动迁移；新接口写入携带项目，`/api/audit?project_id=` 过滤。
- `GET /api/reminders?project_id=&days=30` 聚合：到期/已过期证书、逾期未关闭工单、即将到期已批准作业票。
- 仍未完成：对象存储 key 按项目前缀、主动 Webhook/站内到期提醒推送、保留策略按项目可配（保持 `[~]`）。

## 验证
- 新增 `tests/test_engineering_v130.py` 3 项；全量 187 passed / 1 skipped；ruff 通过。
- 仍未完成：R-30 真实 RTSP/GB28181 现场联调（`[~]`）、R-31 抽烟/明火/临时用电模型（`[ ]`，需合规权重与实测）。
