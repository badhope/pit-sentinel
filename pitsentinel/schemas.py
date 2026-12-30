from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


Label = Literal[
    "person", "worker", "excavator", "machinery", "truck", "vehicle",
    "no_helmet", "no_vest", "guardrail_missing", "cover_missing", "edge_open",
    "fire", "smoke", "crane", "hoist", "person_under_load",
    # 多类 PPE 模型原始/扩展标签（EdgePipeline enable_ppe_assignment=True 时做归属与平滑）
    "hardhat", "safety_vest", "cone", "mask", "no_mask",
]
# 监测项目按工程场景包（configs/domains/*.json）扩展，这里保留字符串校验而不是写死枚举。
SensorKind = str


class DetectionIn(BaseModel):
    track_id: str | None = None
    label: Label
    confidence: float = Field(ge=0.0, le=1.0)
    # [x1, y1, x2, y2] in pixels
    bbox: tuple[float, float, float, float]
    # Ground-plane coordinates in metres, supplied by camera calibration /
    # homography in the edge layer. If absent, world-space rules are skipped.
    world_xy: tuple[float, float] | None = None

    @model_validator(mode="after")
    def check_bbox(self) -> "DetectionIn":
        x1, y1, x2, y2 = self.bbox
        if x2 <= x1 or y2 <= y1:
            raise ValueError("bbox must satisfy x2 > x1 and y2 > y1")
        return self


class RampState(BaseModel):
    # vertical / horizontal, e.g. slope 1:1.25 -> 0.8
    slope_ratio: float = Field(gt=0.0, le=2.0)
    speed_kmh: float = Field(ge=0.0)
    lateral_offset_m: float = Field(ge=0.0)
    tilt_deg: float = Field(default=0.0, ge=0.0, le=90.0)


class EnvironmentState(BaseModel):
    stage: Literal["earthwork", "support", "underground", "other"] = "earthwork"
    low_light: bool = False
    rain_fog: bool = False
    # 坑边堆载：面荷载（kPa）与堆载边缘距坑边距离（m），用于坑边超载与沉降融合规则。
    surcharge_kpa: float | None = Field(default=None, ge=0.0)
    surcharge_distance_m: float | None = Field(default=None, ge=0.0)
    ramp: RampState | None = None


class SensorReading(BaseModel):
    sensor_id: str = Field(min_length=1, max_length=64)
    kind: SensorKind = Field(min_length=1, max_length=64)
    value: float
    unit: str = ""
    # For axial/anchor force: percent change over the last hour.
    rate_1h_pct: float | None = None
    # For groundwater/settlement/displacement: absolute change over the last hour.
    rate_1h_abs: float | None = None
    threshold: float | None = None
    timestamp: float | None = None
    quality: Literal["good", "suspect", "bad"] = "good"


class FrameIn(BaseModel):
    camera_id: str = Field(min_length=1, max_length=64)
    timestamp: float
    # 工程场景域，对应 configs/domains/<domain>.json；默认赛题 06 深基坑。
    domain: str = Field(default="deep_pit", min_length=1, max_length=64)
    site_id: str = Field(default="default", min_length=1, max_length=64)
    project_id: str = Field(default="default", min_length=1, max_length=64)
    detections: list[DetectionIn] = Field(default_factory=list)
    environment: EnvironmentState = Field(default_factory=EnvironmentState)
    sensors: list[SensorReading] = Field(default_factory=list)