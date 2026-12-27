"""Bridge: OpenUI Lang stream -> validated cohesive native widgets.

Compiles a parsed OpenUI Lang program into ONE cohesive widget rooted at
`root` (defaulting to a validated `view` spec when rooted at Stack/Column/Row),
resolving references inline, preserving argument structure, tracking monotonic
revisions per widget ID, and publishing atomically to WidgetStore (skipping
NVMe `session.json` writes while `complete=False`).
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional

try:
    from .openui_lang import Node, ParseResult, Parser
    from . import store, view_schema
except ImportError:
    from openui_lang import Node, ParseResult, Parser
    import store
    import view_schema


# OpenUI component name -> canonical widget kind or container role
COMPONENT_TO_KIND = {
    "Stack": "view",
    "Column": "view",
    "Row": "view",
    "TextContent": "text",
    "CardHeader": "text",
    "Paragraph": "text",
    "Heading": "text",
    "Metric": "metric",
    "Table": "table",
    "Chart": "chart",
    "Form": "form",
    "Choices": "choices",
    "Picker": "choices",
    "List": "list",
    "Actions": "actions",
    "Image": "image",
    "Progress": "progress",
    "Button": "actions",
    "Toggle": "form",
    "Select": "form",
    "Input": "form",
    "Slider": "form",
    "Divider": "text",
}

CONTAINER_COMPONENTS = frozenset({"Stack", "Column", "Row"})
_STATE_KEY_RE = re.compile(r"[^A-Za-z0-9_]")


def library_prompt() -> str:
    """Generate a compact system-prompt catalog from the validated schemas."""
    view_components = ", ".join(
        f"{name}({', '.join(sorted(fields))})"
        for name, fields in sorted(view_schema.NODE_FIELDS.items())
    )
    aliases = ", ".join(sorted(COMPONENT_TO_KIND))
    kinds = ", ".join(sorted(store.KINDS))
    return (
        "Emit compact OpenUI Lang starting with `root = Stack([...])`.\n"
        f"Allowed OpenUI components: {aliases}.\n"
        f"Validated view nodes: {view_components}.\n"
        f"Native widget kinds: {kinds}.\n"
        "Never emit HTML, QML, JavaScript, or arbitrary file paths."
    )


def _safe_key(raw: str, prefix: str = "field") -> str:
    cleaned = _STATE_KEY_RE.sub("_", str(raw or "")).strip("_")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"{prefix}_{cleaned}" if cleaned else f"{prefix}_1"
    return cleaned[:48]


def _unique_key(raw: str, state: dict, prefix: str = "field") -> str:
    base = _safe_key(raw, prefix=prefix)
    key = base
    n = 2
    while key in state:
        suffix = f"_{n}"
        key = base[: 48 - len(suffix)] + suffix
        n += 1
    return key


def _resolve_ref(node: Optional[Node], elements: dict[str, Node], visiting: frozenset[str]) -> Optional[Node]:
    if node is None:
        return None
    if node.type != "ref":
        return node
    target = node.name or ""
    if target not in elements:
        return node  # unresolved forward reference
    if target in visiting:
        return None  # cycle guard
    return _resolve_ref(elements[target], elements, visiting | {target})


def _eval_value(node: Optional[Node], elements: dict[str, Node], visiting: frozenset[str] = frozenset()) -> Any:
    resolved = _resolve_ref(node, elements, visiting)
    if resolved is None:
        return ""
    if resolved.type == "literal":
        if resolved.value is not None:
            return resolved.value
        return "" if resolved.name is None else resolved.name
    if resolved.type == "ref":
        return f"${resolved.name}"
    if resolved.type == "array":
        next_visiting = visiting
        if node is not None and node.type == "ref" and node.name:
            next_visiting = visiting | {node.name}
        return [_eval_value(c, elements, next_visiting) for c in resolved.children]
    # Component used in a scalar slot: best-effort text label
    return _extract_text(resolved, elements, visiting)


def _extract_text(node: Node, elements: dict[str, Node], visiting: frozenset[str] = frozenset()) -> str:
    for key in ("text", "label", "title", "value"):
        if key in node.props:
            val = _eval_value(node.props[key], elements, visiting)
            return str(val)
    if node.children:
        val = _eval_value(node.children[0], elements, visiting)
        if not isinstance(val, list):
            return str(val)
    return ""


def _num(val: Any, fallback: float = 0) -> int | float:
    if isinstance(val, bool):
        return fallback
    if isinstance(val, (int, float)):
        return val
    try:
        s = str(val).strip()
        return float(s) if "." in s else int(s)
    except (TypeError, ValueError):
        return fallback


def _next_choice_index(ctx: dict) -> int:
    idx = ctx["choice_idx"]
    ctx["choice_idx"] = idx + 1
    return idx


def _compile_view_children(node: Node, elements: dict[str, Node], state: dict, ctx: dict,
                           errors: list[str], visiting: frozenset[str], depth: int) -> list[dict]:
    items: list[dict] = []
    for child in node.children:
        if child.type == "array":
            for entry in child.children:
                items.extend(_compile_view_node(entry, elements, state, ctx, errors, visiting, depth + 1))
        else:
            items.extend(_compile_view_node(child, elements, state, ctx, errors, visiting, depth + 1))
    return items


def _ensure_choice_state(state: dict, count: int) -> None:
    state.setdefault("target_kind", "generic")
    state["choice_count"] = count
    state.setdefault("selected_index", 0)
    state.setdefault("selected_id", "")
    state.setdefault("selected_value", "")
    state.setdefault("selected_label", "")


def _compile_view_node(node: Optional[Node], elements: dict[str, Node], state: dict, ctx: dict,
                       errors: list[str], visiting: frozenset[str], depth: int = 0) -> list[dict]:
    if node is None:
        return []
    if depth > 8:
        errors.append("View nesting exceeds depth limit (8)")
        return []

    if node.type == "ref":
        ref_name = node.name or ""
        if ref_name in visiting:
            errors.append(f"Cycle detected referencing {ref_name!r}")
            return []
        if ref_name not in elements:
            return [{"type": "text", "text": f"Loading {ref_name}…", "tone": "muted"}]
        return _compile_view_node(elements[ref_name], elements, state, ctx, errors,
                                  visiting | {ref_name}, depth)

    if node.type == "literal":
        return [{"type": "text", "text": str(_eval_value(node, elements, visiting))}]

    if node.type == "array":
        out: list[dict] = []
        for c in node.children:
            out.extend(_compile_view_node(c, elements, state, ctx, errors, visiting, depth + 1))
        return out

    ctype = node.type
    if ctype not in COMPONENT_TO_KIND:
        errors.append(f"Unknown OpenUI component {ctype!r}")
        return []

    if ctype in CONTAINER_COMPONENTS:
        children = _compile_view_children(node, elements, state, ctx, errors, visiting, depth)
        if not children:
            return [{"type": "text", "text": "…", "tone": "muted"}]
        layout_type = "row" if ctype == "Row" else "column"
        return [{"type": layout_type, "children": children[:32]}]

    if ctype in ("CardHeader", "Heading"):
        text = _extract_text(node, elements, visiting)
        return [{"type": "heading", "text": text[:2000]}]

    if ctype in ("TextContent", "Paragraph"):
        text = _extract_text(node, elements, visiting)
        tone = str(_eval_value(node.props.get("tone"), elements, visiting)) if "tone" in node.props else "normal"
        if tone not in ("normal", "muted", "accent"):
            tone = "normal"
        return [{"type": "text", "text": text[:2000], "tone": tone}]

    if ctype == "Divider":
        return [{"type": "divider"}]

    if ctype == "Metric":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements, visiting))
        raw_val = _eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements, visiting)
        unit = str(_eval_value(node.props.get("unit") or (node.children[2] if len(node.children) > 2 else None), elements, visiting))
        if isinstance(raw_val, (int, float)) and not unit:
            display: Any = raw_val
        else:
            display = f"{raw_val}{unit}"
        return [{"type": "metric", "label": label[:160], "value": display}]

    if ctype == "Progress":
        label = _extract_text(node, elements, visiting) or "Progress"
        val = _num(_eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements, visiting), 0)
        maximum = _num(_eval_value(node.props.get("maximum") or (node.children[2] if len(node.children) > 2 else None), elements, visiting), 100)
        if maximum <= 0:
            maximum = 100
        pct = max(0.0, min(100.0, (val / maximum) * 100.0))
        bar_w = round(pct * 10, 1)
        return [
            {"type": "text", "text": f"{label} · {round(pct)}%"},
            {"type": "canvas", "height": 80, "shapes": [
                {"type": "rect", "x": 0, "y": 350, "w": 1000, "h": 260, "fill": "#243E4C"},
                {"type": "rect", "x": 0, "y": 350, "w": bar_w, "h": 260, "fill": "#59EDE3"},
            ]},
        ]

    if ctype == "Table":
        title = str(_eval_value(node.props.get("title") or (node.children[0] if node.children else None), elements, visiting))
        cols, rows = _parse_table_args(node, elements, visiting)
        out: list[dict] = []
        if title:
            out.append({"type": "heading", "text": title[:2000]})
        if cols:
            out.append({"type": "row", "children": [{"type": "text", "text": str(c)[:200], "tone": "accent"} for c in cols[:8]]})
        for row in rows[:20]:
            cells = row if isinstance(row, list) else [row]
            out.append({"type": "row", "children": [{"type": "text", "text": str(c)[:500]} for c in cells[:8]]})
        return out or [{"type": "text", "text": title or "Table", "tone": "muted"}]

    if ctype == "Chart":
        title = str(_eval_value(node.props.get("title") or (node.children[0] if node.children else None), elements, visiting))
        labels, values, unit = _parse_chart_args(node, elements, visiting)
        out = []
        if title:
            out.append({"type": "heading", "text": title[:2000]})
        if values:
            lo, hi = min(0, min(values)), max(values)
            span = (hi - lo) or 1
            count = len(values)
            slot = 920 / max(1, count)
            shapes: list[dict] = [{"type": "line", "x": 40, "y": 850, "x2": 960, "y2": 850, "stroke": "#8AA4C2", "width": 2}]
            for i, val in enumerate(values[:20]):
                h = max(12, ((val - lo) / span) * 680)
                x = 40 + i * slot + slot * 0.15
                w = max(16, slot * 0.7)
                shapes.append({"type": "rect", "x": round(x, 1), "y": round(850 - h, 1), "w": round(w, 1), "h": round(h, 1), "fill": "#59EDE3"})
            out.append({"type": "canvas", "height": 180, "shapes": shapes})
            summary = " · ".join(f"{l}: {v}{unit}" for l, v in zip(labels[:8], values[:8]))
            if summary:
                out.append({"type": "text", "text": summary[:2000], "tone": "muted"})
        return out or [{"type": "text", "text": title or "Chart", "tone": "muted"}]

    if ctype in ("Choices", "Picker"):
        prompt_text = str(_eval_value(node.props.get("prompt") or (node.children[0] if node.children else None), elements, visiting))
        raw_items = _eval_value(node.props.get("items") or (node.children[1] if len(node.children) > 1 else None), elements, visiting)
        items = raw_items if isinstance(raw_items, list) else []
        out = []
        if prompt_text:
            out.append({"type": "text", "text": prompt_text[:2000], "tone": "muted"})
        added = 0
        for item in items:
            if ctx["choice_idx"] > 9:
                break
            idx = _next_choice_index(ctx)
            label = str(item).strip()[:160]
            if not label:
                continue
            out.append({
                "type": "choice",
                "id": f"choice_{idx}",
                "index": idx,
                "label": label,
                "value": label,
                "prompt": f"Select choice {idx}: {label}"[:500],
            })
            added += 1
        if added:
            _ensure_choice_state(state, ctx["choice_idx"] - 1)
        return out or [{"type": "text", "text": prompt_text or "No choices", "tone": "muted"}]

    if ctype == "List":
        raw_items = _eval_value(node.props.get("items") or (node.children[0] if node.children else None), elements, visiting)
        items = raw_items if isinstance(raw_items, list) else [raw_items] if raw_items else []
        out = []
        for i, item in enumerate(items[:15], 1):
            label = str(item)[:160]
            if not label:
                continue
            key = _unique_key(f"item_{i}", state, prefix="item")
            state[key] = False
            out.append({"type": "toggle", "bind": key, "label": label})
        return out or [{"type": "text", "text": "Empty list", "tone": "muted"}]

    if ctype == "Button":
        label = _extract_text(node, elements, visiting) or "OK"
        prompt = str(_eval_value(node.props.get("prompt"), elements, visiting)) if "prompt" in node.props else label
        return [{"type": "button", "label": label[:160], "prompt": prompt[:2000]}]

    if ctype == "Actions":
        raw_items = _eval_value(node.props.get("buttons") or (node.children[0] if node.children else None), elements, visiting)
        items = raw_items if isinstance(raw_items, list) else [raw_items] if raw_items else []
        btns = [{"type": "button", "label": str(b)[:160], "prompt": str(b)[:2000]} for b in items[:8] if str(b).strip()]
        return [{"type": "row", "children": btns}] if btns else []

    if ctype == "Input":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements, visiting)) or "Input"
        placeholder = str(_eval_value(node.props.get("placeholder"), elements, visiting)) if "placeholder" in node.props else ""
        key = _unique_key(str(_eval_value(node.props.get("bind"), elements, visiting)) if "bind" in node.props else label, state, prefix="input")
        state[key] = ""
        return [{"type": "input", "bind": key, "label": label[:160], "placeholder": placeholder[:2000], "required": bool(_eval_value(node.props.get("required"), elements, visiting)) if "required" in node.props else False}]

    if ctype == "Toggle":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements, visiting)) or "Toggle"
        key = _unique_key(str(_eval_value(node.props.get("bind"), elements, visiting)) if "bind" in node.props else label, state, prefix="toggle")
        initial = bool(_eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements, visiting))
        state[key] = initial
        return [{"type": "toggle", "bind": key, "label": label[:160]}]

    if ctype == "Select":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements, visiting)) or "Select"
        raw_opts = _eval_value(node.props.get("options") or (node.children[1] if len(node.children) > 1 else None), elements, visiting)
        opts = [str(o)[:160] for o in raw_opts[:30]] if isinstance(raw_opts, list) and raw_opts else ["Option 1"]
        key = _unique_key(str(_eval_value(node.props.get("bind"), elements, visiting)) if "bind" in node.props else label, state, prefix="select")
        state[key] = opts[0]
        return [{"type": "select", "bind": key, "label": label[:160], "options": opts}]

    if ctype == "Slider":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements, visiting)) or "Value"
        lo = _num(_eval_value(node.props.get("min"), elements, visiting), 0) if "min" in node.props else 0
        hi = _num(_eval_value(node.props.get("max"), elements, visiting), 100) if "max" in node.props else 100
        if lo >= hi:
            hi = lo + 100
        val = _num(_eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements, visiting), lo)
        val = max(lo, min(hi, val))
        key = _unique_key(str(_eval_value(node.props.get("bind"), elements, visiting)) if "bind" in node.props else label, state, prefix="slider")
        state[key] = val
        return [{"type": "slider", "bind": key, "label": label[:160], "min": lo, "max": hi, "step": 1}]

    if ctype == "Form":
        title = str(_eval_value(node.props.get("title") or (node.children[0] if node.children else None), elements, visiting))
        submit = str(_eval_value(node.props.get("submit"), elements, visiting)) if "submit" in node.props else "Submit"
        raw_fields = _eval_value(node.props.get("fields"), elements, visiting) if "fields" in node.props else []
        fields = raw_fields if isinstance(raw_fields, list) else []
        out = []
        if title:
            out.append({"type": "heading", "text": title[:2000]})
        if fields:
            for f in fields[:16]:
                flabel = str(f)[:160]
                key = _unique_key(flabel, state, prefix="field")
                state[key] = ""
                out.append({"type": "input", "bind": key, "label": flabel})
        elif len(node.children) > 1:
            for c in node.children[1:]:
                out.extend(_compile_view_node(c, elements, state, ctx, errors, visiting, depth + 1))
        out.append({"type": "button", "label": submit[:160], "prompt": submit[:2000]})
        return out

    if ctype == "Image":
        errors.append("Image nodes cannot be embedded inside a view layout; make Image the root widget")
        caption = str(_eval_value(node.props.get("caption") or (node.children[1] if len(node.children) > 1 else None), elements, visiting))
        return [{"type": "text", "text": f"[Image: {caption}]" if caption else "[Image]", "tone": "muted"}]

    errors.append(f"Unsupported component {ctype!r}")
    return []


def _parse_table_args(node: Node, elements: dict[str, Node], visiting: frozenset[str]) -> tuple[list[str], list[list[str]]]:
    cols: list[str] = []
    rows: list[list[str]] = []
    if "columns" in node.props:
        raw_cols = _eval_value(node.props["columns"], elements, visiting)
        if isinstance(raw_cols, list):
            cols = [str(c)[:100] for c in raw_cols[:8]]
    if "rows" in node.props:
        raw_rows = _eval_value(node.props["rows"], elements, visiting)
        if isinstance(raw_rows, list):
            rows = [[str(c)[:500] for c in r[:8]] if isinstance(r, list) else [str(r)[:500]] for r in raw_rows[:100]]
    if not cols and not rows:
        args = [_eval_value(c, elements, visiting) for c in node.children]
        # Supported positional forms:
        #   Table("Title", [["a", "b"], ...])
        #   Table("Title", ["Col1", "Col2"], [["a", "b"], ...])
        if len(args) >= 3 and isinstance(args[1], list) and isinstance(args[2], list):
            cols = [str(c)[:100] for c in args[1][:8]]
            rows = [[str(c)[:500] for c in r[:8]] if isinstance(r, list) else [str(r)[:500]] for r in args[2][:100]]
        elif len(args) >= 2 and isinstance(args[1], list):
            raw = args[1]
            rows = [[str(c)[:500] for c in r[:8]] if isinstance(r, list) else [str(r)[:500]] for r in raw[:100]]
            width = max((len(r) for r in rows), default=0)
            cols = [f"Col {i + 1}" for i in range(width)] if width else []
    if rows and not cols:
        width = max((len(r) for r in rows), default=1)
        cols = [f"Col {i + 1}" for i in range(width)]
    if cols and rows:
        rows = [(r + [""] * len(cols))[: len(cols)] for r in rows]
    return cols, rows


def _parse_chart_args(node: Node, elements: dict[str, Node], visiting: frozenset[str]) -> tuple[list[str], list[int | float], str]:
    unit = str(_eval_value(node.props.get("unit"), elements, visiting)) if "unit" in node.props else ""
    raw_labels = _eval_value(node.props["labels"], elements, visiting) if "labels" in node.props else None
    raw_values = _eval_value(node.props["values"], elements, visiting) if "values" in node.props else None
    if raw_labels is None or raw_values is None:
        args = [_eval_value(c, elements, visiting) for c in node.children]
        # Chart("Title", ["A","B"], [10,20], "%")
        if len(args) >= 3 and isinstance(args[1], list) and isinstance(args[2], list):
            raw_labels, raw_values = args[1], args[2]
            if len(args) >= 4 and not unit:
                unit = str(args[3])
    labels = [str(l)[:80] for l in raw_labels[:20]] if isinstance(raw_labels, list) else []
    values = [_num(v, 0) for v in raw_values[:20]] if isinstance(raw_values, list) else []
    n = min(len(labels), len(values))
    return labels[:n], values[:n], unit[:40]


def _compile_standalone(node: Node, elements: dict[str, Node], widget_id: str,
                        errors: list[str]) -> Optional[dict]:
    ctype = node.type
    if ctype not in COMPONENT_TO_KIND:
        errors.append(f"Unknown OpenUI component {ctype!r}")
        return None
    kind = COMPONENT_TO_KIND[ctype]
    title = _extract_text(node, elements) if ctype in ("CardHeader", "Heading", "Table", "Chart", "Form") else widget_id.capitalize()
    if ctype == "Metric":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements))
        raw_val = _eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements)
        unit = str(_eval_value(node.props.get("unit") or (node.children[2] if len(node.children) > 2 else None), elements))
        return {"op": "spawn", "id": widget_id, "kind": "metric", "title": label or title,
                "data": {"value": _num(raw_val, 0), "unit": unit[:40], "detail": label[:160]},
                "floating": False, "expires_seconds": 0}
    if ctype == "Image":
        path = str(_eval_value(node.props.get("path") or node.props.get("src") or (node.children[0] if node.children else None), elements))
        caption = str(_eval_value(node.props.get("caption") or (node.children[1] if len(node.children) > 1 else None), elements))
        return {"op": "spawn", "id": widget_id, "kind": "image", "title": caption or "Image",
                "data": {"path": path, "caption": caption[:1000]},
                "floating": False, "expires_seconds": 0}
    if ctype == "Table":
        cols, rows = _parse_table_args(node, elements, frozenset())
        if not cols:
            cols = ["Value"]
        return {"op": "spawn", "id": widget_id, "kind": "table", "title": title or "Table",
                "data": {"columns": cols, "rows": rows},
                "floating": False, "expires_seconds": 0}
    if ctype == "Chart":
        labels, values, unit = _parse_chart_args(node, elements, frozenset())
        if not labels:
            errors.append("Chart requires matching labels and values")
            return None
        return {"op": "spawn", "id": widget_id, "kind": "chart", "title": title or "Chart",
                "data": {"labels": labels, "values": values, "unit": unit},
                "floating": False, "expires_seconds": 0}
    if ctype == "Progress":
        text = _extract_text(node, elements)
        val = _num(_eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements), 0)
        maximum = _num(_eval_value(node.props.get("maximum") or (node.children[2] if len(node.children) > 2 else None), elements), 100)
        return {"op": "spawn", "id": widget_id, "kind": "progress", "title": title or "Progress",
                "data": {"text": text[:1000], "value": val, "maximum": maximum},
                "floating": False, "expires_seconds": 0}
    if kind == "text":
        return {"op": "spawn", "id": widget_id, "kind": "text", "title": "JARVIS",
                "data": {"text": _extract_text(node, elements)[:8000]},
                "floating": False, "expires_seconds": 0}
    # Fall through to cohesive view compilation for Form/Choices/List/Actions/etc.
    return None


def compile_root(result: ParseResult, root_name: str = "root",
                 widget_id: Optional[str] = None) -> tuple[Optional[dict], list[str]]:
    """Compile a ParseResult into ONE cohesive widget action (plus errors)."""
    errors = list(result.errors)
    if not result.elements:
        return None, errors

    target_name = root_name if root_name in result.elements else result.statements[-1]
    root_node = result.elements[target_name]
    wid = widget_id or target_name

    if root_node.type not in CONTAINER_COMPONENTS:
        standalone = _compile_standalone(root_node, result.elements, wid, errors)
        if standalone is not None:
            return standalone, errors

    state: dict = {}
    ctx = {"choice_idx": 1}
    children = _compile_view_node(root_node, result.elements, state, ctx, errors, frozenset({target_name}), 0)
    if not children:
        return None, errors

    layout = children[0] if len(children) == 1 and children[0]["type"] in ("column", "row") else {
        "type": "column",
        "children": children[:32],
    }
    spec = view_schema.validate_view({"state": state, "layout": layout, "width": 480})
    return {
        "op": "spawn",
        "id": wid,
        "kind": "view",
        "title": "JARVIS",
        "data": spec,
        "floating": False,
        "expires_seconds": 0,
    }, errors


def map_tree(result: ParseResult, now: float = 0.0, root_name: str = "root") -> list[dict]:
    """Convert a ParseResult into a cohesive widget action list."""
    action, _ = compile_root(result, root_name=root_name)
    return [action] if action else []


class OpenUIWidgetBridge:
    """Bridge: OpenUI Lang stream -> ONE cohesive native widget in WidgetStore."""

    def __init__(self, root_name: str = "root", widget_store: Optional[store.WidgetStore] = None):
        self.parser = Parser(root_name=root_name)
        self.store = widget_store if widget_store is not None else store.WidgetStore()
        self._revisions: dict[str, int] = {}
        self._digests: dict[str, str] = {}
        self._last_root_id: Optional[str] = None

    def reset(self) -> None:
        """Abort current in-flight stream (e.g. barge-in) without dismissing widgets."""
        self.parser.reset()
        self._digests.clear()

    def _next_revision(self, widget_id: str) -> int:
        key = f"id:{widget_id}"
        stored_ver = self.store.state.get("versions", {}).get(key, {}).get("revision", 0)
        dismissed_ver = self.store.state.get("dismissed", {}).get(key, {}).get("revision", 0)
        current = max(self._revisions.get(widget_id, 0), stored_ver, dismissed_ver)
        nxt = current + 1
        self._revisions[widget_id] = nxt
        return nxt

    def feed(self, chunk: str, complete: bool = False, widget_id: Optional[str] = None) -> dict:
        """Append an OpenUI Lang chunk, compile cohesively, and publish to WidgetStore."""
        result = self.parser.feed(chunk)
        actions: list[dict] = []
        errors: list[str] = []
        action, errors = compile_root(result, root_name=self.parser.root_name, widget_id=widget_id)

        wid: Optional[str] = action["id"] if action else None
        if action is not None:
            digest = hashlib.sha256(
                json.dumps([action["kind"], action["title"], action["data"]],
                           sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            prev_digest = self._digests.get(action["id"])
            needs_show = (digest != prev_digest) or complete

            if needs_show:
                if digest != prev_digest:
                    rev = self._next_revision(action["id"])
                else:
                    rev = self._revisions.get(action["id"], 0)
                action["revision"] = rev
                if (complete and self._last_root_id and self._last_root_id != action["id"]):
                    try:
                        self.store.manage(self._last_root_id, "dismiss")
                    except (ValueError, KeyError) as exc:
                        errors.append(str(exc))
                try:
                    resp = self.store.show(
                        kind=action["kind"],
                        title=action["title"],
                        data=action["data"],
                        widget_id=action["id"],
                        revision=rev,
                        expires_seconds=action.get("expires_seconds", 0),
                        presentation="canvas" if not action.get("floating", True) else "floating",
                        persist=complete,
                    )
                    if not resp.get("ok", True):
                        errors.append(str(resp.get("error", "store.show failed")))
                    elif resp.get("status") == "presented":
                        self._digests[action["id"]] = digest
                        self._last_root_id = action["id"]
                    elif resp.get("status") in ("dismissed", "stale"):
                        errors.append(f"widget {action['id']!r} not updated: {resp.get('status')}")
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    errors.append(str(exc))
            else:
                action["revision"] = self._revisions.get(action["id"], 0)
            actions.append(action)

        return {
            "incomplete": result.incomplete,
            "errors": errors,
            "actions": actions,
            "widget_id": wid,
            "status": self.store.status(),
        }
