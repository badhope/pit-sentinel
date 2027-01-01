"""FastAPI 请求/响应 Pydantic 模型（v1.33.0 从 app.py 抽离，保持字段兼容）。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

class AlertAction(BaseModel):
    action: Literal["confirm", "start", "close"]
    actor: str = "operator"


class AgentTaskCreate(BaseModel):
    prompt: str
    session_id: str | None = None
    role: str = "safety"
    mode: Literal["plan", "confirm", "auto"] = "confirm"
    model: str | None = None


class AgentApprovalAction(BaseModel):
    decision: Literal["allow", "deny"]


class ThresholdConfigPayload(BaseModel):
    machine_distance_m: float = 5.0
    swing_radius_m: float = 6.5
    ramp_max_slope_ratio: float = 0.75
    ramp_speed_kmh: float = 15.0
    ramp_offset_m: float = 0.35
    axial_rate_1h_pct: float = 5.0
    anchor_rate_1h_pct: float = 5.0
    settlement_warn_mm: float = 20.0
    groundwater_rate_1h_m: float = 0.3
    surcharge_kpa: float = 20.0
    surcharge_min_distance_m: float = 2.0
    edge_person_distance_m: float = 3.0


class ConfigRollbackPayload(BaseModel):
    actor: str = "api"


class AssetHeartbeatPayload(BaseModel):
    actor: str = "edge"
    meta: dict[str, Any] | None = None


class EvidenceArchivePayload(BaseModel):
    note: str = ""


class DetectionEvalPayload(BaseModel):
    predictions: list[list[dict[str, Any]]]
    targets: list[list[dict[str, Any]]]
    classes: list[str] | None = None
    conf_threshold: float = 0.3
    iou_threshold: float = 0.5


class EvaluationCaseIn(BaseModel):
    alert_id: str | None = None
    predicted: bool = True
    ground_truth: bool
    category: str = ""
    note: str = ""
    domain: str | None = None
    rule: str | None = None


class IfcImportPayload(BaseModel):
    filename: str = ""
    content: str = Field(min_length=1)
    project_id: str = "default"


class WorkOrderCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    alert_id: str = ""
    project_id: str = "default"
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    assignee: str = ""
    due_at: float | None = None
    notes: str = ""
    source_type: str = ""
    source_id: str = ""
    evidence_before: str = ""
    evidence_after: str = ""


class WorkOrderUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    project_id: str | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    assignee: str | None = None
    due_at: float | None = None
    status: Literal["open", "in_progress", "closed"] | None = None
    notes: str | None = None
    evidence_before: str | None = None
    evidence_after: str | None = None


class WorkOrderVerifyIn(BaseModel):
    verified_by: str = Field(min_length=1, max_length=120)
    notes: str = ""
    evidence_after: str = ""


class BimBindingIn(BaseModel):
    sensor_ids: list[str] = Field(default_factory=list)
    camera_ids: list[str] = Field(default_factory=list)
    risk_rules: list[str] = Field(default_factory=list)


class RetentionIn(BaseModel):
    days_alerts: int = Field(default=90, ge=1, le=3650)
    days_sensors: int = Field(default=180, ge=1, le=3650)
    days_audit: int = Field(default=365, ge=1, le=3650)
    days_evidence: int = Field(default=90, ge=1, le=3650)
    dry_run: bool = True
    project_id: str | None = None


class RetentionPolicyIn(BaseModel):
    days_alerts: int = Field(default=90, ge=1, le=3650)
    days_sensors: int = Field(default=180, ge=1, le=3650)
    days_audit: int = Field(default=365, ge=1, le=3650)
    days_evidence: int = Field(default=90, ge=1, le=3650)


class ProjectMemberIn(BaseModel):
    subject: str = Field(min_length=1, max_length=120)
    role: Literal["viewer", "operator", "safety_manager", "admin"] = "viewer"


class ProjectIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    code: str = ""
    location: str = ""
    owner: str = ""
    status: Literal["active", "paused", "archived"] = "active"
    meta: dict[str, Any] = Field(default_factory=dict)


class GB28181ChannelIn(BaseModel):
    channel_id: str = Field(min_length=20, max_length=20)
    device_id: str = Field(min_length=20, max_length=20)
    name: str = ""
    project_id: str = "default"
    parent_id: str = ""
    gateway_host: str = ""
    gateway_port: int = 5060
    transport: Literal["UDP", "TCP", "udp", "tcp"] = "UDP"
    enabled: bool = True


class CameraStartPayload(BaseModel):
    camera_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
    name: str = Field(default="", max_length=128)
    source_type: Literal["rtsp", "file", "webcam"] = "rtsp"
    source_uri: str = Field(min_length=1, max_length=512)
    sample_every: int = Field(default=1, ge=1, le=30)
    environment: dict[str, Any] | None = None
    project_id: str = Field(default="default", max_length=64)


class CameraUpdatePayload(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    source_type: Literal["rtsp", "file", "webcam"] | None = None
    source_uri: str | None = Field(default=None, max_length=512)
    environment: dict[str, Any] | None = None
    project_id: str | None = Field(default=None, max_length=64)

class PersonnelIn(BaseModel):
    project_id: str = "default"
    name: str = Field(min_length=1, max_length=100)
    role_type: str = "worker"
    team: str = ""
    phone: str = ""
    id_card_last4: str = ""


class PersonnelUpdateIn(BaseModel):
    name: str | None = None
    role_type: str | None = None
    team: str | None = None
    phone: str | None = None
    id_card_last4: str | None = None
    status: Literal["active", "inactive"] | None = None


class CertificateIn(BaseModel):
    cert_type: str = "other"
    cert_no: str = ""
    issued_at: float | None = None
    expires_at: float | None = None
    note: str = ""


class TrainingIn(BaseModel):
    training_type: str = "three_level"
    title: str = ""
    trained_at: float | None = None
    trainer: str = ""
    hours: float = 0.0
    evidence_note: str = ""


class InspectionItemIn(BaseModel):
    criterion: str = Field(min_length=1, max_length=200)
    severity: Literal["minor", "major", "critical"] = "minor"
    result: Literal["pass", "fail", "na"] = "pass"
    action_taken: str = ""
    corrected_at: float | None = None
    note: str = ""


class InspectionIn(BaseModel):
    project_id: str = "default"
    title: str = Field(min_length=1, max_length=200)
    template_code: str = "general"
    inspector: str = ""
    location: str = ""
    items: list[InspectionItemIn] = Field(default_factory=list)
    signature: str = ""
    inspected_at: float | None = None


class HazardIn(BaseModel):
    project_id: str = "default"
    title: str = Field(min_length=1, max_length=200)
    category: str = ""
    likelihood: int = Field(default=3, ge=1, le=5)
    severity: int = Field(default=3, ge=1, le=5)
    controls: str = ""
    source_type: str = "manual"
    source_id: str = ""


class HazardUpdateIn(BaseModel):
    title: str | None = None
    category: str | None = None
    likelihood: int | None = Field(default=None, ge=1, le=5)
    severity: int | None = Field(default=None, ge=1, le=5)
    controls: str | None = None
    status: Literal["open", "controlled", "closed"] | None = None


class PermitIn(BaseModel):
    project_id: str = "default"
    permit_type: Literal["hot_work", "confined_space", "height", "lifting", "excavation", "electrical"]
    title: str = ""
    location: str = ""
    applicant: str = ""
    approver: str = ""
    valid_from: float | None = None
    valid_to: float | None = None
    conditions: str = ""


class PermitDecisionIn(BaseModel):
    decision: Literal["approve", "reject", "revoke"]
    approver: str = ""
    conditions: str | None = None


class IncidentIn(BaseModel):
    project_id: str = "default"
    title: str = Field(min_length=1, max_length=200)
    level: Literal["near_miss", "minor", "major", "fatal"] = "near_miss"
    location: str = ""
    occurred_at: float | None = None
    description: str = ""
    timeline: list[dict[str, Any]] = Field(default_factory=list)


class IncidentUpdateIn(BaseModel):
    title: str | None = None
    level: Literal["near_miss", "minor", "major", "fatal"] | None = None
    location: str | None = None
    description: str | None = None
    timeline: list[dict[str, Any]] | None = None
    root_cause: str | None = None
    corrective_actions: str | None = None
    status: Literal["open", "investigating", "closed"] | None = None


class ReminderDispatchIn(BaseModel):
    project_id: str | None = None
    days: int = Field(default=30, ge=1, le=365)
    dry_run: bool = False



class RegulatorySubmitIn(BaseModel):
    project_id: str | None = None
    dry_run: bool = False
