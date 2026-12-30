# 多 worker 状态外置说明（R-12）

## 问题与方案

默认单进程模式使用进程内 `LATEST` / `STATE_VERSION`（`PITSENTINEL_STATE_BACKEND=memory`），行为与之前完全一致。多 uvicorn worker 时需要共享最新帧状态与 SSE 版本号，才能让任意 worker 的 `/api/state`、`/api/dashboard`、`/api/events` 看到同一态势。

新增 `pitsentinel/state_backend.py`：

| 后端 | 配置 | 说明 |
|---|---|---|
| `memory`（默认） | 不配置 | 进程内变量，零依赖，保持所有既有测试/演示行为 |
| `sqlite` | `PITSENTINEL_STATE_BACKEND=sqlite` | 在现有 SQLite 数据库中建 `runtime_state` 表（key/value/updated_at），`BEGIN IMMEDIATE` 原子递增版本号；多 worker 共享同一 DB 文件即可，无需新增服务 |
| `redis`（可选） | `PITSENTINEL_STATE_BACKEND=redis` + `PITSENTINEL_REDIS_URL=redis://...` | 延迟导入 `redis`（需 `pip install redis`），适合多机/生产多实例；未安装不影响 memory/sqlite 启动 |

- `/api/ready` 的 `checks.state_backend` 返回当前后端 kind 与共享版本号；
- 状态写入点：`/api/frames`、摄像头结果入库、`/api/demo/run/*`、`/api/demo/seed|reset` 统一走 `_set_latest/_bump_state`；
- 读取点：`/api/state`、`/api/dashboard`、`/api/events`（SSE 轮询共享版本号）。

## 双实例实测（v1.22.0）

同一临时 SQLite 文件 `PITSENTINEL_STATE_BACKEND=sqlite` 启动两个 uvicorn 实例（端口 8795 / 8796）：

1. `POST :8795/api/demo/run/rain` → worker A 返回 scenario=rain、risk=98；
2. `GET :8796/api/state` → worker B 返回 `camera_id=CAM-01, scenario=rain, risk=98`（跨 worker 读到 A 写入的最新态）；
3. `POST :8796/api/demo/run/cross` → `GET :8795/api/state` 返回 `scenario=cross, risk=73`（反向共享）；
4. 两个实例 `GET /api/ready` 的 `checks.state_backend` 均为 `{"kind":"sqlite","version":2}`。

单元测试 `tests/test_state_backend.py`（3 项）覆盖：memory 基础读写/版本、双 SqliteStateBackend 实例共享 latest/版本/清空、选择器与非法后端报错。

## 用法

```bash
# 默认保持单进程
python3 -m uvicorn app:app --host 0.0.0.0 --port 8000

# 多 worker（同一 DB 文件）
export PITSENTINEL_STATE_BACKEND=sqlite
export PITSENTINEL_DB=/var/lib/pitsentinel/pitsentinel.db
python3 -m uvicorn app:app --host 0.0.0.0 --port 8000 --workers 2

# 多机/Redis（需 pip install redis）
export PITSENTINEL_STATE_BACKEND=redis
export PITSENTINEL_REDIS_URL=redis://127.0.0.1:6379/0
```

**边界**：摄像头实时帧缓存、Agent 运行中 SSE 连接、内存中的 `STATE_BACKEND` 连接对象仍属于单 worker 本地资源；跨 worker 共享的是最新帧状态与版本号，摄像头任务应由单实例独占或按 camera_id 分片；Redis 后端未在真实 Redis 服务上实测（本机无 Redis），代码路径已提供，使用前需在目标环境联调。
