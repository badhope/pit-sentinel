<p align="center">
  <img src="docs/assets/brand/banner.svg" alt="Pit Sentinel — Inteligencia de seguridad para excavaciones profundas" width="100%">
</p>

<p align="center">
  <b>Vídeo, sensores, reglas, alertas y respuesta para excavaciones profundas en un agente de seguridad demostrable y explicable.</b>
</p>

<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · Español
</p>

<p align="center">
  <a href="CHANGELOG.md"><img alt="Version" src="https://img.shields.io/badge/version-v1.40.1-e8590c?style=flat-square"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache--2.0-17a398?style=flat-square"></a>
  <a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/badge/Python-3.12-142a36?style=flat-square"></a>
  <a href="https://onnxruntime.ai/"><img alt="ONNX Runtime" src="https://img.shields.io/badge/ONNX-4%20real%20models-e8590c?style=flat-square"></a>
  <a href="https://threejs.org/"><img alt="three.js" src="https://img.shields.io/badge/three.js-r160%20%2B%20physics-d99a24?style=flat-square"></a>
</p>

## Demo de 15 segundos

<p align="center">
  <img src="docs/assets/brand/demo.gif" alt="Demo de Pit Sentinel: resumen → sitio 3D → alertas → sensores" width="92%">
</p>
<p align="center"><sub><b>Resumen → sitio 3D (arrastrar para girar) → flujo de alertas → monitoreo de sensores</b> · FastAPI real local + SQLite temporal + 8 escenarios de demo; datos sintéticos de demostración, no grabaciones de obra reales.</sub></p>

## ¿Qué es Pit Sentinel?

**Pit Sentinel (基坑哨兵)** es un sistema completo y ejecutable para la seguridad en excavaciones profundas: **frontend + backend FastAPI + motor de reglas determinista + modelos de visión ONNX reales + gemelo digital 3D + flujo HSE / Agent**. No es una maqueta estática ni un demo de solo chat.

- **8 reglas de seguridad (R1–R8)**: cruce de maquinaria, entrada en radio de giro, anomalías en rampa, fusión de sensores, protección de bordes, infracciones de PPE, fusión de sobrecarga + asentamiento, subida de nivel freático por lluvia.
- **Modelos de visión reales con ONNX Runtime (sin torch en ejecución)**: detección de personas/maquinaria, asignación y suavizado de PPE multiclase, esqueleto RTMPose, clasificador de fuego/humo, detector de tabaquismo; cámaras de archivo/RTSP/MJPEG y clips de evidencia.
- **Gemelo digital 3D**: three.js + PBR/HDRI + física de cuerpos rígidos cannon-es, 8 dominios de obra, recorrido en primera persona, R5 huecos de valla / R6 PPE oculto / R7 anillos de alerta / R8 lluvia.
- **De la alerta al cierre**: confirmación por frames consecutivos y enfriamiento con EventGate, diff por campo, capturas/clips de evidencia, CAPA de órdenes de trabajo, HSE (personas/certificados/inspecciones/peligros/permisos/incidentes), tareas/aprobaciones/SSE de Agent, grafo de conocimiento.
- **Listo para operación**: RBAC/JWT/OIDC, aislamiento por proyecto, tokens de API, auditoría, umbrales versionados con rollback, almacenamiento de objetos, espejo PostgreSQL, Prometheus/OTel, ingestión MQTT, señalización local GB/T 28181.

## Capturas

| Resumen nocturno | Gemelo digital 3D (PBR nocturno) |
|---|---|
| ![Overview](docs/screenshots/overview-dark.png) | ![3D twin](docs/screenshots/twin-night.png) |

| Esqueleto RTMPose + asignación PPE | Reconocimiento de fuego/humo |
|---|---|
| ![Pose](docs/screenshots/live-pose-demo.png) | ![Fire](docs/screenshots/live-fire-behavior-demo.png) |

