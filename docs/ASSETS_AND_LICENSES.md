# 三维素材来源与许可清单

本项目的三维场景优先使用可商用、可再分发的 CC0 / 宽松开源许可素材，并保留原始许可与修改说明。比赛提交、代码仓库与演示页面均按本清单使用。

## 1. 外部 CC0 扫描 PBR 材质（ambientCG）

来源站点：https://ambientcg.com ，许可：**CC0 1.0 Universal（公共领域）**。下载 1K-JPG 素材包后，转码并压缩为 1024×1024 JPG，配套使用 Color / NormalGL / Roughness。

| 用途 | ambientCG 资产 | 项目文件 | 来源链接 |
|---|---|---|---|
| 混凝土作业平台、砌块 | Concrete048 | `web/assets/concrete_pad_opt.jpg`、`concrete_pad_normal.jpg`、`concrete_pad_rough.jpg` | https://ambientcg.com/a/Concrete048 |
| 施工沥青道路 | Asphalt033 | `web/assets/asphalt_opt.jpg`、`asphalt_normal.jpg`、`asphalt_rough.jpg` | https://ambientcg.com/a/Asphalt033 |
| 碎石堆 / 坡道滚石 | Gravel043 | `web/assets/gravel_opt.jpg`、`gravel_normal.jpg`、`gravel_rough.jpg` | https://ambientcg.com/a/Gravel043 |
| 装配式波纹钢围挡 | CorrugatedSteel007A | `web/assets/corrugated_metal_opt.jpg`、`corrugated_metal_normal.jpg`、`corrugated_metal_rough.jpg` | https://ambientcg.com/a/CorrugatedSteel007A |

## 2. 外部 CC0 天空 HDRI（Poly Haven）

来源站点：https://polyhaven.com ，许可：**CC0 1.0 Universal**。下载官方 tonemapped JPG 后压缩为 2048×1024 等距柱状投影 JPG，用于 PMREM 环境光照与反射。

| 用途 | Poly Haven 资产 | 项目文件 | 来源链接 |
|---|---|---|---|
| 日间天空/日落环境 | Industrial Sunset (Pure Sky) | `web/assets/env_day_equirect.jpg` | https://polyhaven.com/a/industrial_sunset_puresky |
| 夜间天空环境 | Qwantani Night (Pure Sky) | `web/assets/env_night_equirect.jpg` | https://polyhaven.com/a/qwantani_night_puresky |

## 3. CC0 glTF 模型

| 用途 | 来源 | 许可 | 项目文件 |
|---|---|---|---|
| 挖掘机 / 渣土车模型 | Grab3D Cozy Vehicles Kit | CC0 1.0（见 `web/assets/models/excavator-LICENSE.txt`、`dump-truck-LICENSE.txt`） | `excavator-light.glb`、`dump-truck.glb` |
| 作业人员模型 | 3DAssets | CC0 1.0（见 `worker-LICENSE.txt`） | `worker-line.glb` |

## 4. 项目自制 / AI 生成演示素材

以下素材由项目内生成或程序化绘制，不作为真实现场记录，仅用于演示场景：

- 土壤、喷射混凝土支护墙漫反射贴图及派生法线/粗糙度：`soil_texture_opt.jpg`、`soil_normal.jpg`、`soil_rough.jpg`、`pit_wall_texture_opt.jpg`、`wall_normal.jpg`、`wall_rough.jpg`
- 绿色防尘网、铺路钢板贴图及派生法线/粗糙度：`dust_net_*`、`steel_plate_*`
- 日/夜远景背景：`site_backdrop_day_opt.jpg`、`site_backdrop_night_opt.jpg`
- 三路监控演示底图：`cam01_bg.jpg`、`cam02_bg.jpg`、`cam03_bg.jpg`
- 程序化建模：塔吊、围挡、材料堆场、灯杆、交通锥、油桶、混凝土砌块、滚石、接触阴影、危险半径与警戒圈等

## 5. 开源库

| 库 | 版本 | 许可 | 用途 |
|---|---|---|---|
| Three.js | 0.160.0 | MIT | WebGL 渲染、PBR 材质、GLTFLoader、RoomEnvironment |
| cannon-es | 0.20.0 | MIT | 刚体物理世界（重力、碰撞、摩擦、冲量） |
| ECharts | 5.5.1 | Apache-2.0 | 业务图表（与三维场景独立） |
| FastAPI / SQLite 等后端依赖 | 见 `requirements.txt` | 各依赖原始许可 | 后端服务与数据台账 |
| rtmlib | 0.0.16 | Apache-2.0 | RTMPose/YOLOX ONNX 推理封装（`RTMPoseEstimator`） |

## 6. v1.38.0 外部模型权重（可选，不入库/不入压缩包）

| 模型 | 来源 | 许可 | 用途与边界 |
|---|---|---|---|
| RTMPose Body7 (COCO-17) + YOLOX-M HumanArt ONNX | Hugging Face `Tau-J/RTMPose`；运行时 `rtmlib` | Apache-2.0 | 姿态骨架与 PPE 关键点区域；单张公开工地样例验证 3 人，未做工地多工况精度评估 |
| Fire-Detection-Engine-ONNX（量化） | Hugging Face `prithivMLmods/Fire-Detection-Engine-ONNX` | Apache-2.0（模型卡） | 明火/烟雾 3 类分类；公开 30+30 集泛化有限，仅演示/适配验证，不宣称现场可用 |
| Smoking-detection-YOLO26s（本地导出 ONNX） | Hugging Face `basant18/Smoking-detection-YOLO26s` | Apache-2.0（模型卡） | 吸烟检测；仅 1 张公开网页测试图验证（该图不提交），未做工地评估 |


## v1.40.0 新增公开评估数据集（不随仓库/压缩包分发）

| 数据集 | 来源 | 许可 | 用途与结论 |
|---|---|---|---|
| Fire_dataset_YOLOV8 | Hugging Face `rupesh002/Fire_detection_dataset`（Roboflow `fire-dataset-for-yolov8-mkuwn` v1） | Roboflow `data.yaml` 标 CC BY 4.0；HF 数据卡写 MIT；按 CC BY 4.0 归属 | 明火/烟雾 800 图 valid 离线评估；@0.45 组合 recall 0.7933 / FP 4/55 / F1 0.8821，火焰组 0.8939，烟雾组 0.0072 不可用；见 `docs/FIRE_SMOKE_PUBLIC_EVAL.md` |
| construction-ppe-fruwx v5 | Hugging Face `vikasaarna/roboflow-construction-ppe-fruwx`（Roboflow `constructionsite/ppe-fruwx`） | MIT | 施工现场 PPE test 368 / valid 555 图离线评估；test @0.45 F1 0.6504 / mAP@50 0.3975，no_helmet AP50 0.0043 不可用；见 `docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md` |

以上数据集仅本地 `/tmp` 解压评估，不提交公开仓、不进入完整 zip；评估脚本与结果报告随仓库分发。
