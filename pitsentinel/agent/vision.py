"""可选多模态关键帧复核：OpenAI-compatible VLM 适配。

没有配置模型、或告警没有保存关键帧时，明确返回 degraded=true，不伪造复核结果。
"""
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any

import httpx

from .config import AgentSettings


class VisionInspector:
    def __init__(self, settings: AgentSettings) -> None:
        self.settings = settings

    @property
    def configured(self) -> bool:
        return self.settings.vlm_configured

    async def inspect_alert_frame(self, alert: dict[str, Any], question: str = "") -> dict[str, Any]:
        if not self.configured:
            return {"degraded": True, "configured": False, "reason": "未配置多模态模型 PITSENTINEL_VLM_MODEL"}
        evidence = alert.get("evidence") or {}
        image_path = evidence.get("image_path") or evidence.get("snapshot_path")
        if not image_path or not Path(str(image_path)).is_file():
            return {"degraded": True, "configured": True, "reason": "该告警未保存关键帧证据，接入证据片段后可用"}
        path = Path(str(image_path))
        mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        prompt = question.strip() or (
            f"请复核这条深基坑告警：{alert.get('title', '')} {alert.get('detail', '')}。"
            "只根据画面回答：是否有人员/机械/车辆，是否存在明显违规，是否可能是误报，并给出一句话依据。"
        )
        payload = {
            "model": self.settings.vlm_model,
            "temperature": 0.1,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ],
            }],
        }
        headers = {"Authorization": f"Bearer {self.settings.vlm_api_key}"}
        url = self.settings.vlm_base_url.rstrip("/") + "/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code >= 400:
                return {"degraded": True, "configured": True, "reason": f"VLM 上游返回 HTTP {resp.status_code}"}
            data = resp.json()
            text = data["choices"][0]["message"].get("content", "")
            return {"degraded": False, "configured": True, "review": text, "image": path.name}
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            return {"degraded": True, "configured": True, "reason": f"VLM 调用失败：{type(exc).__name__}"}