| Cámara MJPEG + clips de evidencia | Monitoreo de sensores |
|---|---|
| ![Cameras](docs/screenshots/live-cameras-clips.png) | ![Sensors](docs/screenshots/sensors-monitoring.png) |

| Grafo de conocimiento | Aceptación en un comando (8/8 escenarios) |
|---|---|
| ![Graph](docs/screenshots/safety-graph.png) | ![Acceptance](docs/screenshots/acceptance-overview.png) |

| Envío regulatorio HSE (backend real) | Envío regulatorio en móvil |
|---|---|
| ![Envío regulatorio HSE](docs/screenshots/v140-hse-regulatory.png) | ![Envío regulatorio móvil](docs/screenshots/v140-hse-regulatory-mobile.png) |

## Ejecutar en 30 segundos

```bash
git clone https://github.com/badhope/pit-sentinel.git
cd pit-sentinel
python3 -m pip install -r requirements.txt
python3 -m uvicorn app:app --host 127.0.0.1 --port 8000
# abrir http://127.0.0.1:8000
```

Aceptación en un comando (FastAPI real temporal + SQLite + 8 escenarios + capturas Playwright):

```bash
python3 tools/demo_acceptance.py
```

Modelos opcionales (los pesos no se incluyen en el repositorio ni en el paquete; licencias en [`models/README.md`](models/README.md)):

```bash
bash models/download_model.sh           # YOLOX-S, Apache-2.0
bash models/download_excavator_model.sh # RF-DETR nano excavadora, Apache-2.0
bash models/download_ppe_model.sh       # PPE YOLOv8n multiclase, CC-BY-4.0
bash models/download_pose_model.sh      # RTMPose Body7 + YOLOX-M HumanArt, Apache-2.0
bash models/download_behavior_model.sh  # Fire-Detection-Engine, Apache-2.0
```

## Calidad y límites honestos

| Ítem | Resultado actual |
|---|---|
| Pruebas automáticas | **254 recopiladas: 252 passed / 2 skipped** (E2E opcional + rama sin rfdetr cuando rfdetr está instalado) |
| Puertas estáticas y de seguridad | mypy 74 archivos 0 errores; ruff pasa; bandit medio/alto 0; compileall / node --check / build_web pasan |
| Aceptación con backend real | 8/8 escenarios de demo, 12 alertas, evidencias legibles; `docs/ACCEPTANCE_REPORT.md` |
| Evaluación PPE | Conjunto público real de obra (Roboflow `constructionsite/ppe-fruwx`, MIT, test 368 imágenes): F1 global 0.6504 / mAP@50 0.3975; `no_helmet` AP@50 solo 0.0043. El F1 sintético 0.9956 no es evidencia de campo; ver `docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md` |
| Postura | Esqueleto de 3 personas + asignación PPE verificado en una foto pública real; sin evaluación de precisión en obra |
| Fuego/humo | Conjunto público de 800 imágenes: 2×2 mosaico + máximo con cuadro completo (`tile_grid=2`, `include_whole_frame=true`) da recall de llama 0.894 con umbral 0.45 y 4/55 falsos positivos en normales; **humo solo 3/415 (0.007, prácticamente inutilizable)**; datos interiores públicos, no obra; ver `docs/FIRE_SMOKE_PUBLIC_EVAL.md` |
| Tabaquismo | Una sola imagen pública verificada con 0.8074; sin evaluación en obra |
| RF-DETR | Entrenamiento smoke real en CPU de 1 epoch / 3 imágenes y exportación ONNX (confianza máx. 0.216); **entrenamiento GPU de producción y dataset real pendientes** |
| Integración de campo | Soak RTSP de 30 min con MediaMTX + ffmpeg aprobado; se añadió SIP Digest opcional (reto 401 + verificación MD5) al bucle local GB/T 28181; NVR en obra / GB/T 28181 / datos reales siguen siendo requisitos externos |
| Envío regulatorio | Adaptador configurable con `PITSENTINEL_REGULATORY_ENDPOINT`: la vista previa no envía nada; solo un 2xx registra `submitted` con recibo/historial; si no se configura queda `not_configured`; consola HSE añade pestaña de envío regulatorio; cuenta/API/credenciales de la plataforma de Zhejiang siguen siendo externas |

