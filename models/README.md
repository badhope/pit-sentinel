# 模型说明

## yolox_s.onnx

- 来源：OpenCV Zoo `object_detection_yolox_2022nov.onnx`
- 下载地址：https://github.com/opencv/opencv_zoo/raw/main/models/object_detection_yolox/object_detection_yolox_2022nov.onnx
- 许可证：Apache 2.0（OpenCV Zoo）
- 用途：边缘检测基线/链路冒烟测试；COCO 80 类，只映射 `person`、`car`、`truck`、`bus` 到本项目的 `person`/`vehicle` 结构。
- 局限：COCO 没有 `excavator`（挖掘机）类，不能作为赛题 06 的最终检测模型；后续需用施工场景数据集训练/微调专用模型，输出 `person`、`excavator`、`truck` 等类别。
- 当前文件不随代码包强制分发，可按上面地址下载；模型文件放在本目录即可。

## excavator_rfdetr_nano.onnx

- 来源：https://huggingface.co/Kvs2026/strata-excavator-detector
- 许可证：Apache-2.0（RF-DETR nano 微调）
- 输入：1×3×384×384 RGB，ImageNet 归一化
- 输出：`dets [1,300,4]`（归一化 cxcywh）与 `labels [1,300,5]`（logits）
- 类别：`bucket` / `arm` / `boom` / `truck` / `unknown`。`bucket/arm/boom` 在 `ExcavatorRFDetector` 中聚合成一个 `machinery` 框，`truck` 映射为 `truck`。
- 局限：模型只在静态图上验证了挖掘机部件聚合；多台挖掘机同框时需按重叠/轨迹进一步拆分簇，且未验证夜间/雨雾工况。
- 文件 106 MB，不随代码包分发，运行 `bash models/download_excavator_model.sh` 下载。

## 多类 PPE 模型（可选，不随仓库分发）

- 后端 `pitsentinel.detector.YoloV8ONNXDetector` 支持 YOLOv5/v8 导出的 ONNX（`(1, 4+nc, N)`、`(1, N, 4+nc)` 或含 objectness 的 `(1, N, 5+nc)`），不依赖 `ultralytics`/`torch`。
- 预置 `PPE_CLASSES` 10 类顺序：`Hardhat, Mask, NO-Hardhat, NO-Mask, NO-Safety Vest, Person, Safety Cone, Safety Vest, Machinery, Vehicle`，对应 `PPE_SCHEMA_MAP`。
- 将导出的 ONNX 放到本目录并设置 `PITSENTINEL_PPE_MODEL`；后端摄像头管线会自动启用 PPE 归属 + 轨迹平滑（`EdgePipeline(enable_ppe_assignment=True)`）。注意：`Construction-PPE-Detection` 的 `ppe.pt` 由 Ultralytics YOLOv8 训练，存在 AGPL 风险；建议用 Apache-2.0 的 RF-DETR 训练同类别后导出 ONNX，再接入本检测器。
- 模型训练/导出可用参考项目 `rf-detr`（Apache-2.0）：`python3 tools/rfdetr_ppe_pipeline.py check` 检查环境，`train --dataset-dir <COCO目录> --output-dir outputs/ppe_rfdetr --export` 训练并导出 ONNX（需要 PyTorch/GPU，不在运行时 `requirements.txt`）。
- RF-DETR 导出的多类 ONNX 可通过 `RFDETRGenericONNXDetector` 接入：设置 `PITSENTINEL_PPE_MODEL=<onnx>` 且 `PITSENTINEL_PPE_ARCH=rfdetr`；YOLOv5/v8 导出则保持默认 `yolo`。

## 姿态关键点模型（可选，不随仓库分发）

- `pitsentinel.pose.YoloV8PoseONNXDetector` 支持 YOLOv8-pose 导出的 ONNX（输出 `(1,56,N)` 或 `(1,N,56)`，COCO-17 关键点），设置 `PITSENTINEL_POSE_MODEL=/path/pose.onnx` 后，摄像头管线会把姿态与人员框按 IoU 匹配，`head_region`/`torso_region` 优先使用面部/肩髋关键点，无姿态时退回人体框比例区域。
- 建议使用 Apache-2.0 或可商用许可的姿态权重自行导出；训练/导出不在运行时依赖内。


## ppe_construction_yolov8n.onnx（CC-BY-4.0，可选多类 PPE 权重）

- 来源：https://huggingface.co/mancalazure/construction-ppe-safety （`best.onnx`）
- 许可证：CC BY 4.0（模型卡与 data.yaml 标注；基础数据集 Roboflow Universe construction-site-safety v28，CC BY 4.0）
- 输入：`images [1,3,640,640]`，训练采用 640×640 **stretch** 预处理；输出 `output0 [1,14,8400]`（4 box + 10 类分数，NMS 需要消费端自行执行，本项目检测器已内置 NMS）
- 类别顺序：`Hardhat, Mask, NO-Hardhat, NO-Mask, NO-Safety Vest, Person, Safety Cone, Safety Vest, machinery, vehicle`
- 下载：`bash models/download_ppe_model.sh`（12MB，不随仓库/压缩包分发；需在公开使用时保留 CC-BY-4.0 署名）
- 接入：`PITSENTINEL_PPE_MODEL=models/ppe_construction_yolov8n.onnx`、`PITSENTINEL_PPE_RESIZE=stretch`；摄像管线自动启用 PPE 归属 + 平滑，模型输出 `Hardhat/Safety Vest` 经 `ppe.py` 归属到人员后生成 `no_helmet/no_vest` 触发 R6。
- 实测：在真实施工人员图片上可输出 `Hardhat/Person/Safety Vest/NO-Safety Vest` 等类别，`EdgePipeline(enable_ppe_assignment=True)` 可触发 R6「未穿反光背心」事件。


