# 基坑哨兵 · 赛题 06 一键演示验收报告（R-04）

> 生成时间：2027-01-01T08:25:12；版本：**v1.39.0**；健康状态：ok  
> 由 `python3 tools/demo_acceptance.py` 真实启动临时 FastAPI 服务、调用 8 个演示场景、抓取证据并截图后自动生成。

## 1. 演示场景执行结果（8/8）

| 场景 | 规则 | 告警 ID | 标题 | 事件数 | 风险分 |
|---|---|---|---|---|---|
| cross | cross | A-D8D0F1273E | 机械交叉作业间距不足 | 1 | 73 |
| intrusion | intrusion | A-D24F144B7F | 人员进入机械旋转半径 | 1 | 73 |
| ramp | ramp | A-EA4FC510A5 | 坡道行驶状态异常 | 1 | 73 |
| sensor | cross/sensor | A-D8D0F1273E, A-31D65A3631 | 机械交叉作业间距不足；支撑轴力变化速率异常 | 2 | 98 |
| edge | edge | A-4D43C961D5 | 人员临边作业风险 | 1 | 73 |
| ppe | ppe | A-B64582728E, A-A35263C653 | 未佩戴安全帽（机械作业区）；未穿反光背心（机械作业区） | 2 | 73 |
| surcharge | sensor/surcharge | A-3745275A23, A-75E7A58E83 | 地表沉降异常；坑边堆载超限 + 地表沉降异常 | 2 | 98 |
| rain | sensor/rain | A-8DED61702C, A-3745275A23, A-84EC5649D4 | 地下水位变化异常；地表沉降异常；暴雨工况地下水位骤升 | 3 | 98 |

- 场景执行：**8/8** 全部返回；dashboard 版本 `1.39.0`，场景域 8 个，最新场景 `rain`。
- 告警台账：总数 **12** 条；dashboard stats：`{"pending": 9, "confirmed": 1, "in_progress": 1, "closed": 1, "active": 11, "total": 12, "domains": {"deep_pit": 12}}`。
- 证据包摘要：已检查 **12** 条告警；每条均返回 snapshots 与 timeline（见验收 JSON）。
- 片段摘要：**0** 个本地片段；本次未传 `--video`，片段为空；传 `--video /path.mp4` 可同时验证摄像头启停与片段录制。
- 自动测试收集数：**244** 项（`pytest --collect-only`，含可选 E2E）。

## 2. 截图

- `docs/screenshots/acceptance-overview.png`（741546 bytes）
- `docs/screenshots/acceptance-overview-mobile.png`（201732 bytes）

## 3. 验收结论与边界

1. 8 个场景均经真实 FastAPI + SQLite 持久化返回，dashboard/告警/证据包接口可读取；一键命令可复现。
2. 本报告是**演示闭环验收**，不是现场精度验收：场景输入为规则引擎合成数据；真实 PPE 精度见 `docs/PPE_EVALUATION_REPORT.md`，RTSP 长时验收见 `docs/RTSP_SOAK_REPORT.md`。
3. 复现：`python3 tools/demo_acceptance.py`；可选真实视频片段：`python3 tools/demo_acceptance.py --video /path/to/video.avi`（需本机 ONNX 权重）。
