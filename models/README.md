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
