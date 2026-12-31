#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""graph-spec local storage CLI.

Stores a project requirement graph in .graph-spec/graph.json.
AI reads/writes the graph only through this script; each node stores its own
test items in the `tests` field; the HTTP viewer lets the user toggle review
status, while test status is written by AI through set-test.
"""
import argparse
import hashlib
import json
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

DEFAULT_GRAPH = Path(".graph-spec") / "graph.json"
TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "viewer_template.html"

TYPE_PREFIX = {
    "feature": "F",
    "page": "P",
    "controller": "C",
    "service": "S",
    "table": "DB",
}
TYPE_LABEL = {
    "feature": "功能",
    "page": "页面",
    "controller": "控制器",
    "service": "后台服务",
    "table": "数据库表",
}
STATE_LABEL = {"proposed": "未审核", "confirmed": "已审核", "needs_review": "需复核"}
TEST_LABEL = {"pending": "未测", "pass": "测试通过", "fail": "测试不通过"}
DIFF_FIELDS = ("title", "content", "summary", "tests", "notes", "questions")

# 只服务 Web 开发的需求图：
# 顶层（无父节点）只允许 feature，可有多个根；
# feature -> page / controller / table / service；
# page -> page（子页面）/ controller；
# service -> feature / service；
# table 必须直接挂 feature；controller / table 无子节点。
# 每个节点可在自身 tests 字段写自己的可验证测试项；没有就不写。
ALLOWED_CHILDREN = {
    "feature": {"page", "controller", "table", "service"},
    "page": {"page", "controller"},
    "controller": set(),
    "service": {"feature", "service"},
    "table": set(),
}
# 节点连接（父子包含 + link 引用）允许的类型矩阵（双向校验）：
# feature 可连任意类型；page 只能连 feature/page/controller；
# controller 只能连 feature/page/service；service 可连 feature/service/controller/table；
# table 只能连 feature/service（table 必须直接挂 feature，可被 service 引用）。
CONNECT_ALLOWED = {
    "feature": {"feature", "page", "controller", "service", "table"},
    "page": {"feature", "page", "controller"},
    "controller": {"feature", "page", "service"},
    "service": {"feature", "service", "controller", "table"},
    "table": {"feature", "service"},
}
TOP_LEVEL_TYPES = {"feature"}


def connection_allowed(a, b):
    return b in CONNECT_ALLOWED.get(a, set()) and a in CONNECT_ALLOWED.get(b, set())


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def fail(msg):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(1)


def graph_path(args):
    return Path(args.graph).expanduser().resolve()


def load_graph(path):
    if not path.exists():
        fail(f"找不到图文件：{path}。先运行 init。")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        fail(f"图文件读取失败：{exc}")
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("project"), dict)
        or not isinstance(data.get("nodes"), list)
        or not isinstance(data.get("links"), list)
    ):
        fail("图文件格式不正确：需要包含 project、nodes、links")
    return data


def save_graph(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    data["project"]["updated_at"] = now()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def node_map(data):
    return {n["id"]: n for n in data["nodes"]}


def children_of(data, node_id):
    return sorted(
        [n for n in data["nodes"] if n.get("parent") == node_id],
        key=lambda n: (n.get("created_at", ""), n.get("id", "")),
    )


def descendants(data, node_id):
    result = []
    for child in children_of(data, node_id):
        result.append(child)
        result.extend(descendants(data, child["id"]))
    return result


def path_to(data, node):
    nm = node_map(data)
    chain = []
    cur = node
    seen = set()
    while cur and cur["id"] not in seen:
        seen.add(cur["id"])
        chain.append({"id": cur["id"], "title": cur["title"], "type": cur["type"]})
        pid = cur.get("parent")
        cur = nm.get(pid) if pid else None
    return list(reversed(chain))


def next_id(data, node_type):
    prefix = TYPE_PREFIX[node_type]
    max_no = 0
    for n in data["nodes"]:
        m = None
        nid = n.get("id", "")
        if nid.startswith(prefix + "-"):
            tail = nid.split("-", 1)[1]
            if tail.isdigit():
                m = int(tail)
        if m is not None and m > max_no:
            max_no = m
    return f"{prefix}-{max_no + 1:02d}"


def node_brief(n):
    return {
        "id": n["id"],
        "type": n["type"],
        "title": n["title"],
        "parent": n.get("parent"),
        "state": n.get("state", "proposed"),
        "test_status": n.get("test_status", "pending"),
    }


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


# ---------------- commands ----------------

def cmd_init(args):
    path = graph_path(args)
    if path.exists() and not args.force:
        fail(f"图文件已存在：{path}。如需重建请加 --force。")
    ts = now()
    features = [p.strip() for p in (args.features or "").split(",") if p.strip()]
    if not features:
        fail("init 必须用 --features 指定至少一个顶层功能节点：根节点就是功能，可以建多个。")
    nodes = []
    for i, title in enumerate(features, 1):
        nodes.append(
            {
                "id": f"F-{i:02d}",
                "type": "feature",
                "title": title,
                "parent": None,
                "state": "proposed",
                "content": "",
                "summary": "",
                "tests": "",
                "notes": "",
                "questions": "",
                "decision": "",
                "test_status": "pending",
                "test_note": "",
                "created_at": ts,
                "updated_at": ts,
            }
        )
    data = {
        "project": {
            "title": args.title.strip() or "未命名项目",
            "scope": (args.scope or "").strip(),
            "created_at": ts,
            "updated_at": ts,
        },
        "nodes": nodes,
        "links": [],
    }
    save_graph(path, data)
    emit({"graph": str(path), "roots": [node_brief(n) for n in nodes]})
    print(f"已创建图：{path}（{len(nodes)} 个顶层功能根节点）", file=sys.stderr)


def cmd_add_node(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    parent_id = (args.parent or "").strip()
    if not parent_id:
        if args.type not in TOP_LEVEL_TYPES:
            fail("只有 feature 可以作为顶层根节点（根节点就是功能，可有多个）；feature 下可挂 page/controller/table/service，page 下可挂 page/controller，service 下可挂 feature/service，controller/table 无子节点；测试项写在节点自己的 tests 字段里")
        parent_id = None
    else:
        if parent_id not in nm:
            fail(f"父节点不存在：{parent_id}")
        parent = nm[parent_id]
        ptype = parent["type"]
        if args.type not in ALLOWED_CHILDREN.get(ptype, set()):
            allowed = ", ".join(sorted(ALLOWED_CHILDREN.get(ptype, set()))) or "无"
            fail(f"不能把 {args.type} 加到 {parent_id}({ptype}) 下；允许的子节点类型：{allowed}")
    if not args.title.strip():
        fail("title 不能为空")
    nid = args.id.strip() if args.id else next_id(data, args.type)
    if not nid or not nid[0].isalpha():
        fail("非法节点 ID：只能以字母开头，可使用字母/数字/连字符")
    if nid in nm:
        fail(f"节点 ID 已存在：{nid}")
    ts = now()
    node = {
        "id": nid,
        "type": args.type,
        "title": args.title.strip(),
        "parent": parent_id,
        "state": "proposed",
        "content": args.content or "",
        "summary": args.summary or "",
        "tests": args.tests or "",
        "notes": args.notes or "",
        "questions": args.questions or "",
        "decision": "",
        "test_status": "pending",
        "test_note": "",
        "created_at": ts,
        "updated_at": ts,
    }
    data["nodes"].append(node)
    save_graph(path, data)
    candidates = neighbor_info(data, nid).get("candidate_ids", [])
    emit({
        "added": node,
        "path": path_to(data, node),
        "neighbors_check": {
            "command": f"graph.py neighbors --id {nid}",
            "candidate_ids": candidates,
            "reminder": "节点正文只写本节点职责，不描述其他节点任务；新增节点后请检查上游/下游/关联节点，判断哪些已审核节点需要 reopen-node 设为需复核，并在回复中说明。",
        },
    })


def neighbor_info(data, node_id):
    """Query upstream (ancestors), downstream (descendants) and linked nodes for AI judgement."""
    nm = node_map(data)
    node = nm[node_id]
    upstream = []
    seen = set()
    cur_id = node.get("parent")
    while cur_id and cur_id in nm and cur_id not in seen:
        seen.add(cur_id)
        cur = nm[cur_id]
        item = node_brief(cur)
        item["depth"] = len(upstream) + 1
        upstream.append(item)
        cur_id = cur.get("parent")

    downstream = []
    children = []
    seen_d = set()

    def walk_desc(nid, depth):
        for c in children_of(data, nid):
            if c["id"] in seen_d:
                continue
            seen_d.add(c["id"])
            if depth == 1:
                children.append(node_brief(c))
            item = node_brief(c)
            item["depth"] = depth
            item["parent"] = c.get("parent")
            downstream.append(item)
            walk_desc(c["id"], depth + 1)

    walk_desc(node_id, 1)

    linked = []
    for l in data["links"]:
        if l.get("from") == node_id:
            other_id, direction = l.get("to"), "outgoing"
        elif l.get("to") == node_id:
            other_id, direction = l.get("from"), "incoming"
        else:
            continue
        other = nm.get(other_id)
        if not other:
            continue
        item = node_brief(other)
        item.update({
            "link_id": l.get("id", ""),
            "relation_type": l.get("type", ""),
            "direction": direction,
            "label": l.get("label", ""),
        })
        linked.append(item)

    candidate_ids = []
    confirmed_candidates = []
    for item in upstream + downstream + linked:
        if item["id"] not in candidate_ids:
            candidate_ids.append(item["id"])
            if item.get("state") == "confirmed":
                confirmed_candidates.append(item["id"])
    return {
        "node": node_brief(node),
        "upstream": upstream,
        "children": children,
        "downstream": downstream,
        "linked": linked,
        "candidate_ids": candidate_ids,
        "confirmed_candidates": confirmed_candidates,
    }


def cmd_neighbors(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    if args.id not in nm:
        fail(f"节点不存在：{args.id}")
    emit(neighbor_info(data, args.id))


def reset_self_for_revision(data, start_id, old_state):
    """Only the revised node itself is reset; related upstream/downstream nodes are left to AI judgement."""
    nm = node_map(data)
    node = nm[start_id]
    node["state"] = "needs_review" if old_state != "proposed" else "proposed"
    test_reset = []
    if node.get("test_status", "pending") != "pending" or node.get("test_note"):
        node["test_status"] = "pending"
        node["test_note"] = ""
        test_reset.append(start_id)
    return [start_id], test_reset


def capture_previous(node, old_values, actual_changes, old_state):
    """Keep the pre-revision values for reviewed nodes until the user reviews again.

    Only fields that actually changed are snapshotted; repeated edits before the
    next review keep the earliest value, and fields reverted to the original are
    removed. Confirming the node deletes the whole `previous` snapshot.
    """
    previous = node.get("previous")
    previous = dict(previous) if isinstance(previous, dict) else {}
    if old_state in ("confirmed", "needs_review") or previous:
        for field in actual_changes:
            if field not in previous:
                previous[field] = old_values[field]
    for field in list(previous):
        if node.get(field, "") == previous[field]:
            del previous[field]
    if previous:
        node["previous"] = previous
    else:
        node.pop("previous", None)


def cmd_update_node(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    if args.id not in nm:
        fail(f"节点不存在：{args.id}")
    node = nm[args.id]
    changes = {}
    for field in DIFF_FIELDS:
        val = getattr(args, field, None)
        if val is not None:
            changes[field] = val.strip() if field == "title" else val
    clear_decision = bool(getattr(args, "clear_decision", False))
    has_decision = bool((node.get("decision") or "").strip())
    decision_cleared = clear_decision and has_decision
    if clear_decision and not has_decision and not changes:
        fail("该节点没有可清空的 decision")
    if not changes and not decision_cleared:
        fail("没有要修改的字段")
    if "title" in changes and not changes["title"]:
        fail("title 不能为空")
    # Clearing an adopted decision alone is bookkeeping, not a design revision:
    # it needs no --approved and keeps review/test state and previous untouched.
    if changes and node.get("state") == "confirmed" and not args.approved:
        fail(
            f"节点 {node['id']} 已审核，修改已审核节点必须带 --approved。预计影响不超过 10 个节点的小范围修改可直接带 --approved 执行；影响超过 10 个节点时，先向用户说明范围并取得明确确认后再执行。"
        )
    review_reset, test_reset = [], []
    if changes:
        old_state = node.get("state", "proposed")
        old_values = {field: node.get(field, "") for field in changes}
        actual_changes = {field: value for field, value in changes.items() if old_values[field] != value}
        for k, v in changes.items():
            node[k] = v
        capture_previous(node, old_values, actual_changes, old_state)
        # Only reset this node itself; AI decides manually which related nodes to reopen.
        review_reset, test_reset = reset_self_for_revision(data, args.id, old_state)
    if decision_cleared:
        node["decision"] = ""
    node["updated_at"] = now()
    save_graph(path, data)
    ninfo = neighbor_info(data, args.id)
    result = {
        "updated": node,
        "changes": changes,
        "decision_cleared": decision_cleared,
        "previous": node.get("previous", {}),
        "review_reset": review_reset,
        "test_reset": test_reset,
    }
    if changes:
        result["neighbors_check"] = {
            "command": f"graph.py neighbors --id {args.id}",
            "candidate_ids": ninfo["candidate_ids"],
            "confirmed_candidates": ninfo["confirmed_candidates"],
            "reminder": "节点正文只写本节点职责，不描述其他节点任务。请立即检查上下游与关联节点，逐个判断是否需要 reopen-node 设为需复核（测试受影响则 set-test --status pending），并在回复中说明原因。",
        }
    emit(result)


def cmd_confirm_node(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    if args.id not in nm:
        fail(f"节点不存在：{args.id}")
    node = nm[args.id]
    node["state"] = "confirmed"
    node.pop("previous", None)
    node["updated_at"] = now()
    save_graph(path, data)
    emit({"confirmed": node})


def cmd_reopen_node(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    if args.id not in nm:
        fail(f"节点不存在：{args.id}")
    node = nm[args.id]
    node["state"] = "needs_review"
    node["updated_at"] = now()
    save_graph(path, data)
    emit({"needs_review": node})


def cmd_set_test(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    if args.id not in nm:
        fail(f"节点不存在：{args.id}")
    if args.status not in ("pending", "pass", "fail"):
        fail("--status 只能是 pending / pass / fail")
    node = nm[args.id]
    node["test_status"] = args.status
    node["test_note"] = (args.note or "").strip() if args.status != "pending" else ""
    node["updated_at"] = now()
    save_graph(path, data)
    emit({"test_updated": node})


def cmd_link(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    if args.from_id not in nm or args.to_id not in nm:
        fail("link 的 from/to 节点必须存在")
    if args.from_id == args.to_id:
        fail("不能把节点链接到自己")
    from_node, to_node = nm[args.from_id], nm[args.to_id]
    if not connection_allowed(from_node["type"], to_node["type"]):
        allowed = ", ".join(sorted(CONNECT_ALLOWED.get(from_node["type"], set())))
        fail(
            f"不允许连接 {from_node['type']}({args.from_id}) 与 {to_node['type']}({args.to_id})；"
            f"{from_node['type']} 节点只能连接：{allowed}"
        )
    if args.type not in ("depends", "constrains", "relates"):
        fail("link type 只能是 depends / constrains / relates")
    for l in data["links"]:
        if l["from"] == args.from_id and l["to"] == args.to_id and l["type"] == args.type and l.get("label", "") == (args.label or ""):
            emit({"link": l, "already_exists": True})
            return
    link = {
        "id": f"L-{len(data['links']) + 1:02d}",
        "from": args.from_id,
        "to": args.to_id,
        "type": args.type,
        "label": args.label or "",
        "created_at": now(),
    }
    data["links"].append(link)
    save_graph(path, data)
    emit({"link": link})


def cmd_unlink(args):
    path = graph_path(args)
    data = load_graph(path)
    before = len(data["links"])
    kept = []
    removed = 0
    for l in data["links"]:
        match = l["from"] == args.from_id and l["to"] == args.to_id
        if args.type:
            match = match and l["type"] == args.type
        if match:
            removed += 1
        else:
            kept.append(l)
    data["links"] = kept
    save_graph(path, data)
    emit({"removed": removed, "remaining": len(data["links"]), "before": before})


def cmd_remove_node(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    if args.id not in nm:
        fail(f"节点不存在：{args.id}")
    targets = [nm[args.id]] + descendants(data, args.id)
    ids = [n["id"] for n in targets]
    confirmed = [i for i in ids if nm[i].get("state") == "confirmed"]
    if confirmed and not args.approved:
        fail(
            "以下待删节点已审核，删除已审核节点必须带 --approved。预计影响不超过 10 个节点的小范围修改可直接带 --approved 执行；影响超过 10 个节点时，先向用户说明范围并取得明确确认后再执行："
            + ", ".join(confirmed)
        )
    data["nodes"] = [n for n in data["nodes"] if n["id"] not in ids]
    data["links"] = [l for l in data["links"] if l["from"] not in ids and l["to"] not in ids]
    save_graph(path, data)
    emit({
        "removed": ids,
        "reminder": "删除后请检查剩余的上游/下游/关联节点，判断是否需要 reopen-node 设为需复核。",
    })


def has_content(n):
    return bool((n.get("content") or "").strip())


def has_tests(n):
    return bool((n.get("tests") or "").strip())


def coverage_data(data):
    nodes = data["nodes"]
    features = [n for n in nodes if n["type"] == "feature"]
    pages = [n for n in nodes if n["type"] == "page"]
    controllers = [n for n in nodes if n["type"] == "controller"]
    services = [n for n in nodes if n["type"] == "service"]
    tables = [n for n in nodes if n["type"] == "table"]

    kids_by = {}
    for n in nodes:
        pid = n.get("parent")
        if pid:
            kids_by.setdefault(pid, []).append(n)

    def item(n):
        return {"id": n["id"], "title": n["title"]}

    features_without_content = [item(n) for n in features if not has_content(n)]
    features_without_children = [
        item(n) for n in features
        if not n.get("parent") and not kids_by.get(n["id"])
    ]
    pages_without_content = [item(n) for n in pages if not has_content(n)]
    pages_without_controllers = [
        item(n) for n in pages
        if not any(c["type"] in ("controller", "page") for c in kids_by.get(n["id"], []))
    ]
    controllers_without_content = [item(n) for n in controllers if not has_content(n)]
    services_without_content = [item(n) for n in services if not has_content(n)]
    tables_without_fields = [item(n) for n in tables if not has_content(n)]

    unconfirmed = [
        {"id": n["id"], "type": n["type"], "title": n["title"], "state": n.get("state")}
        for n in nodes
        if n.get("state") != "confirmed"
    ]
    counts = {
        "nodes": len(nodes),
        "features": len(features),
        "pages": len(pages),
        "controllers": len(controllers),
        "services": len(services),
        "tables": len(tables),
        "with_tests": sum(1 for n in nodes if has_tests(n)),
        "proposed": sum(1 for n in nodes if n.get("state") == "proposed"),
        "confirmed": sum(1 for n in nodes if n.get("state") == "confirmed"),
        "needs_review": sum(1 for n in nodes if n.get("state") == "needs_review"),
        "test_pending": sum(1 for n in nodes if n.get("test_status", "pending") == "pending"),
        "test_pass": sum(1 for n in nodes if n.get("test_status") == "pass"),
        "test_fail": sum(1 for n in nodes if n.get("test_status") == "fail"),
    }
    structural_ok = not (
        features_without_content
        or features_without_children
        or pages_without_content
        or pages_without_controllers
        or controllers_without_content
        or services_without_content
        or tables_without_fields
    )
    ready_for_test = structural_ok and not unconfirmed
    return {
        "counts": counts,
        "structural_ok": structural_ok,
        "ready_for_test": ready_for_test,
        "issues": {
            "features_without_content": features_without_content,
            "features_without_children": features_without_children,
            "pages_without_content": pages_without_content,
            "pages_without_controllers": pages_without_controllers,
            "controllers_without_content": controllers_without_content,
            "services_without_content": services_without_content,
            "tables_without_fields": tables_without_fields,
            "unconfirmed_nodes": unconfirmed,
        },
    }


def cmd_get(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    if args.id not in nm:
        fail(f"节点不存在：{args.id}")
    node = nm[args.id]
    kids = [node_brief(c) for c in children_of(data, args.id)]
    outgoing, incoming = [], []
    for l in data["links"]:
        if l["from"] == args.id:
            item = dict(l)
            item["other"] = node_brief(nm[l["to"]]) if l["to"] in nm else None
            outgoing.append(item)
        if l["to"] == args.id:
            item = dict(l)
            item["other"] = node_brief(nm[l["from"]]) if l["from"] in nm else None
            incoming.append(item)
    by_type = {}
    for c in kids:
        by_type[c["type"]] = by_type.get(c["type"], 0) + 1
    cov = coverage_data(data)
    gap_labels = {
        "features_without_content": "功能节点还没有写功能目标",
        "features_without_children": "顶层功能节点还没有拆出 page/controller/service/table",
        "pages_without_content": "页面还没有写布局/页面说明",
        "pages_without_controllers": "页面还没有拆出 controller 或子页面",
        "controllers_without_content": "控制器还没有写功能逻辑",
        "services_without_content": "后台服务还没有写服务说明",
        "tables_without_fields": "数据库表还没有写字段定义（每行格式：字段 | 类型 | 说明）",
    }
    gaps = []
    for key, label in gap_labels.items():
        for it in cov["issues"].get(key, []):
            if it["id"] == node["id"]:
                gaps.append({"kind": key, "message": label})
    result = {
        "node": node,
        "path": path_to(data, node),
        "children": kids,
        "children_by_type": by_type,
        "outgoing_links": outgoing,
        "incoming_links": incoming,
        "gaps": gaps,
    }
    emit(result)


def cmd_tree(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    lines = []

    def walk(nid, depth=0, seen=None):
        if seen is None:
            seen = set()
        if nid in seen:
            return
        seen.add(nid)
        n = nm[nid]
        mark = {"proposed": "○", "confirmed": "●", "needs_review": "!"}.get(n.get("state"), "?")
        lines.append("  " * depth + f"{mark} {n['id']} {n['title']} ({n['type']})")
        for c in children_of(data, nid):
            walk(c["id"], depth + 1, seen)

    roots = [n["id"] for n in data["nodes"] if not n.get("parent") or n.get("parent") not in nm]
    if not roots and data["nodes"]:
        roots = [data["nodes"][0]["id"]]
    for r in roots:
        walk(r)
    print("\n".join(lines))


def cmd_pending(args):
    path = graph_path(args)
    data = load_graph(path)
    nm = node_map(data)
    items = []
    for n in sorted(data["nodes"], key=lambda x: (x.get("state", ""), x.get("created_at", ""), x["id"])):
        if n.get("state") == "confirmed":
            continue
        p = nm.get(n.get("parent"), {})
        items.append(
            {
                "id": n["id"],
                "type": n["type"],
                "title": n["title"],
                "state": n.get("state"),
                "parent": n.get("parent"),
                "parent_title": p.get("title", "") or "顶层功能",
                "summary": n.get("summary", ""),
            }
        )
    if args.json:
        emit({"pending": items, "count": len(items)})
        return
    if not items:
        print("没有待审核/需复核节点。")
        return
    print(f"待审核/需复核节点：{len(items)} 个")
    for it in items:
        st = "需复核" if it["state"] == "needs_review" else "未审核"
        print(f"- {it['id']} [{st}] {it['title']} ({it['type']}) ← {it['parent'] or '顶层'} {it['parent_title']}")


def cmd_coverage(args):
    path = graph_path(args)
    data = load_graph(path)
    cov = coverage_data(data)
    if args.json:
        emit(cov)
        return
    c = cov["counts"]
    print(f"节点 {c['nodes']}｜功能 {c['features']}｜页面 {c['pages']}｜控制器 {c['controllers']}｜后台服务 {c['services']}｜数据库表 {c['tables']}｜有测试项 {c['with_tests']}/{c['nodes']}（可选）")
    print(f"未审核 {c['proposed']}｜已审核 {c['confirmed']}｜需复核 {c['needs_review']}")
    print(f"测试未测 {c['test_pending']}｜通过 {c['test_pass']}｜不通过 {c['test_fail']}")
    print(f"结构完整性：{'通过' if cov['structural_ok'] else '有缺口'}；可进入测试：{'是' if cov['ready_for_test'] else '否'}")
    issues = cov["issues"]

    def show(title, key, fmt=None):
        items = issues.get(key, [])
        if not items:
            return
        print("\n" + title + "：")
        for x in items:
            print("  -", fmt(x) if fmt else f"{x['id']} {x['title']}")

    show("功能节点还没有写功能目标", "features_without_content")
    show("顶层功能节点还没有拆出 page/controller/service/table", "features_without_children")
    show("页面还没有写布局/页面说明", "pages_without_content")
    show("页面还没有拆出 controller 或子页面", "pages_without_controllers")
    show("控制器还没有写功能逻辑", "controllers_without_content")
    show("后台服务还没有写服务说明", "services_without_content")
    show("数据库表还没有写字段定义（每行格式：字段 | 类型 | 说明）", "tables_without_fields")
    if issues["unconfirmed_nodes"]:
        print(f"\n未审核节点：{len(issues['unconfirmed_nodes'])} 个（详情可用 pending 命令查看）")


def cmd_stats(args):
    path = graph_path(args)
    data = load_graph(path)
    by_type = {}
    by_state = {}
    by_test = {}
    for n in data["nodes"]:
        by_type[n["type"]] = by_type.get(n["type"], 0) + 1
        by_state[n.get("state", "?")] = by_state.get(n.get("state", "?"), 0) + 1
        ts = n.get("test_status", "pending")
        by_test[ts] = by_test.get(ts, 0) + 1
    emit(
        {
            "graph": str(path),
            "project": data.get("project", {}),
            "type_counts": by_type,
            "state_counts": by_state,
            "test_counts": by_test,
            "links": len(data["links"]),
        }
    )


def graph_version(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:16]


def render_viewer_html(data, version=None):
    if not TEMPLATE.exists():
        fail(f"找不到 viewer 模板：{TEMPLATE}")
    template = TEMPLATE.read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    version_js = json.dumps(version) if version is not None else "null"
    return template.replace("__GRAPH_VERSION__", version_js).replace("__GRAPH_DATA__", payload)


def cmd_view(args):
    path = graph_path(args)
    data = load_graph(path)
    out = Path(args.out).expanduser().resolve() if args.out else path.parent / "graph.html"
    out.write_text(render_viewer_html(data), encoding="utf-8")
    emit({"viewer": str(out), "graph": str(path), "nodes": len(data["nodes"]), "links": len(data["links"])})


def cmd_serve(args):
    path = graph_path(args)
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def _send_bytes(self, raw, content_type, code=200):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_json(self, obj, code=200):
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(raw, "application/json; charset=utf-8", code)

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length else b"{}"
                return json.loads(body.decode("utf-8"))
            except Exception:
                return None

        def do_GET(self):
            req_path = self.path.split("?", 1)[0]
            if req_path in ("/", "/index.html"):
                with lock:
                    data = load_graph(path)
                    version = graph_version(data)
                html_bytes = render_viewer_html(data, version).encode("utf-8")
                self._send_bytes(html_bytes, "text/html; charset=utf-8")
            elif req_path == "/api/graph":
                with lock:
                    data = load_graph(path)
                self._send_json(data)
            elif req_path == "/api/version":
                with lock:
                    data = load_graph(path)
                    version = graph_version(data)
                self._send_json({"version": version})
            else:
                self.send_error(404)

        def do_POST(self):
            req_path = self.path.split("?", 1)[0]
            if req_path not in ("/api/review", "/api/decision"):
                self.send_error(404)
                return
            payload = self._read_json()
            if req_path == "/api/review":
                if not isinstance(payload, dict) or not payload.get("id") or "reviewed" not in payload:
                    self._send_json({"ok": False, "error": "需要 JSON：{id, reviewed: true/false}"}, 400)
                    return
                node_id = str(payload.get("id"))
                reviewed = bool(payload.get("reviewed"))
                with lock:
                    data = load_graph(path)
                    nm = node_map(data)
                    if node_id not in nm:
                        self._send_json({"ok": False, "error": f"节点不存在：{node_id}"}, 404)
                        return
                    node = nm[node_id]
                    had_previous = bool(node.get("previous"))
                    if reviewed:
                        node["state"] = "confirmed"
                        node.pop("previous", None)
                    else:
                        node["state"] = "proposed"
                    node["updated_at"] = now()
                    save_graph(path, data)
                    version = graph_version(data)
                self._send_json({
                    "ok": True,
                    "node": node_brief(node),
                    "previous_cleared": reviewed and had_previous,
                    "version": version,
                })
                return
            if not isinstance(payload, dict) or not payload.get("id") or "decision" not in payload:
                self._send_json({"ok": False, "error": "需要 JSON：{id, decision: string}"}, 400)
                return
            node_id = str(payload.get("id"))
            decision = payload.get("decision")
            if not isinstance(decision, str):
                self._send_json({"ok": False, "error": "decision 必须是字符串"}, 400)
                return
            decision = decision.strip()
            with lock:
                data = load_graph(path)
                nm = node_map(data)
                if node_id not in nm:
                    self._send_json({"ok": False, "error": f"节点不存在：{node_id}"}, 404)
                    return
                node = nm[node_id]
                node["decision"] = decision
                node["updated_at"] = now()
                save_graph(path, data)
                version = graph_version(data)
            self._send_json({
                "ok": True,
                "node": node_brief(node),
                "decision": decision,
                "version": version,
            })

        def log_message(self, fmt, *args):
            print(fmt % args, file=sys.stderr)

    host = args.host or "127.0.0.1"
    server = ThreadingHTTPServer((host, args.port), Handler)
    shown_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    print(f"graph-spec server: http://{shown_host}:{args.port}/  (bind {host}, Ctrl+C 停止)", flush=True)
    if host in ("0.0.0.0", "::"):
        print(f"已绑定 {host}，局域网/其他设备可用本机 IP 访问端口 {args.port}。", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def build_parser():
    p = argparse.ArgumentParser(description="graph-spec 需求图存储工具")
    p.add_argument("--graph", default=str(DEFAULT_GRAPH), help="图文件路径，默认 .graph-spec/graph.json")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="创建图文件和多个顶层功能根节点")
    s.add_argument("--title", required=True, help="项目/任务标题")
    s.add_argument("--scope", default="", help="整个项目的目标与范围（可选）")
    s.add_argument("--features", default="", help="逗号分隔的顶层功能节点标题，可多个（根节点就是功能）")
    s.add_argument("--force", action="store_true", help="覆盖已有图文件")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("add-node", help="添加节点（新增默认未审核）")
    s.add_argument("--parent", default="", help="父节点 ID；省略表示新增顶层功能根节点（仅 feature）")
    s.add_argument("--type", required=True, choices=list(TYPE_PREFIX.keys()))
    s.add_argument("--title", required=True)
    s.add_argument("--id", default="")
    s.add_argument("--content", default="")
    s.add_argument("--summary", default="")
    s.add_argument("--tests", default="", help="该节点的测试项（可选；只写可验证的测试内容或语义化过程，没有就不传）")
    s.add_argument("--notes", default="", help="可选额外说明；数据表通常写存储/索引等补充说明")
    s.add_argument("--questions", default="", help="待确认事项说明（可选；由 AI 提出，用户在 HTTP 页面填写决策结果）")
    s.set_defaults(func=cmd_add_node)

    s = sub.add_parser("update-node", help="修改节点内容（修改已审核节点必须 --approved；小范围修改可直接带，影响超过 10 个节点先与用户确认；修改已审核节点会保留旧内容用于 diff，复核确认后删除；可用 --clear-decision 清空已采纳的用户决策）")
    s.add_argument("--id", required=True)
    s.add_argument("--title")
    s.add_argument("--content")
    s.add_argument("--summary")
    s.add_argument("--tests", help="该节点的测试项（可选；只写可验证的测试内容或语义化过程，没有就不传）")
    s.add_argument("--notes", help="可选额外说明；数据表通常写存储/索引等补充说明")
    s.add_argument("--questions", help="待确认事项说明（可选；由 AI 提出，用户在 HTTP 页面填写决策结果）")
    s.add_argument("--clear-decision", action="store_true", help="清空该节点的 decision（只允许清空，不允许 AI 写入决策内容；AI 采纳决策并更新节点后使用；单独清空不改变审核/测试状态）")
    s.add_argument("--approved", action="store_true", help="允许覆盖已审核节点（预计影响不超过 10 个节点的小范围修改可直接带；超过 10 个节点须先获得用户明确确认）；修改后旧内容自动保留为待复核 diff，用户重新审核通过后删除")
    s.set_defaults(func=cmd_update_node)

    s = sub.add_parser("confirm-node", help="用户明确确认后把节点标为已确认，并清除待复核的旧内容快照")
    s.add_argument("--id", required=True)
    s.set_defaults(func=cmd_confirm_node)

    s = sub.add_parser("reopen-node", help="把节点标为需复核（AI 判断上下游受影响后手动调用）")
    s.add_argument("--id", required=True)
    s.set_defaults(func=cmd_reopen_node)

    s = sub.add_parser("neighbors", help="查询节点的上游、下游、关联节点及已审核候选，供 AI 判断哪些需要 reopen-node")
    s.add_argument("--id", required=True)
    s.set_defaults(func=cmd_neighbors)

    s = sub.add_parser("link", help="添加节点关系")
    s.add_argument("--from", dest="from_id", required=True)
    s.add_argument("--to", dest="to_id", required=True)
    s.add_argument("--type", required=True, choices=["depends", "constrains", "relates"])
    s.add_argument("--label", default="")
    s.set_defaults(func=cmd_link)

    s = sub.add_parser("unlink", help="删除节点关系")
    s.add_argument("--from", dest="from_id", required=True)
    s.add_argument("--to", dest="to_id", required=True)
    s.add_argument("--type", default="")
    s.set_defaults(func=cmd_unlink)

    s = sub.add_parser("remove-node", help="删除节点及其子树（删除已审核节点必须 --approved；小范围修改可直接带，影响超过 10 个节点先与用户确认）")
    s.add_argument("--id", required=True)
    s.add_argument("--approved", action="store_true", help="允许删除已审核节点（预计影响不超过 10 个节点的小范围修改可直接带；超过 10 个节点须先获得用户明确确认）")
    s.set_defaults(func=cmd_remove_node)

    s = sub.add_parser("get", help="读取节点详情、子节点、关系与功能覆盖情况")
    s.add_argument("--id", required=True)
    s.set_defaults(func=cmd_get)

    s = sub.add_parser("tree", help="输出整棵树的文本目录")
    s.set_defaults(func=cmd_tree)

    s = sub.add_parser("pending", help="列出待确认/需复核节点")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_pending)

    s = sub.add_parser("coverage", help="检查结构完整性和覆盖缺口")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_coverage)

    s = sub.add_parser("stats", help="统计节点与关系数量")
    s.set_defaults(func=cmd_stats)

    s = sub.add_parser("view", help="生成自包含网页查看器（读取图数据）")
    s.add_argument("--out", default="", help="输出 HTML 路径，默认与 graph.json 同目录 graph.html")
    s.set_defaults(func=cmd_view)

    s = sub.add_parser("serve", help="启动本地 HTTP 审核服务器（AI 指定绑定地址和端口，页面可直接标记审核状态）")
    s.add_argument("--host", default="127.0.0.1", help="绑定地址，例如 127.0.0.1 或 0.0.0.0")
    s.add_argument("--port", type=int, default=8765)
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("set-test", help="设置节点测试状态（pending/pass/fail），测试阶段由 AI 调用")
    s.add_argument("--id", required=True)
    s.add_argument("--status", required=True, choices=["pending", "pass", "fail"])
    s.add_argument("--note", default="", help="测试说明或失败原因")
    s.set_defaults(func=cmd_set_test)

    return p


def main():
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
