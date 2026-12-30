# v1.27.0 现实工程化 IV：IFC 构件绑定台账与历史数据保留清理

## R-24 IFC 构件绑定台账

- `bim_bindings` 表保存 `component_id → sensor_ids / camera_ids / risk_rules`；老库启动自动建表（迁移 `0007_v127_bim_bindings_retention`）。
- API：
  - `GET /api/bim/bindings` 列出全部绑定。
  - `PUT /api/bim/bindings/{component_id}` 绑定监测点、摄像头、风险规则；构件必须存在于当前 BIM 台账（真实 IFC 导入或配置台账），风险规则限定 `cross/intrusion/ramp/sensor/edge/ppe/surcharge/rain`，非法值返回 400。
  - `DELETE /api/bim/bindings/{component_id}` 解除绑定。
- `GET /api/bim/components` 将绑定叠加到当前构件后重新拼接：监测点实时读数、摄像头运行态、未闭环告警匹配与风险等级实时变化，并返回 `binding_updated_at`。

## R-25 历史数据保留清理

- `AlertStore.cleanup_retention(days_alerts=90, days_sensors=180, days_audit=365, days_evidence=90, dry_run=True)`：
  - 只清理已关闭且超过保留期的告警（活跃告警不删）；
  - 清理超期监测读数、审计日志、证据快照；
  - 删除已关闭告警后清理孤儿证据；`dry_run` 仅统计并给预估数量。
- API：`POST /api/admin/retention/cleanup`（`dry_run` 默认 true；真实执行写审计）。
- CLI：`python3 tools/retention_cleanup.py --db data/pitsentinel.db`（dry-run）；加 `--apply` 真正删除。

## 验证

- 新增 `tests/test_engineering_v127.py` 2 项：IFC 绑定生效/覆盖/校验/解绑；保留清理 dry-run 与 apply 对告警/监测/审计/证据的精确行为。
- 全量 175 passed / 1 skipped；ruff 通过。
