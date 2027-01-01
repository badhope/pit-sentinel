<p align="center">
  <img src="docs/assets/brand/banner.svg" alt="Pit Sentinel — 深掘り現場の安全管理インテリジェンス" width="100%">
</p>

<p align="center">
  <b>深い掘削現場の映像・センサー・ルール・アラート・対応を、デモ可能で説明可能なひとつの安全エージェントへ。</b>
</p>

<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en.md">English</a> · 日本語 · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <a href="CHANGELOG.md"><img alt="Version" src="https://img.shields.io/badge/version-v1.40.0-e8590c?style=flat-square"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache--2.0-17a398?style=flat-square"></a>
  <a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/badge/Python-3.12-142a36?style=flat-square"></a>
  <a href="https://onnxruntime.ai/"><img alt="ONNX Runtime" src="https://img.shields.io/badge/ONNX-4%20real%20models-e8590c?style=flat-square"></a>
  <a href="https://threejs.org/"><img alt="three.js" src="https://img.shields.io/badge/three.js-r160%20%2B%20physics-d99a24?style=flat-square"></a>
</p>

## 15 秒デモ

<p align="center">
  <img src="docs/assets/brand/demo.gif" alt="Pit Sentinel デモ：概要 → 3D 現場 → アラート対応 → センサー監視" width="92%">
</p>
<p align="center"><sub><b>概要 → 3D 現場（ドラッグで回転）→ アラート対応 → センサー監視</b> · ローカルの実 FastAPI + 一時 SQLite + 8 個のデモシナリオ。合成デモデータであり、実際の現場映像ではありません。</sub></p>

## Pit Sentinel とは

**Pit Sentinel（基坑哨兵）** は、深い掘削現場の安全検知のための完全に動作するシステムです：**フロントエンド + FastAPI バックエンド + 決定論的ルールエンジン + 実 ONNX 視覚モデル + 3D デジタルツイン + HSE / Agent ワークフロー**。静的モックやチャットだけのデモではありません。

- **8 つの掘削安全ルール（R1–R8）**：重機交差、旋回半径への立入り、スロープ異常、センサー融合、縁の防護、PPE 違反、盛土 + 沈下の融合、豪雨時の地下水位急上昇。
- **ONNX Runtime による実視覚モデル（実行時に torch 不要）**：人物・重機検出、複数クラス PPE の割当と平滑化、RTMPose 骨格、火災・煙分類、喫煙検出。ファイル / RTSP / MJPEG カメラ、証拠クリップに対応。
- **3D デジタルツイン**：three.js + PBR/HDRI + cannon-es 剛体物理、8 つの工事領域、一人称移動、R5 フェンス欠損 / R6 PPE 部品非表示 / R7 警戒指環 / R8 雨と連動。
- **アラートからクローズまで**：EventGate の連続フレーム確認 + クールダウン、フィールド単位の差分、証拠スナップショット / クリップ、作業指示 CAPA、HSE（人員・資格・巡検・危険源・作業許可・事故）、Agent タスク / 承認 / SSE、安全知識グラフ。
- **運用向け機能**：RBAC/JWT/OIDC、プロジェクト分離、API トークン、監査ログ、しきい値バージョンとロールバック、オブジェクトストレージ、PostgreSQL ミラー、Prometheus/OTel、MQTT センサー取込、GB/T 28181 ローカル信号。

## スクリーンショット

| 概要（夜間） | 3D デジタルツイン（夜景 PBR） |
|---|---|
| ![Overview](docs/screenshots/overview-dark.png) | ![3D twin](docs/screenshots/twin-night.png) |

| RTMPose 骨格 + PPE 割当 | 火災・煙の行動認識 |
|---|---|
| ![Pose](docs/screenshots/live-pose-demo.png) | ![Fire](docs/screenshots/live-fire-behavior-demo.png) |

| 実カメラ MJPEG + 証拠クリップ | センサー監視 |
|---|---|
| ![Cameras](docs/screenshots/live-cameras-clips.png) | ![Sensors](docs/screenshots/sensors-monitoring.png) |

