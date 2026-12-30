# 基坑哨兵 · RTSP 真实流长时运行与断流重连验收报告（R-03）

> 版本：v1.20.0（2026-12-30）  
> 环境：Linux 云主机；MediaMTX v1.9.3 本地 RTSP 服务（`rtsp://127.0.0.1:8554/live`）；ffmpeg 4.4.2 循环推送 `pit_ppe_demo.avi`（H.264 / 12 fps / TCP）；FastAPI uvicorn 本地进程；CC-BY-4.0 `models/ppe_construction_yolov8n.onnx`（stretch，`PITSENTINEL_DET_CONF=0.45`，`sample_every=2`）；`PITSENTINEL_RTSP_RECONNECT_ATTEMPTS=8`、`PITSENTINEL_RTSP_RECONNECT_DELAY_S=1.5`。

## 1. 长跑结果（真实挂机 30 分钟）

| 指标 | 结果 |
|---|---|
| 持续时长 | **1800.9 秒（约 30.0 分钟）** |
| 采样点数 | 179（每 10 秒） |
| 累计处理帧数 | **8841 帧** |
| 平均处理帧率 | **4.991 fps**（采样间隔 2 → 原始流约 10 fps） |
| 帧率范围 | 4.198–5.099 fps（最低点出现在断流重连刚恢复的采样窗） |
| 计划断流次数 | 2 次（605s、1210s 各 1 次，停止 ffmpeg 推流 5 秒后恢复） |
| 重连尝试计数 | 长跑结束前累计 **8 次**（两次断流各 4 次尝试后恢复连接，期间 camera 保持 running=true） |
| 长跑结束时状态 | running = **true** |
| 进程 RSS | 启动 166.7 MB（摄像头未启动）→ 稳态约 333–337 MB → 结束 **337.2 MB**，峰值 368.6 MB（重连瞬间） |
| 线程数 | 启动 16 → 稳态 **30**，峰值 30 |
| 快照检查 | 13/14 次返回 200 JPEG；唯一 404 出现在 t=0（摄像头任务尚未启动时脚本先探测快照，属时序原因；摄像头启动后快照持续 200） |
| 本地片段 | `/api/cameras/CAM-RTSP/clips` 返回 count=0（持续流未触发违规事件，按设计不写片段；无文件增长/泄漏） |

**断流恢复观察**：两次断流后 `/api/cameras` 均显示 `running=true`，`reconnects` 从 0 → 4 → 8，帧数继续增长，帧率恢复至约 5.0 fps；没有进程崩溃或任务退出。长跑脚本结束终止 ffmpeg 推流后，摄像头按配置继续重连 8 次后正常停止（`reconnects` 累计 16，`running=false`），说明断流退出路径符合幂等预期。

## 2. 长跑期间修复的真实缺陷

- **发现**：原 `_process_loop` 在 RTSP `connect()` 首次重连失败时会直接 `break`，实际只尝试 1 次，配置的 `PITSENTINEL_RTSP_RECONNECT_ATTEMPTS` 没有按次数生效；第一次 30 分钟试跑在第 1 次断流后停止，暴露了该 bug。
- **修复**：重连改为 `while` 循环，失败后继续下一轮直到用尽 attempts；新增 `CameraEntry.reconnects` 累计尝试次数，并在 `/api/cameras` 暴露 `reconnects` 字段；新增测试 `test_rtsp_reconnect_retries_after_failed_connect`（首次 connect 失败、第二次成功恢复）。
- **验证**：修复后重新完成完整 30 分钟挂机；两次断流各 4 次尝试恢复，符合修复目标。

## 3. 长跑后接口烟测

| 接口 | 结果 |
|---|---|
| `GET /api/cameras/CAM-RTSP/snapshot` | **200**，JPEG（`\xff\xd8` 开头，113,899 bytes） |
| `GET /api/cameras/CAM-RTSP/stream` | **200**，`multipart/x-mixed-replace; boundary=frame`，读取 20,000 bytes 含 JPEG 帧 |
| `GET /api/cameras/CAM-RTSP/clips` | **200**，`count=0`（无违规事件） |
| `WS /api/cameras/CAM-RTSP/counts/ws` | 连接成功并收到 counts 消息（detections/persons/machinery/hardhats/vests/events 等键） |

## 4. 复现方式

```bash
# 1) 启动本地 RTSP 服务（MediaMTX v1.9.3，监听 8554）
cd /tmp/mediamtx && ./mediamtx &
# 2) ffmpeg 循环推流
ffmpeg -re -stream_loop -1 -i /path/pit_ppe_demo.avi -an -c:v libx264 -preset ultrafast -tune zerolatency \
  -pix_fmt yuv420p -g 12 -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/live
# 3) 启动后端并设置 PPE 模型与重连参数后：
curl -X POST http://127.0.0.1:8790/api/cameras/start -H 'Content-Type: application/json' \
  -d '{"camera_id":"CAM-RTSP","source_type":"rtsp","source_uri":"rtsp://127.0.0.1:8554/live","sample_every":2}'
# 4) 30 分钟挂机中在第 10/20 分钟各停止 ffmpeg 5 秒后重启，轮询 /api/cameras 与 /api/metrics
```

## 5. 结论与边界

1. 本地真实 RTSP 流 30 分钟稳定运行，断流 2 次均可自动恢复；RSS/线程数在稳态无持续增长，重连瞬间有约 30 MB 瞬时分配后回落。
2. **边界**：测试源为本地 MediaMTX + ffmpeg 推流（非工地现场 NVR/RTSP 摄像头），单路 640×480 演示视频循环；30 分钟不能替代 24 小时/7 天现场 soak，现场部署前仍需在真实网络与摄像头设备上复测。
3. 未吸收 Frigate 的 NVR/FFmpeg/PTZ 子系统，仍按 `docs/CAPABILITY_MATRIX.md` 边界执行。
