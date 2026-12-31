"""工程安全知识图谱：场景域—风险规则—告警—监测点—派单任务。

用 networkx 计算度中心性/PageRank，给图谱视图的“关键节点”排序。
"""
from __future__ import annotations

from typing import Any

import networkx as nx

from .domains import DomainRegistry

CATEGORIES = [
    {"name": "工程场景域", "itemStyle": {"color": "#1f6b4b"}},
    {"name": "风险规则", "itemStyle": {"color": "#d9480f"}},
    {"name": "告警事件", "itemStyle": {"color": "#c92a2a"}},
    {"name": "监测点位", "itemStyle": {"color": "#1c7ed6"}},
    {"name": "派单任务", "itemStyle": {"color": "#7048e8"}},
]
DEEP_PIT_RULES = {
    "intrusion": "人员进入机械旋转半径",
    "cross": "机械交叉作业间距不足",
    "ramp": "坡道行驶状态异常",
    "sensor": "监测读数异常/融合升级",
    "edge": "临边防护缺失/人员临边作业",
    "ppe": "个人防护违章",
    "surcharge": "坑边堆载超限/沉降融合",
    "rain": "暴雨工况地下水位骤升",
}


def build_graph(registry: DomainRegistry, store: Any, domain: str | None = None,
                dispatch_tasks: list[dict[str, Any]] | None = None,
                alerts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    g = nx.DiGraph()

    def add(node_id: str, category: int, label: str, **attrs: Any) -> None:
        g.add_node(node_id, category=category, label=label, **attrs)

    def connect(src: str, dst: str, relation: str) -> None:
        if src in g and dst in g:
            g.add_edge(src, dst, relation=relation)

    packs = registry.packs
    for pid, pack in packs.items():
        if domain and pid != domain:
            continue
        dod = f"domain:{pid}"
        add(dod, 0, pack.name, kind="domain", category_name=pack.category, description=pack.description)
        rule_defs: dict[str, str] = {}
        if pack.engine == "deep_pit":
            rule_defs.update({f"{pid}:{k}": v for k, v in DEEP_PIT_RULES.items()})
        else:
            for s in pack.sensors:
                rule_defs[f"{pid}:{s.get('kind')}"] = f"{s.get('label', s.get('kind'))}异常"
            for vr in pack.video_rules:
                rule_defs[f"{pid}:{vr.get('id')}"] = str(vr.get("title") or "视频违规")
        for rid, label in rule_defs.items():
            rnode = f"rule:{rid}"
            add(rnode, 1, label, kind="rule", rule=rid, domain=pid)
            connect(dod, rnode, "包含规则")

    # 路由层按 RBAC/项目可读范围过滤后传入 alerts；未传时保持旧的内部查询行为
    alerts = list(store.list_alerts()) if alerts is None else list(alerts)
    if domain:
        alerts = [a for a in alerts if (a.get("domain") or "deep_pit") == domain]
    alerts = alerts[:120]
    for a in alerts:
        adom = a.get("domain") or "deep_pit"
        anode = f"alert:{a['id']}"
        add(anode, 2, str(a.get("title") or a["id"]), kind="alert", alert_id=a["id"],
            domain=adom, severity=a.get("severity"), status=a.get("status"),
            status_label=a.get("status_label"), rule=a.get("rule"))
        rule_key = str(a.get("rule") or "")
        rnode = f"rule:{rule_key}" if ":" in rule_key else f"rule:{adom}:{rule_key}"
        if rnode not in g:
            rnode = f"rule:{adom}:{rule_key}"
            add(rnode, 1, str(a.get("title") or rule_key), kind="rule", rule=rule_key, domain=adom)
            connect(f"domain:{adom}", rnode, "包含规则")
        connect(f"domain:{adom}", anode, "产生告警")
        connect(rnode, anode, "触发")
        ev = a.get("evidence") or {}
        sid = ev.get("sensor_id")
        if sid:
            snode = f"sensor:{sid}"
            if snode not in g:
                add(snode, 3, str(sid), kind="sensor", sensor_id=sid, domain=adom,
                    sensor_kind=ev.get("kind"), unit=ev.get("unit"))
                connect(f"domain:{adom}", snode, "布设测点")
            connect(anode, snode, "证据来自")

    for t in (dispatch_tasks or []):
        if domain:
            alert = store.get_alert(t["alert_id"])
            if not alert or (alert.get("domain") or "deep_pit") != domain:
                continue
        tnode = f"task:{t['id']}"
        add(tnode, 4, str(t.get("assignee") or t["id"]), kind="task", task_id=t["id"],
            alert_id=t.get("alert_id"), status=t.get("status"), due_minutes=t.get("due_minutes"))
        connect(f"alert:{t['alert_id']}", tnode, "派单")

    degree = nx.degree_centrality(g) if g.number_of_nodes() else {}
    try:
        pagerank = nx.pagerank(g) if g.number_of_edges() else {}
    except Exception:  # noqa: BLE001
        pagerank = {}
    max_rank = max(pagerank.values()) if pagerank else 1.0
    nodes: list[dict[str, Any]] = []
    for node_id, data in g.nodes(data=True):
        score = float(pagerank.get(node_id, 0.0) / max_rank) if max_rank else 0.0
        centrality = float(degree.get(node_id, 0.0))
        size = 54 if data.get("kind") == "domain" else 40 if data.get("kind") == "rule" else 30 if data.get("kind") == "alert" else 24
        size += int(centrality * 28)
        nodes.append({
            "id": node_id, "name": data.get("label", node_id), "category": data.get("category", 0),
            "symbolSize": size, "kind": data.get("kind"),
            "value": round(score, 4), "centrality": round(centrality, 4),
            "domain": data.get("domain"), "alert_id": data.get("alert_id"),
            "sensor_id": data.get("sensor_id"), "task_id": data.get("task_id"),
            "severity": data.get("severity"), "status": data.get("status"),
        })
    links = [
        {"source": u, "target": v, "relation": d.get("relation", ""), "value": 1}
        for u, v, d in g.edges(data=True)
    ]
    counts = {c["name"]: 0 for c in CATEGORIES}
    for n in nodes:
        cat = CATEGORIES[n["category"]]["name"]
        counts[cat] = counts.get(cat, 0) + 1
    top = sorted(nodes, key=lambda n: n["centrality"], reverse=True)[:6]
    return {
        "nodes": nodes, "links": links, "categories": CATEGORIES,
        "summary": {
            "nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
            "counts": counts,
            "high_risk_alerts": sum(1 for a in alerts if a.get("severity") == "high"),
            "active_alerts": sum(1 for a in alerts if a.get("status") != "closed"),
            "top_nodes": [{"id": n["id"], "name": n["name"], "kind": n["kind"], "centrality": n["centrality"]} for n in top],
        },
    }