| 安全知識グラフ | ワンコマンド受入（8/8 シナリオ） |
|---|---|
| ![Graph](docs/screenshots/safety-graph.png) | ![Acceptance](docs/screenshots/acceptance-overview.png) |

| HSE 規制プラットフォーム送信（実バックエンド） | 規制プラットフォーム送信（モバイル） |
|---|---|
| ![HSE 規制送信](docs/screenshots/v140-hse-regulatory.png) | ![規制送信モバイル](docs/screenshots/v140-hse-regulatory-mobile.png) |

## 30 秒で開始

```bash
git clone https://github.com/badhope/pit-sentinel.git
cd pit-sentinel
python3 -m pip install -r requirements.txt
python3 -m uvicorn app:app --host 127.0.0.1 --port 8000
# http://127.0.0.1:8000 を開く
```

ワンコマンド受入（実 FastAPI + 一時 SQLite + 8 シナリオ + Playwright スクリーンショット）：

```bash
python3 tools/demo_acceptance.py
```

任意モデルのダウンロード（重みはリポジトリ・配布物に含まれません。ライセンスは [`models/README.md`](models/README.md)）：

```bash
bash models/download_model.sh           # YOLOX-S, Apache-2.0
bash models/download_excavator_model.sh # RF-DETR nano 掘削機, Apache-2.0
bash models/download_ppe_model.sh       # 複数クラス PPE YOLOv8n, CC-BY-4.0
bash models/download_pose_model.sh      # RTMPose Body7 + YOLOX-M HumanArt, Apache-2.0
bash models/download_behavior_model.sh  # Fire-Detection-Engine, Apache-2.0
```

## 品質と正直な境界

| 項目 | 現状 |
|---|---|
| 自動テスト | **253 件：251 passed / 2 skipped**（任意 E2E + rfdetr 導入済み時の依存欠落分岐） |
| 静的・セキュリティ | mypy 74 ファイル 0 エラー、ruff 通過、bandit 中高 0、compileall / node --check / build_web 通過 |
| 実バックエンド受入 | 8/8 デモシナリオ、12 アラート、証拠バンドル読取可（`docs/ACCEPTANCE_REPORT.md`） |
| PPE 評価 | 公開実工事現場データ（Roboflow `constructionsite/ppe-fruwx`、MIT、test 368 枚）で統合 F1 0.6504 / mAP@50 0.3975、`no_helmet` の AP@50 は 0.0043 のみ。合成セットの F1 0.9956 は現場の根拠にならない（`docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md`） |
| 骨格 | 公開実画像 1 枚で 3 人の骨格 + PPE 割当を確認。現場での多条件精度評価は未実施 |
| 火災・煙 | 公開火災セット 800 枚：2×2 分割 + 全体フレーム最大（`tile_grid=2`、`include_whole_frame=true`）でしきい値 0.45 の炎Recall 0.894、正常画像の誤報 4/55。**煙は 3/415（0.007）で実質使用不可**。公開屋内データであり現場検証ではない（`docs/FIRE_SMOKE_PUBLIC_EVAL.md`） |
| 喫煙 | 公開画像 1 枚で 0.8074 を確認。現場評価なし |
| RF-DETR | CPU 1 epoch / 3 画像のスモーク学習と ONNX 出力（最高信頼度 0.216）。**GPU 本番学習・実アノテーションは未実施** |
| 現場連携 | MediaMTX + ffmpeg の 30 分 RTSP soak は通過。国標 SIP に任意の Digest 認証（401 challenge + MD5 検証）を追加しローカルループバック確認。現場 NVR / GB/T 28181 機器 / 実現場データは外部前提 |
| 規制プラットフォーム送信 | `PITSENTINEL_REGULATORY_ENDPOINT` 設定による送信アダプタを追加。プレビューは送信せず、2xx のみ `submitted` として受領応答・履歴を保存、未設定は `not_configured`。HSE 管理画面に「規制プラットフォーム送信」タブを追加。浙江省プラットフォームのアカウント・API仕様・資格情報は外部前提 |

