# 基坑哨兵 · 性能基准与并发压测报告（R-08）

> 生成时间：2026-12-30T10:14:42；环境：Linux-6.6.95.bck.4-rc6-amd64-x86_64-with-glibc2.35 / CPU 4 核 / Python 3.12.11  
> 工具：`python3 tools/benchmark.py`；结果 JSON 可复现，数字为单机本机实测，不代表生产集群容量规划。

## 1. 规则引擎（单进程同步）

- 迭代 5000 次，耗时 0.008 秒，**QPS 597993.3**。

## 2. `/api/frames` 并发压测（真实 uvicorn + SQLite）

| 指标 | 结果 |
|---|---|
| 并发数 | 50 |
| 请求数 | 150（错误 0） |
| 吞吐 | **453.96 req/s** |
| 延迟 mean / p50 / p95 / p99 / max | 99.06 / 96.44 / 168.37 / 196.47 / 218.26 ms |

## 3. `/api/dashboard` 读取延迟

| 指标 | 结果 |
|---|---|
| 并发数 | 10 |
| 请求数 | 50 |
| 吞吐 | 974.95 req/s |
| 延迟 mean / p50 / p95 / p99 / max | 9.3 / 8.41 / 16.4 / 22.85 / 22.85 ms |

## 4. 真实 PPE ONNX 单路推理

- 30 帧，总耗时 1.852 秒，**16.2 FPS**（61.73 ms/帧，单线程 CPU；640×640 stretch）。

## 5. 结论与优化建议

1. 规则引擎本机单次约 **1.7 微秒**（597993.3 QPS）；`/api/frames` 50 并发 p95 168.37 ms、吞吐 453.96 req/s；当前 SQLite WAL + 索引可承受单机演示/小规模试点并发，生产多实例部署应启用 R-12 状态外置并评估 PostgreSQL 镜像。
2. 单路真实 PPE ONNX 推理实测 **16.2 FPS**（61.73 ms/帧，CPU 640×640 stretch）；多路摄像头并发会争用 CPU，应按 `sample_every` 抽帧或使用 GPU/边缘推理，不把 CPU 推理压到每帧。
3. 本次未发现需要改动主链路的锁竞争/内存泄漏；压测使用临时数据库，结束后自动清理。

## 6. 复现命令

```bash
python3 tools/benchmark.py
python3 tools/benchmark.py --requests 200 --concurrency 50 --infer-frames 30
```