## RTMPose Body7 + YOLOX-M HumanArt（Apache-2.0，可选姿态权重，v1.38.0）

- 来源：Hugging Face `Tau-J/RTMPose`（OpenMMLab RTMPose 官方 ONNX 导出），模型卡标注 **Apache-2.0**
- 文件与下载：
  - `models/rtmpose_m_body7.onnx`（52MB）：`rtmposev1/onnx_sdk/rtmpose-m_simcc-body7_pt-body7_420e-256x192-e48f03d0_20230504.zip`
  - `models/yolox_m_humanart.onnx`（97MB）：`rtmposev1/onnx_sdk/yolox_m_8xb8-300e_humanart-c2c7a14a.zip`
  - 一键：`bash models/download_pose_model.sh`（并 `pip install rtmlib>=0.0.16`）
- 接入：`PITSENTINEL_POSE_BACKEND=rtmpose`（或 `PITSENTINEL_RTMPOSE_MODEL=...`）；`RTMPoseEstimator` 用 `rtmlib` 跑 YOLOX 人体检测 + RTMPose SimCC，输出统一 COCO-17 `Pose`，不会在无人体框时回退整图造姿态。
- 实测：`samples/ppe_eval_base.jpg`（2047×1152）检出 3 个 Pose（conf 0.789/0.784/0.745），接入 `EdgePipeline(enable_ppe_assignment=True)` 后 3 人 `has_pose=true`；截图 `docs/screenshots/live-pose-demo.png`。模型文件不入库/压缩包；单张样例验证不代表真实工地多工况精度。

## Fire-Detection-Engine（Apache-2.0，明火/烟雾分类，v1.38.0）

- 来源：Hugging Face `prithivMLmods/Fire-Detection-Engine-ONNX`，量化 ONNX `onnx/model_quantized.onnx`（87MB），模型卡 **Apache-2.0**
- 类别：`0=open_flame, 1=normal, 2=smoke`；输入 1×3×224×224 RGB，`(x/255-0.5)/0.5`；默认阈值 0.45
- 下载：`bash models/download_behavior_model.sh` 或手动放到 `models/fire_detection_engine.onnx`；`PITSENTINEL_FIRE_MODEL` 可覆盖路径
- 实测与局限：公开 fire 样例 `open_flame=0.85` 能触发 `EdgePipeline` 行为事件（截图 `docs/screenshots/live-fire-behavior-demo.png`）；**在公开 Fire 验证集抽 30 fire + 30 normal 实测，fire 仅 21/30 argmax 为 fire、2/30 概率 >0.5，normal 集 29/30 正确——量化模型泛化有限，只作演示/适配验证，不可宣称现场可用**。完整 fp32 权重（343MB）未入库。

## Smoking-detection-YOLO26s（Apache-2.0 权重，吸烟检测，v1.38.0）

- 来源：Hugging Face `basant18/Smoking-detection-YOLO26s` 的 `weights/best.pt`，权重卡标注 **Apache-2.0**；本地用 `ultralytics 8.4.268` 导出 ONNX（37MB）
- 类别：`smoke` → schema 映射 `smoking`（RSK-011）；`PITSENTINEL_SMOKING_MODEL=models/smoking_yolov26s.onnx`；`download_behavior_model.sh` 在本机已装 `ultralytics`+`onnx` 时会下载 `.pt` 并导出
- 实测与局限：单张公开网页测试图检出 `smoking=0.8074`（图版权不明，仅本地测试，未提交/未外发）；对两张本仓库工地样例与一张公开标签拼图无检出；**仅单图验证，未做工地评估/误报率统计**。


## 公开评估数据集（不入库，仅用于离线评估，v1.40.0）

- **明火/烟雾**：Hugging Face `rupesh002/Fire_detection_dataset`（`Fire_dataset_YOLOV8.zip`，valid 800 图：330 火焰 / 415 烟雾 / 55 无标注正常；Roboflow `data.yaml` 标 CC BY 4.0，HF 数据卡写 MIT，本项目按 CC BY 4.0 归属）。仅用于 `tools/eval_fire_smoke.py` 离线评估，不参与训练、不随仓库/压缩包分发。结果见 `docs/FIRE_SMOKE_PUBLIC_EVAL.md`。
- **施工现场 PPE**：Hugging Face `vikasaarna/roboflow-construction-ppe-fruwx`（Roboflow `constructionsite/ppe-fruwx` v5，MIT，valid 555 / test 368，8 类 `boots, helmet, helmet on, no boots, no helmet, no vest, person, vest`）。仅用于 `tools/eval_public_ppe.py` 离线评估（映射到现有 10 类模型可评的 5 类，boots/no boots 排除），不随仓库分发。结果见 `docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md`。
