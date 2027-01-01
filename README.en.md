<p align="center">
  <img src="docs/assets/brand/banner.svg" alt="Pit Sentinel — Safety intelligence for deep excavation sites" width="100%">
</p>

<p align="center">
  <b>Video, sensors, rules, alerts and response for deep excavation sites — in one demo-ready, explainable safety agent.</b>
</p>

<p align="center">
  <a href="README.md">简体中文</a> · English · <a href="README.ja.md">日本語</a> · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <a href="CHANGELOG.md"><img alt="Version" src="https://img.shields.io/badge/version-v1.40.0-e8590c?style=flat-square"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache--2.0-17a398?style=flat-square"></a>
  <a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/badge/Python-3.12-142a36?style=flat-square"></a>
  <a href="https://fastapi.tiangolo.com/"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-SQLite%20%2F%20PG%20mirror-17a398?style=flat-square"></a>
  <a href="https://onnxruntime.ai/"><img alt="ONNX Runtime" src="https://img.shields.io/badge/ONNX-4%20real%20models-e8590c?style=flat-square"></a>
  <a href="https://threejs.org/"><img alt="three.js" src="https://img.shields.io/badge/three.js-r160%20%2B%20physics-d99a24?style=flat-square"></a>
</p>

## Watch the 15-second demo

<p align="center">
  <img src="docs/assets/brand/demo.gif" alt="Pit Sentinel motion demo: overview → 3D site → alert workflow → sensor monitoring" width="92%">
</p>
<p align="center"><sub><b>Overview → 3D site (drag to orbit) → alert workflow → sensor monitoring</b> · real local FastAPI + temporary SQLite + 8 seeded demo scenarios; synthetic demo data, not a real construction site recording.</sub></p>

> Want to click around? Run `python3 tools/demo_acceptance.py` — one command boots the real backend, runs 8 demo scenarios, inspects evidence bundles and writes desktop/mobile screenshots plus an acceptance report.

## What is Pit Sentinel?

**Pit Sentinel** is a complete, runnable system for deep excavation site safety (Challenge 06): **frontend + FastAPI backend + deterministic rule engine + real ONNX vision models + 3D digital twin + HSE / Agent workflow**. It is not a static mockup and not a chat-only demo.

- **8 excavation safety rules (R1–R8)**: machinery crossing, worker in swing radius, ramp anomalies, sensor fusion, edge-protection, PPE violations, surcharge + settlement fusion, rainstorm water-level surge.
- **Real vision models via ONNX Runtime (no torch at runtime)**: person/machinery detection, multi-class PPE assignment and smoothing, RTMPose skeleton, fire/smoke classifier, smoking detector; file/RTSP/MJPEG cameras and evidence clips.
- **3D digital twin**: three.js + PBR/HDRI + cannon-es rigid-body physics, 8 construction domains, first-person walk/fly, R5 fence-gap / R6 hidden PPE / R7 warning rings / R8 rain linked to risk.
- **From alert to closure**: EventGate consecutive-frame confirmation + cooldown, field-level diff, evidence snapshots/clips, work-order CAPA, HSE personnel/certificates/inspections/hazards/permits/incidents, Agent tasks/approvals/SSE, safety knowledge graph.
- **Production-minded plumbing**: RBAC/JWT/OIDC, multi-project isolation, API tokens, audit log, versioned thresholds with rollback, object storage, PostgreSQL mirror, Prometheus/OTel, MQTT sensor ingest, GB/T 28181 local signaling.

## Screenshots

| Night overview | 3D digital twin (night PBR) |
|---|---|
| ![Overview](docs/screenshots/overview-dark.png) | ![3D twin](docs/screenshots/twin-night.png) |

| RTMPose skeleton + PPE assignment | Fire/smoke behavior recognition |
|---|---|
| ![Pose](docs/screenshots/live-pose-demo.png) | ![Fire](docs/screenshots/live-fire-behavior-demo.png) |

