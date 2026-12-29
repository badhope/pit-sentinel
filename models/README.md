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
