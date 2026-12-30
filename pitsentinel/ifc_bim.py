"""R-19 真实 IFC（Industry Foundation Classes）STEP 文本解析器。

不依赖重型 BIM 库，直接解析 IFC2X3/IFC4 STEP 实体，抽取空间层级（项目/建筑/楼层/空间）
与主要工程构件（墙、板、梁、柱、桩、基础、支撑等），生成与 BIM 构件台账兼容的条目。
边界：只读取几何元数据（GlobalId/名称/类型/所属楼层），不做三维几何重建与坐标变换。
"""
from __future__ import annotations

import re
from typing import Any

ENTITY_RE = re.compile(r"#(\d+)\s*=\s*([A-Z][A-Z0-9_]*)\s*\((.*?)\)\s*;", re.S)
SCHEMA_RE = re.compile(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", re.I)

SPATIAL_CLASSES = {"IFCPROJECT": "项目", "IFCSITE": "场地", "IFCBUILDING": "建筑", "IFCBUILDINGSTOREY": "楼层", "IFCSPACE": "空间"}
COMPONENT_CATEGORIES = {
    "IFCWALL": "支护结构", "IFCWALLSTANDARDCASE": "支护结构", "IFCCURTAINWALL": "围护构件",
    "IFCSLAB": "结构板", "IFCBEAM": "梁", "IFCCOLUMN": "柱", "IFCPILE": "桩基", "IFCFOOTING": "基础",
    "IFCPLATE": "支撑构件", "IFCMEMBER": "支撑构件", "IFCREINFORCINGBAR": "钢筋",
    "IFCBUILDINGELEMENTPROXY": "其他构件", "IFCDOOR": "围护构件", "IFCWINDOW": "围护构件",
    "IFCROOF": "屋盖", "IFCSTAIR": "楼梯", "IFCRAMP": "坡道", "IFCRAILING": "临边防护",
}
MAX_IFC_CHARS = 5_000_000


def _split_args(body: str) -> list[str]:
    args: list[str] = []
    buf: list[str] = []
    depth = 0
    quote = False
    i = 0
    while i < len(body):
        ch = body[i]
        if quote:
            if ch == "'":
                if i + 1 < len(body) and body[i + 1] == "'":
                    buf.append("''")
                    i += 2
                    continue
                quote = False
            buf.append(ch)
        elif ch == "'":
            quote = True
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            args.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    args.append("".join(buf).strip())
    return args


def _str_arg(arg: str) -> str:
    a = (arg or "").strip()
    if len(a) >= 2 and a[0] == "'" and a[-1] == "'":
        return a[1:-1].replace("''", "'")
    return ""


def _ref(arg: str) -> int | None:
    m = re.search(r"#(\d+)", arg or "")
    return int(m.group(1)) if m else None


def _ref_list(arg: str) -> list[int]:
    return [int(x) for x in re.findall(r"#(\d+)", arg or "")]


def parse_ifc_text(text: str) -> dict[str, Any]:
    """解析 IFC STEP 文本，返回统计与构件列表；格式非法时抛出 ValueError。"""
    raw = str(text or "")
    if not raw.strip():
        raise ValueError("IFC 文本为空")
    if len(raw) > MAX_IFC_CHARS:
        raise ValueError("IFC 文件超过 5MB 文本限制")
    if "ISO-10303-21" not in raw.upper() and "FILE_SCHEMA" not in raw.upper():
        raise ValueError("不是有效的 IFC STEP 文件（缺少 ISO-10303-21 / FILE_SCHEMA）")
    schema_m = SCHEMA_RE.search(raw)
    schema = schema_m.group(1).strip() if schema_m else "IFC4"
    entities: dict[int, tuple[str, list[str]]] = {}
    for num, cls, body in ENTITY_RE.findall(raw):
        entities[int(num)] = (cls.upper(), _split_args(body))
    if not entities:
        raise ValueError("IFC 文件中没有可解析的实体")

    parent: dict[int, int] = {}
    for num, (cls, args) in entities.items():
        if cls == "IFCRELCONTAINEDINSPATIALSTRUCTURE" and len(args) >= 6:
            rel = _ref(args[5])
            if rel is not None:
                for child in _ref_list(args[4]):
                    parent[child] = rel
        elif cls == "IFCRELAGGREGATES" and len(args) >= 6:
            rel = _ref(args[4])
            if rel is not None:
                for child in _ref_list(args[5]):
                    parent[child] = rel
        elif cls == "IFCRELFILLSELEMENT" and len(args) >= 9:
            rel = _ref(args[8])
            if rel is not None:
                for child in _ref_list(args[7]):
                    parent.setdefault(child, rel)

    def entity_name(num: int) -> str:
        cls, args = entities.get(num, ("", []))
        if cls == "IFCPROJECT" and len(args) > 2:
            return _str_arg(args[2])
        if cls in SPATIAL_CLASSES and len(args) > 2:
            return _str_arg(args[2])
        if len(args) > 2:
            return _str_arg(args[2])
        return ""

    def resolve_space(num: int) -> tuple[str, str]:
        """返回 (楼层名, 空间名)。"""
        cur: int | None = num
        storey, space = "", ""
        seen: set[int] = set()
        while cur is not None and cur not in seen:
            seen.add(cur)
            cls, args = entities.get(cur, ("", []))
            if cls == "IFCBUILDINGSTOREY" and not storey:
                storey = _str_arg(args[2]) if len(args) > 2 else ""
            elif cls == "IFCSPACE" and not space:
                space = _str_arg(args[2]) if len(args) > 2 else ""
            cur = parent.get(cur)
        return storey, space

    project_name, building_name = "", ""
    storeys: list[str] = []
    for num, (cls, args) in entities.items():
        if cls == "IFCPROJECT" and not project_name and len(args) > 2:
            project_name = _str_arg(args[2])
        elif cls == "IFCBUILDING" and not building_name and len(args) > 2:
            building_name = _str_arg(args[2])
        elif cls == "IFCBUILDINGSTOREY" and len(args) > 2:
            nm = _str_arg(args[2])
            if nm and nm not in storeys:
                storeys.append(nm)

    components: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    used_ids: set[str] = set()
    for num, (cls, args) in entities.items():
        if cls not in COMPONENT_CATEGORIES:
            continue
        global_id = _str_arg(args[0]) if args else ""
        name = entity_name(num) or f"{cls.title()} #{num}"
        object_type = _str_arg(args[4]) if len(args) > 4 else ""
        storey, space = resolve_space(num)
        if not storey:
            storey = "未分层"
        cid = global_id or f"{cls}-{num}"
        if cid in used_ids:
            cid = f"{cid}-{num}"
        used_ids.add(cid)
        counts[cls] = counts.get(cls, 0) + 1
        components.append({
            "component_id": cid, "global_id": global_id, "name": name,
            "category": COMPONENT_CATEGORIES[cls], "ifc_class": cls.title(),
            "storey": storey, "space": space, "object_type": object_type,
            "source": "ifc", "sensor_ids": [], "camera_ids": [], "risk_rules": [],
        })
    components.sort(key=lambda c: (c["category"], c["storey"], c["name"]))
    return {
        "schema": schema, "project_name": project_name or "未命名项目", "building_name": building_name,
        "storeys": storeys, "entity_count": len(entities), "component_count": len(components),
        "counts": counts, "components": components,
    }