| Live camera MJPEG + evidence clips | Sensor monitoring |
|---|---|
| ![Cameras](docs/screenshots/live-cameras-clips.png) | ![Sensors](docs/screenshots/sensors-monitoring.png) |

| Safety knowledge graph | One-command demo acceptance (8/8 scenarios) |
|---|---|
| ![Graph](docs/screenshots/safety-graph.png) | ![Acceptance](docs/screenshots/acceptance-overview.png) |

| HSE regulatory submission (real backend) | Regulatory submission on mobile |
|---|---|
| ![HSE regulatory](docs/screenshots/v140-hse-regulatory.png) | ![Regulatory mobile](docs/screenshots/v140-hse-regulatory-mobile.png) |

## Run in 30 seconds

```bash
git clone https://github.com/badhope/pit-sentinel.git
cd pit-sentinel
python3 -m pip install -r requirements.txt
python3 -m uvicorn app:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000
```

One-command acceptance (real temporary FastAPI + SQLite + 8 scenarios + Playwright screenshots; requires Playwright Chromium):

```bash
python3 tools/demo_acceptance.py
```

Optional model downloads (weights are not committed or bundled; see [`models/README.md`](models/README.md) for licenses):

```bash
bash models/download_model.sh           # YOLOX-S, Apache-2.0
bash models/download_excavator_model.sh # RF-DETR nano excavator, Apache-2.0
bash models/download_ppe_model.sh       # multi-class PPE YOLOv8n, CC-BY-4.0
bash models/download_pose_model.sh      # RTMPose Body7 + YOLOX-M HumanArt, Apache-2.0
bash models/download_behavior_model.sh  # Fire-Detection-Engine, Apache-2.0
```

## Quality & honest boundaries

| Item | Current result |
|---|---|
| Automated tests | **253 collected: 251 passed / 2 skipped** (optional E2E + missing-rfdetr branch when rfdetr is installed) |
| Static & security gates | mypy 74 files 0 errors; ruff passes; bandit medium/high 0; compileall / node --check / build_web pass |
| Real backend acceptance | 8/8 demo scenarios, 12 alerts, evidence bundles readable; `docs/ACCEPTANCE_REPORT.md` |
| PPE evaluation | Public real construction-site set (Roboflow `constructionsite/ppe-fruwx`, MIT, 368-image test split): pooled F1 0.6504 / mAP@50 0.3975; `no_helmet` AP@50 only 0.0043. Synthetic F1 0.9956 is not field evidence; see `docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md` |
| Pose | 3-person skeleton + PPE assignment verified on one public real photo; no multi-condition field accuracy study yet |
| Fire/smoke | Public fire set (800 images): 2×2 tiling + whole-frame max (`tile_grid=2`, `include_whole_frame=true`) gives flame recall 0.894 at threshold 0.45 with 4/55 normal false positives; **smoke recall is only 3/415 (0.007, effectively unusable)**; indoor public set, not a construction site; see `docs/FIRE_SMOKE_PUBLIC_EVAL.md` |
| Smoking | Single public image verified at 0.8074; no site evaluation |
| RF-DETR | CPU 1-epoch / 3-image smoke training and ONNX export (top confidence 0.216); **GPU production training and real annotated dataset not done** |
| Field integration | Local MediaMTX + ffmpeg 30-minute RTSP soak passed; optional SIP Digest (401 challenge + MD5 verification) added to the local GB/T 28181 loopback; on-site NVR / GB/T 28181 devices / real site data remain external prerequisites |
| Regulatory submission | Configurable `PITSENTINEL_REGULATORY_ENDPOINT` adapter: preview sends nothing; only a 2xx response records `submitted` with a stored receipt/history; otherwise stays `not_configured`; HSE console adds a Regulatory Submission tab; Zhejiang platform account/API spec/credentials remain external |