Más límites en [`docs/V1.40-EVAL-REGULATORY-PLAN.md`](docs/V1.40-EVAL-REGULATORY-PLAN.md), [`docs/V1.38-CLOSEOUT-PLAN.md`](docs/V1.38-CLOSEOUT-PLAN.md) y [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Capacidades

| Área | Qué incluye |
|---|---|
| Resumen / proyectos | Puntuación de riesgo, alertas abiertas, núcleo 3D, visión de vídeo, razonamiento por reglas, consejo de Agent, cambio de proyecto |
| Sitio 3D | 8 dominios de obra, PBR/HDRI, física de cuerpos rígidos, recorrido en primera persona, BIM, lluvia/anillos/valla |
| Inspección de vídeo | Arranque/parada de archivo/RTSP/cámara, streaming MJPEG, conteos WebSocket, superposición PPE/postura/comportamiento, clips |
| Alertas / HSE | Lista/detalle/evidencia/CSV, CAPA de órdenes, personas/certificados/inspecciones/peligros/permisos/incidentes, exportación RSK |
| Sensores | Curvas de asentamiento/axial/nivel freático/puntal, reglas de anomalía, MQTT, historial y retención |
| Grafo / activos | Grafo de conocimiento de seguridad, latidos de activos, alertas de desconexión |
| Sistema / plataforma | RBAC/OIDC, tokens API, tareas/aprobaciones/SSE de Agent, auditoría, rollback de umbrales, diagnóstico, métricas, objetos, espejo PG |
| Herramientas de aceptación | `tools/demo_acceptance.py`, `tools/pilot_acceptance.py`, `tools/benchmark.py`, `tools/eval_ppe_dataset.py`, `tools/eval_public_ppe.py`, `tools/eval_fire_smoke.py`, `tools/rfdetr_ppe_pipeline.py` |

## Arquitectura

```text
prototype/ + web/                frontend sin build (resumen / 3D / vídeo / alertas / sensores / HSE)
app.py                           ensamblado FastAPI, ciclo de vida, demo y frames en vivo
pitsentinel/                     reglas / seguimiento / postura / comportamiento / ONNX / cámaras / evidencia / ledger / auth / Agent
docs/                            aceptación, arquitectura, matriz de capacidades, planes y auditorías
models/ + tools/                 scripts de descarga y herramientas de entrenamiento/aceptación (pesos excluidos)
```

Detalle en [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Documentación

- [Cambios](CHANGELOG.md) · [Arquitectura](docs/ARCHITECTURE.md) · [Matriz de capacidades](docs/CAPABILITY_MATRIX.md)
- [Hoja de ruta y límites externos](docs/ROADMAP.md) · [Plan v1.40 de evaluación y registro](docs/V1.40-EVAL-REGULATORY-PLAN.md) · [Cierre v1.38 y límites](docs/V1.38-CLOSEOUT-PLAN.md)
- [Informe de aceptación](docs/ACCEPTANCE_REPORT.md) · [Evaluación PPE](docs/PPE_EVALUATION_REPORT.md) · [Evaluación PPE pública](docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md) · [Evaluación fuego/humo](docs/FIRE_SMOKE_PUBLIC_EVAL.md) · [RTSP soak](docs/RTSP_SOAK_REPORT.md)
- [Licencias y mediciones de modelos](models/README.md) · [Licencias de recursos](docs/ASSETS_AND_LICENSES.md) · [Avisos de terceros](NOTICE)

## Licencia

Apache License 2.0 — ver [LICENSE](LICENSE). Los pesos de los modelos no se distribuyen con el repositorio; lea [`models/README.md`](models/README.md) y [`NOTICE`](NOTICE) antes de usarlos.

<p align="center"><sub>Pit Sentinel / 06 — verlo, explicarlo, cerrarlo.</sub></p>
