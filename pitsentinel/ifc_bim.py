"""R-19 真实 IFC（Industry Foundation Classes）解析器（基于 ifcopenshell）。

使用开源 ifcopenshell 解析 IFC2X3/IFC4/IFC4X3 STEP 文件，抽取空间层级（项目/建筑/楼层/空间）
与主要工程构件（墙、板、梁、柱、桩、基础、支撑等），生成与 BIM 构件台账兼容的条目。
仅读取几何元数据（GlobalId/名称/类型/所属楼层），不做三维几何重建与坐标变换。
"""
from __future__ import annotations

from typing import Any

import ifcopenshell
import ifcopenshell.util.element as ifc_element

MAX_IFC_CHARS = 5_000_000

COMPONENT_CATEGORIES = {
    "IFCWALL": "支护结构", "IFCWALLSTANDARDCASE": "支护结构", "IFCCURTAINWALL": "围护构件",
    "IFCSLAB": "结构板", "IFCBEAM": "梁", "IFCCOLUMN": "柱", "IFCPILE": "桩基", "IFCFOOTING": "基础",
    "IFCPLATE": "支撑构件", "IFCMEMBER": "支撑构件", "IFCREINFORCINGBAR": "钢筋",
    "IFCBUILDINGELEMENTPROXY": "其他构件", "IFCDOOR": "围护构件", "IFCWINDOW": "围护构件",
    "IFCROOF": "屋盖", "IFCSTAIR": "楼梯", "IFCRAMP": "坡道", "IFCRAILING": "临边防护",
}


def _escape_step_unicode(text: str) -> str:
    """把 STEP 字符串字面量里的非 ASCII 字符编码为 ISO 10303-21 \\X2\\...\\X0\\ 转义。

    真实 IFC 导出器都用 \\X2\\ 转义中文；但手写/测试样例常直接放 UTF-8 中文，
    ifcopenshell 按 ISO-8859-1 解析会丢字符，这里在交给 ifcopenshell 前规范化。
    """
    out: list[str] = []
    in_string = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            if in_string and i + 1 < n and text[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            in_string = not in_string
            out.append(ch)
            i += 1
            continue
        if in_string and ord(ch) > 127:
            j = i + 1
            while j < n and ord(text[j]) > 127:
                j += 1
            chunk = text[i:j].encode("utf-16-be").hex().upper()
            out.append(f"\\X2\\{chunk}\\X0\\")
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _ensure_step_header(raw: str) -> str:
    """ifcopenshell 需要完整 HEADER（FILE_DESCRIPTION/FILE_NAME）；最小测试样例缺省时补齐默认头。"""
    upper = raw.upper()
    if "FILE_DESCRIPTION" not in upper:
        head = raw.find("HEADER;")
        if head >= 0:
            insert_at = head + len("HEADER;")
            raw = raw[:insert_at] + "\nFILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');" + raw[insert_at:]
    upper = raw.upper()
    if "FILE_NAME" not in upper:
        idx = raw.upper().find("FILE_SCHEMA")
        if idx >= 0:
            raw = raw[:idx] + "FILE_NAME('upload.ifc','1970-01-01T00:00:00',(''),(''),'','','');\n" + raw[idx:]
    return raw


def _entity_name(entity: Any) -> str:
    name = getattr(entity, "Name", None)
    if name is None:
        return ""
    return str(name).strip()


def _container_names(entity: Any) -> tuple[str, str]:
    """返回 (楼层名, 空间名)；优先用 ifcopenshell 的容器关系解析。"""
    storey, space = "", ""
    cur = entity
    seen: set[int] = set()
    while cur is not None:
        try:
            cur_id = int(cur.id())
        except Exception:  # noqa: BLE001
            break
        if cur_id in seen:
            break
        seen.add(cur_id)
        cls = str(cur.is_a() or "").upper()
        if cls == "IFCBUILDINGSTOREY" and not storey:
            storey = _entity_name(cur)
        elif cls == "IFCSPACE" and not space:
            space = _entity_name(cur)
        try:
            cur = ifc_element.get_container(cur)
        except Exception:  # noqa: BLE001
            break
    return storey, space


def parse_ifc_text(text: str) -> dict[str, Any]:
    """解析 IFC STEP 文本，返回统计与构件列表；格式非法时抛出 ValueError。"""
    raw = str(text or "")
    if not raw.strip():
        raise ValueError("IFC 文本为空")
    if len(raw) > MAX_IFC_CHARS:
        raise ValueError("IFC 文件超过 5MB 文本限制")
    upper = raw.upper()
    if "ISO-10303-21" not in upper and "FILE_SCHEMA" not in upper:
        raise ValueError("不是有效的 IFC STEP 文件（缺少 ISO-10303-21 / FILE_SCHEMA）")
    try:
        ifc = ifcopenshell.file.from_string(_escape_step_unicode(_ensure_step_header(raw)))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"IFC 文件解析失败：{type(exc).__name__}") from exc

    try:
        schema = str(ifc.schema or "IFC4")
    except Exception as exc:  # noqa: BLE001
        raise ValueError("不是有效的 IFC STEP 文件（schema 无法加载）") from exc
    projects: list[Any] = list(ifc.by_type("IfcProject") or [])
    buildings: list[Any] = list(ifc.by_type("IfcBuilding") or [])
    project_name = _entity_name(projects[0]) if projects else ""
    building_name = _entity_name(buildings[0]) if buildings else ""

    storeys: list[str] = []
    for storey in ifc.by_type("IfcBuildingStorey") or []:
        nm = _entity_name(storey)
        if nm and nm not in storeys:
            storeys.append(nm)

    components: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    used_ids: set[str] = set()
    for entity in ifc:
        cls = str(entity.is_a() or "").upper()
        if cls not in COMPONENT_CATEGORIES:
            continue
        global_id = str(getattr(entity, "GlobalId", "") or "").strip()
        name = _entity_name(entity) or f"{cls.title()} #{entity.id()}"
        object_type = str(getattr(entity, "ObjectType", "") or "")
        storey_name, space_name = _container_names(entity)
        if not storey_name:
            storey_name = "未分层"
        cid = global_id or f"{cls}-{entity.id()}"
        if cid in used_ids:
            cid = f"{cid}-{entity.id()}"
        used_ids.add(cid)
        counts[cls] = counts.get(cls, 0) + 1
        components.append({
            "component_id": cid, "global_id": global_id, "name": name,
            "category": COMPONENT_CATEGORIES[cls], "ifc_class": cls.title(),
            "storey": storey_name, "space": space_name, "object_type": object_type,
            "source": "ifc", "sensor_ids": [], "camera_ids": [], "risk_rules": [],
        })
    components.sort(key=lambda c: (c["category"], c["storey"], c["name"]))
    return {
        "schema": schema, "project_name": project_name or "未命名项目", "building_name": building_name,
        "storeys": storeys, "entity_count": sum(1 for _ in ifc), "component_count": len(components),
        "counts": counts, "components": components,
    }