See [`docs/V1.40-EVAL-REGULATORY-PLAN.md`](docs/V1.40-EVAL-REGULATORY-PLAN.md), [`docs/V1.38-CLOSEOUT-PLAN.md`](docs/V1.38-CLOSEOUT-PLAN.md) and [`docs/ROADMAP.md`](docs/ROADMAP.md) for full boundaries.

## Capabilities at a glance

| Area | What you get |
|---|---|
| Overview / projects | Composite risk score, open alerts, 3D observability core, video insight, rule reasoning, Agent advice, project switcher |
| 3D site | 8 construction domains, PBR/HDRI, rigid-body physics, first-person walk/fly, BIM ledger, rain/warning rings/fence gap |
| Video inspection | File/RTSP/camera start-stop, MJPEG streaming, WebSocket counts, PPE/pose/behavior overlays, evidence clips |
| Alerts / HSE | Alert list/detail/evidence/CSV, work-order CAPA, personnel/certificates/inspections/hazards/permits/incidents, Zhejiang RSK export |
| Sensors | Settlement / axial force / water level / strut force curves, anomaly rules, MQTT ingest, history & retention |
| Graph / assets | Safety knowledge graph, asset heartbeat ledger, offline alerts |
| System / platform | RBAC/OIDC, API tokens, Agent tasks/approvals/SSE, audit, threshold rollback, diagnostics, metrics, object storage, PG mirror |
| Acceptance tools | `tools/demo_acceptance.py`, `tools/pilot_acceptance.py`, `tools/benchmark.py`, `tools/eval_ppe_dataset.py`, `tools/eval_public_ppe.py`, `tools/eval_fire_smoke.py`, `tools/rfdetr_ppe_pipeline.py` |

## Architecture

```text
prototype/ + web/                zero-build frontend (overview / 3D / video / alerts / sensors / HSE)
app.py                           FastAPI assembly, lifespan, demo & live-frame entrypoints
pitsentinel/
├── engine.py zones.py temporal.py ppe.py pose.py behaviors.py   rules / tracking / pose / behaviors
├── detector.py tracker.py metrics.py evaluation.py              ONNX detectors / evaluation
├── camera_manager.py edge_pipeline.py clips.py rtsp.py          cameras / edge pipeline / evidence
├── store.py auth.py access.py alert_api.py agent_api.py ...     ledger / auth / router factories
├── forecast.py reports.py graph.py regulatory.py hse_api.py     prediction / reports / graph / HSE
└── agent/                                                       Agent orchestration / RAG / MCP
docs/                            acceptance, architecture, capability matrix, plans, audits
models/ + tools/                 model download scripts and training/acceptance tools (weights excluded)
```

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Documentation

- [Changelog](CHANGELOG.md) · [Architecture](docs/ARCHITECTURE.md) · [Capability matrix](docs/CAPABILITY_MATRIX.md)
- [Roadmap & external boundaries](docs/ROADMAP.md) · [v1.40 evaluation & regulatory plan](docs/V1.40-EVAL-REGULATORY-PLAN.md) · [v1.38 closeout & boundaries](docs/V1.38-CLOSEOUT-PLAN.md)
- [Acceptance report](docs/ACCEPTANCE_REPORT.md) · [PPE evaluation](docs/PPE_EVALUATION_REPORT.md) · [Public PPE eval](docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md) · [Fire/smoke eval](docs/FIRE_SMOKE_PUBLIC_EVAL.md) · [RTSP soak](docs/RTSP_SOAK_REPORT.md)
- [Model licenses & measurements](models/README.md) · [Asset licenses](docs/ASSETS_AND_LICENSES.md) · [Third-party notices](NOTICE)

## License

Apache License 2.0 — see [LICENSE](LICENSE). Model weights are not distributed with the repository; read [`models/README.md`](models/README.md) and [`NOTICE`](NOTICE) before use.

<p align="center"><sub>Pit Sentinel / 06 — see it, explain it, close the loop.</sub></p>
