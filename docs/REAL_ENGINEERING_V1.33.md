# v1.33.0 重构与清理：模块化、去旧代码、仓库卫生

## 本轮改动

| 领域 | 改动前 | 改动后 |
|---|---|---|
| 前端主站源码 | `prototype/index.html` 单文件 383KB，约 5750 行，CSS/JS/Three 模块全混在一起 | 拆为 `prototype/index.html`（684 行 HTML 外壳）+ `styles.css`（64KB）+ `app.js`（145KB）+ `twin.js`（100KB）；`tools/build_web.py` 支持 `@include` 展开、CI 可复现构建与 `--static-out` 独立发布产物 |
| FastAPI 鉴权 | 身份解析/项目角色/写权限判断全在 `app.py` | 抽到 `pitsentinel/access.py`（纯策略模块，支持全局角色 > 具体项目 claim > 通配 claim > 成员表） |
| Pydantic 模型 | 33 个请求体/响应模型散落 `app.py` | 统一迁到 `pitsentinel/api_models.py`，`app.py` 只做装配与兼容导入 |
| HSE 路由 | 人员/证书/培训/巡检/危险源/作业票/事故/提醒/监管导出全部堆在 `app.py` | 拆出 `pitsentinel/hse_api.py` 路由工厂，`app.py` 用 `include_router` 挂载 |
| 旧冗余代码 | `app.py` 约 3300 行；原型整段内联脚本导致任何编辑都要改巨型单文件 | `app.py` 降到约 2350 行（本轮净减 900+ 行）；前端单文件 383KB 外壳降到 30KB 左右，完整构建产物仍单文件可部署 |
| 鉴权与隔离 | 项目 claim 可绕过到全局写；部分按 ID 读取与列表未校验项目；评估检测接口未鉴权；审计列表未登录可读 | `access.py` 增加项目写路径白名单与 `ensure_project_access(need_write)` 二次校验；修复 wildcard claim 覆盖显式项目角色；告警/HSE/摄像头/BIM/证据归档/审计按项目隔离；评估检测挂写鉴权 |
| 仓库卫生 | 无卫生门禁 | 新增 `tests/test_repo_hygiene_v133.py`：校验模块化外壳可复现构建、静态发布产物无后端标记、git 不跟踪 db/onnx/缓存、架构文档覆盖核心模块 |
| 架构文档 | 无统一入口 | 新增 `docs/ARCHITECTURE.md`：分层图、模块职责、扩展约定（鉴权/项目隔离/不伪造边界/前端构建） |

## 边界与未变项

- 外部阻塞保持：R-01 合规姿态权重、R-10 GPU 训练、R-30 真实 RTSP/GB28181 现场联调、R-31 真实行为模型权重与现场评估、真实工地试点、监管平台凭证；不伪造完成。
- 兼容性：`app.py` 继续导出原模型/路由名，旧接口 URL 与前端调用不变；所有既有测试保持通过。

## 验证

- 新增 `tests/test_engineering_v133.py` 5 项鉴权与跨项目隔离回归，全量通过。

- `python3 -m pytest -q`：208 项，207 passed / 1 skipped。
- `PITSENTINEL_E2E=1 python3 -m pytest tests/test_e2e_playwright.py -q`：1 passed。
- `ruff check .`：通过。
- `node --check prototype/app.js`、`node --check prototype/twin.js`、`node --check web/hse.js`：通过。
- `python3 tools/build_web.py` 重新生成 `web/index.html`，与源码构建结果一致。