詳細な境界は [`docs/V1.40-EVAL-REGULATORY-PLAN.md`](docs/V1.40-EVAL-REGULATORY-PLAN.md)、[`docs/V1.38-CLOSEOUT-PLAN.md`](docs/V1.38-CLOSEOUT-PLAN.md)、[`docs/ROADMAP.md`](docs/ROADMAP.md) を参照。

## 主な機能

| 領域 | 内容 |
|---|---|
| 概要 / プロジェクト | 総合リスクスコア、未完了アラート、3D 観測コア、映像認識、ルール判定、Agent 助言、プロジェクト切替 |
| 3D 現場 | 8 工事領域、PBR/HDRI、剛体物理、一人称移動、BIM 台帳、雨・警戒指環・フェンス欠損 |
| 映像点検 | ファイル / RTSP / カメラ起動停止、MJPEG 配信、WebSocket カウント、PPE / 骨格 / 行動オーバーレイ、証拠クリップ |
| アラート / HSE | アラート一覧 / 詳細 / 証拠 / CSV、作業指示 CAPA、人員 / 資格 / 巡検 / 危険源 / 作業許可 / 事故、浙江 RSK 出力 |
| センサー | 沈下 / 軸力 / 地下水位 / 支保軸力の曲線、異常ルール、MQTT 取込、履歴と保持 |
| グラフ / 資産 | 安全知識グラフ、資産ハートビート台帳、オフラインアラート |
| システム / 基盤 | RBAC/OIDC、API トークン、Agent タスク / 承認 / SSE、監査、しきい値ロールバック、診断、指標、オブジェクトストレージ、PG ミラー |
| 受入ツール | `tools/demo_acceptance.py`、`tools/pilot_acceptance.py`、`tools/benchmark.py`、`tools/eval_ppe_dataset.py`、`tools/eval_public_ppe.py`、`tools/eval_fire_smoke.py`、`tools/rfdetr_ppe_pipeline.py` |

## アーキテクチャ

```text
prototype/ + web/                ゼロビルドのフロントエンド（概要 / 3D / 映像 / アラート / センサー / HSE）
app.py                           FastAPI の組立、ライフサイクル、デモ・ライブフレーム入口
pitsentinel/                     ルール / 追跡 / 骨格 / 行動 / ONNX 検出 / カメラ / 証拠 / 台帳 / 認証 / Agent
docs/                            受入・アーキテクチャ・能力マトリクス・計画・監査
models/ + tools/                 モデル取得スクリプトと学習・受入ツール（重みは不含）
```

詳細は [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

## ドキュメント

- [変更履歴](CHANGELOG.md) · [アーキテクチャ](docs/ARCHITECTURE.md) · [能力マトリクス](docs/CAPABILITY_MATRIX.md)
- [ロードマップと外部境界](docs/ROADMAP.md) · [v1.40 評価・規制対応計画](docs/V1.40-EVAL-REGULATORY-PLAN.md) · [v1.38 計画と境界](docs/V1.38-CLOSEOUT-PLAN.md)
- [受入報告](docs/ACCEPTANCE_REPORT.md) · [PPE 評価](docs/PPE_EVALUATION_REPORT.md) · [公開 PPE 評価](docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md) · [火災・煙評価](docs/FIRE_SMOKE_PUBLIC_EVAL.md) · [RTSP soak](docs/RTSP_SOAK_REPORT.md)
- [モデルのライセンスと実測](models/README.md) · [素材ライセンス](docs/ASSETS_AND_LICENSES.md) · [第三者通知](NOTICE)

## ライセンス

Apache License 2.0（[LICENSE](LICENSE)）。モデルの重みはリポジトリに含まれません。[`models/README.md`](models/README.md) と [`NOTICE`](NOTICE) を利用前に確認してください。

<p align="center"><sub>Pit Sentinel / 06 — 見る、説明する、クローズする。</sub></p>
