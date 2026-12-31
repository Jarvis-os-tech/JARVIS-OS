"""Bridge: OpenUI Lang stream -> JARVIS-OS native widget store.

Compiles a parsed OpenUI Lang program into ONE cohesive widget rooted at
`root` (defaulting to a validated `view` spec when rooted at Stack/Column/Row),
resolving references inline, enforcing allowed runtime asset paths for `Image`,
tracking monotonic revisions per widget ID, and presenting directly through
JARVIS-OS's own `widgets.store` (rendered by the Jarvis theme QML shell).
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

if __package__:
    from . import store, view_schema
    from .openui_lang import Node, Parser, ParseResult
else:
    import store  # type: ignore[no-redef]
    import view_schema  # type: ignore[no-redef]
    from openui_lang import Node, Parser, ParseResult  # type: ignore[no-redef]


COMPONENT_TO_KIND = {
    "Stack": "view",
    "Column": "view",
    "Row": "view",
    "Container": "view",
    "TextContent": "text",
    "CardHeader": "text",
    "Header": "text",
    "Paragraph": "text",
    "Text": "text",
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

CONTAINER_COMPONENTS = frozenset({"Stack", "Column", "Row", "Container"})
_STATE_KEY_RE = re.compile(r"[^A-Za-z0-9_]")


def library_prompt() -> str:
    """Generate a compact system-prompt catalog from JARVIS-OS schemas."""
    view_components = ", ".join(
        f"{name}({', '.join(sorted(fields))})"
        for name, fields in sorted(view_schema.NODE_FIELDS.items())
    )
    aliases = ", ".join(sorted(COMPONENT_TO_KIND))
    kinds = ", ".join(sorted(store.NATIVE_KINDS))
    return (
        "Emit compact OpenUI Lang starting with `root = Stack([...])`.\n"
        f"Allowed OpenUI components: {aliases}.\n"
        f"Validated view nodes: {view_components}.\n"
        f"Native widget kinds: {kinds}.\n"
        "Aliases: Container=Stack, Header=CardHeader, Text=TextContent. "
        "Prefer those canonical names. Never emit HTML, QML, JavaScript, or arbitrary file paths."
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


def _resolve_ref(node: Node | None, elements: dict[str, Node], visiting: frozenset[str],
                 budget: list[int]) -> Node | None:
    if node is None:
        return None
    if node.type != "ref":
        return node
    target = node.name or ""
    if target not in elements:
        return node
    if target in visiting:
        return None
    budget[0] += 1
    if budget[0] > 4096:
        raise ValueError("OpenUI value expansion exceeds its limit")
    return _resolve_ref(elements[target], elements, visiting | {target}, budget)


def _eval_value(node: Node | None, elements: dict[str, Node], visiting: frozenset[str] = frozenset(),
                budget: list[int] | None = None) -> Any:
    budget = budget if budget is not None else [0]
    budget[0] += 1
    if budget[0] > 4096:
        raise ValueError("OpenUI value expansion exceeds its limit")
    resolved = _resolve_ref(node, elements, visiting, budget)
    if resolved is None:
        return ""
    if resolved.type == "literal":
        if resolved.value is not None:
            return resolved.value
        return "" if resolved.name is None else resolved.name
    if resolved.type == "ref":
        return f"${resolved.name}"
    if resolved.type == "array":
        next_visiting = visiting | {node.name} if (node is not None and node.type == "ref" and node.name) else visiting
        return [_eval_value(c, elements, next_visiting, budget) for c in resolved.children]
    return _extract_text(resolved, elements, visiting, budget)


def _extract_text(node: Node, elements: dict[str, Node], visiting: frozenset[str] = frozenset(),
                  budget: list[int] | None = None) -> str:
    budget = budget if budget is not None else [0]
    budget[0] += 1
    if budget[0] > 4096:
        raise ValueError("OpenUI value expansion exceeds its limit")
    for key in ("text", "label", "title", "value"):
        if key in node.props:
            return str(_eval_value(node.props[key], elements, visiting, budget))
    if node.children:
        val = _eval_value(node.children[0], elements, visiting, budget)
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


def _ensure_choice_state(state: dict, count: int) -> None:
    state.setdefault("target_kind", "generic")
    state["choice_count"] = count
    state.setdefault("selected_index", 0)
    state.setdefault("selected_id", "")
    state.setdefault("selected_value", "")
    state.setdefault("selected_label", "")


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
        if len(args) >= 3 and isinstance(args[1], list) and isinstance(args[2], list):
            cols = [str(c)[:100] for c in args[1][:8]]
            rows = [[str(c)[:500] for c in r[:8]] if isinstance(r, list) else [str(r)[:500]] for r in args[2][:100]]
        elif len(args) >= 2 and isinstance(args[1], list):
            rows = [[str(c)[:500] for c in r[:8]] if isinstance(r, list) else [str(r)[:500]] for r in args[1][:100]]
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
        if len(args) >= 3 and isinstance(args[1], list) and isinstance(args[2], list):
            raw_labels, raw_values = args[1], args[2]
            if len(args) >= 4 and not unit:
                unit = str(args[3])
    labels = [str(l)[:80] for l in raw_labels[:20]] if isinstance(raw_labels, list) else []
    values = [_num(v, 0) for v in raw_values[:20]] if isinstance(raw_values, list) else []
    n = min(len(labels), len(values))
    return labels[:n], values[:n], unit[:40]


def _compile_view_node(node: Node | None, elements: dict[str, Node], state: dict, ctx: dict,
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
        return _compile_view_node(elements[ref_name], elements, state, ctx, errors, visiting | {ref_name}, depth)
    if node.type == "literal":
        return [{"type": "text", "text": str(_eval_value(node, elements, visiting))}]
    if node.type == "array":
        array_out: list[dict] = []
        for c in node.children:
            array_out.extend(_compile_view_node(c, elements, state, ctx, errors, visiting, depth + 1))
        return array_out

    ctype = node.type
    if ctype not in COMPONENT_TO_KIND:
        errors.append(f"Unknown OpenUI component {ctype!r}")
        return []
    if ctype in CONTAINER_COMPONENTS:
        children = _compile_view_children(node, elements, state, ctx, errors, visiting, depth)
        if not children:
            return [{"type": "text", "text": "…", "tone": "muted"}]
        return [{"type": "row" if ctype == "Row" else "column", "children": children[:32]}]
    if ctype in ("CardHeader", "Heading", "Header"):
        return [{"type": "heading", "text": _extract_text(node, elements, visiting)[:2000]}]
    if ctype in ("TextContent", "Paragraph", "Text"):
        tone = str(_eval_value(node.props.get("tone"), elements, visiting)) if "tone" in node.props else "normal"
        if tone not in ("normal", "muted", "accent"):
            tone = "normal"
        return [{"type": "text", "text": _extract_text(node, elements, visiting)[:2000], "tone": tone}]
    if ctype == "Divider":
        return [{"type": "divider"}]
    if ctype == "Metric":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements, visiting))
        raw_val = _eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements, visiting)
        unit = str(_eval_value(node.props.get("unit") or (node.children[2] if len(node.children) > 2 else None), elements, visiting))
        display: Any = raw_val if isinstance(raw_val, (int, float)) and not unit else f"{raw_val}{unit}"
        return [{"type": "metric", "label": label[:160], "value": display}]
    if ctype == "Progress":
        label = _extract_text(node, elements, visiting) or "Progress"
        val = _num(_eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements, visiting), 0)
        maximum = _num(_eval_value(node.props.get("maximum") or (node.children[2] if len(node.children) > 2 else None), elements, visiting), 100)
        if maximum <= 0:
            maximum = 100
        pct = max(0.0, min(100.0, (val / maximum) * 100.0))
        return [
            {"type": "text", "text": f"{label} · {round(pct)}%"},
            {"type": "canvas", "height": 80, "shapes": [
                {"type": "rect", "x": 0, "y": 350, "w": 1000, "h": 260, "fill": "#243E4C"},
                {"type": "rect", "x": 0, "y": 350, "w": round(pct * 10, 1), "h": 260, "fill": "#59EDE3"},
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
            slot = 920 / max(1, len(values))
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
        return [{"type": "input", "bind": key, "label": label[:160], "placeholder": placeholder[:2000],
                 "required": bool(_eval_value(node.props.get("required"), elements, visiting)) if "required" in node.props else False}]
    if ctype == "Toggle":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements, visiting)) or "Toggle"
        key = _unique_key(str(_eval_value(node.props.get("bind"), elements, visiting)) if "bind" in node.props else label, state, prefix="toggle")
        state[key] = bool(_eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements, visiting))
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
        val = max(lo, min(hi, _num(_eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements, visiting), lo)))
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
        try:
            image = _compile_standalone(node, elements, 'image', '', errors)
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
            return []
        if image is None:
            return []
        data = image.get('data')
        if not isinstance(data, dict):
            return []
        return [{'type': 'image', 'source': view_schema.runtime_image(data['path']).as_uri(),
                 'caption': data['caption']}]
    errors.append(f"Unsupported component {ctype!r}")
    return []


def _compile_standalone(node: Node, elements: dict[str, Node], widget_id: str,
                        title_override: str, errors: list[str]) -> dict | None:
    ctype = node.type
    if ctype not in COMPONENT_TO_KIND:
        errors.append(f"Unknown OpenUI component {ctype!r}")
        return None
    kind = COMPONENT_TO_KIND[ctype]
    title = title_override or (_extract_text(node, elements) if ctype in ("CardHeader", "Heading", "Header", "Table", "Chart", "Form") else widget_id.capitalize())
    if ctype == "Metric":
        label = str(_eval_value(node.props.get("label") or (node.children[0] if node.children else None), elements))
        raw_val = _eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements)
        unit = str(_eval_value(node.props.get("unit") or (node.children[2] if len(node.children) > 2 else None), elements))
        return {"kind": "metric", "title": title_override or label or title, "id": widget_id,
                "data": {"value": _num(raw_val, 0), "unit": unit[:40], "detail": label[:160]}}
    if ctype == "Image":
        raw_path = str(_eval_value(node.props.get("path") or node.props.get("src") or (node.children[0] if node.children else None), elements))
        caption = str(_eval_value(node.props.get("caption") or (node.children[1] if len(node.children) > 1 else None), elements))
        safe_path = str(view_schema.runtime_image(raw_path))
        return {"kind": "image", "title": title_override or caption or "Image", "id": widget_id,
                "data": {"path": safe_path, "caption": caption[:1000]}}
    if ctype == "Table":
        cols, rows = _parse_table_args(node, elements, frozenset())
        return {"kind": "table", "title": title or "Table", "id": widget_id,
                "data": {"columns": cols or ["Value"], "rows": rows}}
    if ctype == "Chart":
        labels, values, unit = _parse_chart_args(node, elements, frozenset())
        if not labels:
            errors.append("Chart requires matching labels and values")
            return None
        return {"kind": "chart", "title": title or "Chart", "id": widget_id,
                "data": {"labels": labels, "values": values, "unit": unit}}
    if ctype == "Progress":
        text = _extract_text(node, elements)
        val = _num(_eval_value(node.props.get("value") or (node.children[1] if len(node.children) > 1 else None), elements), 0)
        maximum = _num(_eval_value(node.props.get("maximum") or (node.children[2] if len(node.children) > 2 else None), elements), 100)
        return {"kind": "progress", "title": title or "Progress", "id": widget_id,
                "data": {"text": text[:1000], "value": val, "maximum": maximum}}
    if kind == "text":
        return {"kind": "text", "title": title_override or "JARVIS", "id": widget_id,
                "data": {"text": _extract_text(node, elements)[:8000]}}
    return None


def compile_openui(text: str, *, root_name: str = "root", widget_id: str = "",
                   title: str = "JARVIS") -> tuple[dict | None, list[str], bool]:
    """Parse and compile OpenUI Lang text into one validated widget payload."""
    result = Parser(root_name=root_name).parse(text)
    action, errors = compile_root(result, root_name=root_name, widget_id=widget_id or None, title=title)
    return action, errors, result.incomplete


def compile_root(result: ParseResult, root_name: str = "root",
                 widget_id: str | None = None, title: str = "JARVIS") -> tuple[dict | None, list[str]]:
    """Compile a ParseResult into ONE cohesive JARVIS widget dict (plus errors)."""
    errors = list(result.errors)
    if not result.elements:
        return None, errors

    target_name = root_name if root_name in result.elements else result.statements[-1]
    root_node = result.elements[target_name]
    wid = widget_id or target_name

    if root_node.type not in CONTAINER_COMPONENTS:
        try:
            standalone = _compile_standalone(root_node, result.elements, wid, title, errors)
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
            return None, errors
        if standalone is not None:
            return standalone, errors

    state: dict = {}
    ctx = {"choice_idx": 1}
    try:
        children = _compile_view_node(root_node, result.elements, state, ctx, errors, frozenset({target_name}), 0)
        if not children:
            return None, errors

        layout = children[0] if len(children) == 1 and children[0]["type"] in ("column", "row") else {
            "type": "column",
            "children": children[:32],
        }
        spec = view_schema.validate_view({"state": state, "layout": layout, "width": 480})
    except (OSError, ValueError, RecursionError) as exc:
        errors.append(str(exc))
        return None, errors
    return {"id": wid, "kind": "view", "title": title or "JARVIS", "data": spec}, errors


class OpenUIWidgetBridge:
    """Stateful OpenUI Lang streamer targeting JARVIS-OS's WidgetStore."""

    def __init__(self, root_name: str = "root", widget_store: store.WidgetStore | None = None,
                 title: str = "JARVIS"):
        self.parser = Parser(root_name=root_name)
        self.store = widget_store
        self.title = title
        self._revisions: dict[str, int] = {}
        self._digests: dict[str, str] = {}

    def reset(self) -> None:
        self.parser.reset()
        self._digests.clear()

    def _next_revision(self, manager: store.WidgetStore, widget_id: str) -> int:
        key = f"id:{widget_id}"
        stored_ver = manager.state.get("versions", {}).get(key, {}).get("revision", 0)
        dismissed_ver = manager.state.get("dismissed", {}).get(key, {}).get("revision", 0)
        nxt = max(self._revisions.get(widget_id, 0), stored_ver, dismissed_ver) + 1
        self._revisions[widget_id] = nxt
        return nxt

    def feed(self, chunk: str, *, complete: bool = False, widget_id: str | None = None,
             presentation: str = "floating", expires_seconds: int = 0,
             reopen: bool = False, revision: int = 0) -> dict:
        if type(revision) is not int or not 0 <= revision <= 2**53 - 1:
            raise ValueError("Invalid widget revision")
        result = self.parser.feed(chunk)
        action, errors = compile_root(result, root_name=self.parser.root_name,
                                      widget_id=widget_id, title=self.title)
        actions: list[dict] = []
        if action is not None and not (complete and (errors or result.incomplete)):
            digest = hashlib.sha256(
                json.dumps([action["kind"], action["title"], action["data"]],
                           sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()
            changed = digest != self._digests.get(action["id"])
            if changed or complete:
                def _apply(manager: store.WidgetStore) -> dict:
                    rev = revision or (self._next_revision(manager, action["id"]) if changed else self._revisions.get(action["id"], 1))
                    action["revision"] = rev
                    candidate = store.make_native_widget(
                        action["kind"], action["title"], action["data"],
                        widget_id=action["id"], revision=rev, reopen=reopen,
                        expires_seconds=expires_seconds, presentation=presentation,
                    )
                    resp = manager.present(candidate)
                    if resp.get("status") == "presented":
                        self._revisions[action["id"]] = rev
                        self._digests[action["id"]] = digest
                    elif not resp.get("ok", True):
                        errors.append(str(resp.get("error", "present failed")))
                    elif resp.get("status") in ("dismissed", "stale"):
                        errors.append(f"widget {action['id']!r} not updated: {resp.get('status')}")
                    return manager.status()

                try:
                    if self.store is not None:
                        status = _apply(self.store)
                    else:
                        with store.locked_store() as manager:
                            status = _apply(manager)
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    errors.append(str(exc))
                    status = self.store.status() if self.store is not None else {"ok": False, "error": str(exc)}
            else:
                action["revision"] = self._revisions.get(action["id"], 0)
                status = self.store.status() if self.store is not None else {"ok": True}
            actions.append(action)
        else:
            status = self.store.status() if self.store is not None else {"ok": True}
        return {
            "incomplete": result.incomplete,
            "errors": errors,
            "actions": actions,
            "widget_id": action["id"] if action else None,
            "status": status,
        }
