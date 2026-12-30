# MQTT 传感器接入说明（R-07）

## 启用方式

```bash
pip install -r requirements-mqtt.txt   # paho-mqtt>=2.0，可选依赖；未安装不影响其他功能
export PITSENTINEL_MQTT_URL=mqtt://broker.example:1883
export PITSENTINEL_MQTT_TOPIC=pitsentinel/sensors/+
# 可选：账号 / 客户端 ID / TLS
export PITSENTINEL_MQTT_USERNAME=sensor
export PITSENTINEL_MQTT_PASSWORD=******
export PITSENTINEL_MQTT_CLIENT_ID=pitsentinel-edge
```

未设置 `PITSENTINEL_MQTT_URL` 时不启用 MQTT，服务启动与演示默认完全不受影响。

## 消息格式

订阅主题收到 UTF-8 JSON，以下三种形式均可：

```json
{"sensor_id":"ZL-03","kind":"axial_force","value":3950,"unit":"kN","threshold":3800,"rate_1h_pct":8.2,"timestamp":1700000000}
```

```json
[{"sensor_id":"SW-02","kind":"groundwater_level","value":-4.2,"unit":"m"},{"sensor_id":"DB-04","kind":"settlement","value":25.1,"unit":"mm"}]
```

```json
{"readings":[{"sensor_id":"MS-01","kind":"anchor_force","value":512,"unit":"kN"}]}
```

- 字段校验使用 `pitsentinel.schemas.SensorReading`；缺 `timestamp` 自动补服务器当前时间；
- 校验通过后进入统一 `FrameIn` 入口（`camera_id=MQTT`，可用 `PITSENTINEL_MQTT_CAMERA_ID` 覆盖）：写传感器时序 + 规则引擎评估 + 告警/审计；
- 非法 JSON / 缺字段只累计 `parse_errors` 与 `last_error`，不中断 MQTT 线程；
- `GET /api/ready` 的 `checks.mqtt` 可查看 `enabled/started/connected/topic/messages_received/readings_received/parse_errors/last_error`，URL 中的账号密码会被脱敏；MQTT 未配置时 `ok=true`，配置但连接失败时 `ok=false`（不阻断演示启动，便于观测）。

## 代码与测试

- `pitsentinel/mqtt_ingest.py`：`parse_sensor_payload`、`MQTTIngestor`（延迟导入 paho-mqtt；`client_factory` 可注入 fake client）；
- `tests/test_mqtt_ingest.py`（6 项）：单条/数组/wrapper 解析、非法消息拒绝、URL 脱敏、fake client 连接订阅/消息回调/停止、`_apply_mqtt_readings` 进入统一帧入口生成 sensor 告警、无 URL 时不启用；
- 未使用真实 MQTT broker（环境无 broker）；生产部署前把 `PITSENTINEL_MQTT_URL` 指向现场 broker 并验证网络/TLS/账号权限即可。
