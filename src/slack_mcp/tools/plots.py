"""plots tools: charts Slack cannot draw natively, rendered to PNG by render_plot.py and posted as an image.

The server process stays stdlib-only: matplotlib/numpy live in render_plot.py, run in a subprocess.
Contract: TOOLS = {name: (fn, description, input_schema)}, READ_ONLY and DESTRUCTIVE name sets.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

from ..guard import preflight_write
from ..webapi import CH, TS, B, I, S, action_enum, schema
from .messages import post_image

TOOLSET = "plots"
RENDERER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "render_plot.py")
RENDER_TIMEOUT = 300  # the first uv run downloads matplotlib and numpy
PLOT_TYPES = ("stacked_bar", "stacked_area", "waterfall", "scatter", "heatmap", "small_multiples", "response_curve")
MAX_SERIES = 8  # the categorical palette has eight validated slots
MAX_SCATTER_GROUPS = 3  # only the first three slots validate for all-pairs (scatter, bubble)
MAX_TITLE, MAX_SUBTITLE, MAX_SOURCE = 120, 240, 160
STEP_KINDS = ("start", "delta", "total")


# --- validation ------------------------------------------------------------------------

def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def _num(v):
    """Numeric strings such as "2" or "1.5" become numbers: some clients send matrix cells and values as strings. Anything else passes through."""
    if isinstance(v, str):
        try:
            f = float(v.strip())
        except ValueError:
            return v
        return int(f) if v.strip().lstrip("+-").isdigit() else f
    return v


def _str(value, what, limit=None, required=True):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} must be a non-empty string")
    if limit and len(value) > limit:
        raise ValueError(f"{what} is {len(value)} chars, max {limit}")
    return value


def _list(value, what, minimum=1, maximum=None):
    if not isinstance(value, list) or len(value) < minimum:
        raise ValueError(f"{what} must be a list with at least {minimum} item(s)")
    if maximum and len(value) > maximum:
        raise ValueError(f"{what} has {len(value)} items, max {maximum}")
    return value


def _numbers(values, what, length=None, non_negative=False, allow_none=False):
    _list(values, what)
    if length is not None and len(values) != length:
        raise ValueError(f"{what} has {len(values)} values, expected {length}")
    values = [v if v is None and allow_none else _num(v) for v in values]
    for v in values:
        if v is None and allow_none:
            continue
        if not _is_number(v):
            raise ValueError(f"{what} must contain only numbers, got {v!r}")
        if non_negative and v < 0:
            raise ValueError(f"{what} must not contain negative values (got {v})")
    return values


def _series(spec, categories, non_negative=False, minimum=1, maximum=MAX_SERIES):
    series, clean = _list(spec.get("series"), "series", minimum, maximum), []
    for s in series:
        if not isinstance(s, dict):
            raise ValueError("each series must be an object {name, values}")
        name = _str(s.get("name"), "series name", 60)
        clean.append({"name": name, "values": _numbers(s.get("values"), f"series {name!r} values", len(categories), non_negative)})
    if len({s["name"] for s in clean}) != len(clean):
        raise ValueError("series names must be unique")
    return clean


def _categories(spec, key="categories", maximum=60):
    cats = _list(spec.get(key), key, 1, maximum)
    return [_str(str(c) if _is_number(c) else c, f"{key} item", 60) for c in cats]


def _stacked(spec, out, area):
    out["categories"] = _categories(spec, maximum=100 if area else 40)
    if area and len(out["categories"]) < 2:
        raise ValueError("stacked_area needs at least 2 categories")
    out["series"] = _series(spec, out["categories"], non_negative=True)
    if spec.get("mode", "absolute") not in ("absolute", "percent"):
        raise ValueError("mode must be absolute or percent")
    out["mode"] = spec.get("mode", "absolute")
    if out["mode"] == "percent" and any(sum(s["values"][i] for s in out["series"]) == 0 for i in range(len(out["categories"]))):
        raise ValueError("percent mode needs a non-zero total in every category")
    if "segment_labels" in spec:
        out["segment_labels"] = bool(spec["segment_labels"])


def _waterfall(spec, out):
    steps = _list(spec.get("steps"), "steps", 2, 24)
    clean = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            raise ValueError("each step must be an object {label, value, kind}")
        s = {**s, "value": _num(s.get("value"))}
        kind = s.get("kind", "start" if i == 0 and s.get("value") is not None else "delta")
        if kind not in STEP_KINDS:
            raise ValueError(f"step kind must be one of {', '.join(STEP_KINDS)}")
        step = {"label": _str(s.get("label"), "step label", 40), "kind": kind}
        if kind != "total" or s.get("value") is not None:
            if not _is_number(s.get("value")):
                raise ValueError(f"step {s['label']!r} needs a numeric value")
            step["value"] = s["value"]
        clean.append(step)
    if clean[0]["kind"] == "total":
        raise ValueError("the first step must be a start or delta, not a total")
    if "start" in {s["kind"] for s in clean[1:]}:
        raise ValueError("only the first step can be a start")
    run = 0.0
    for s in clean:
        if s["kind"] == "start":
            run = s["value"]
        elif s["kind"] == "delta":
            run += s["value"]
        elif "value" in s and abs(s["value"] - run) > 1e-6 * max(1.0, abs(run)):
            raise ValueError(f"total step {s['label']!r} says {s['value']} but the running sum is {run}")
    out["steps"] = clean
    if spec.get("legend"):
        legend = spec["legend"]
        if not isinstance(legend, dict) or set(legend) - {"total", "up", "down"}:
            raise ValueError("legend must be an object with optional keys total, up, down")
        out["legend"] = {k: _str(v, f"legend {k}", 30) for k, v in legend.items()}


def _scatter(spec, out):
    points = _list(spec.get("points"), "points", 2, 60)
    clean = []
    for p in points:
        if not isinstance(p, dict):
            raise ValueError("each point must be an object {label, x, y, size?, group?}")
        p = {**p, "x": _num(p.get("x")), "y": _num(p.get("y")), "size": _num(p.get("size"))}
        for k in ("x", "y"):
            if not _is_number(p.get(k)):
                raise ValueError(f"point {p.get('label')!r} needs a numeric {k}")
        point = {"label": _str(p.get("label"), "point label", 40), "x": p["x"], "y": p["y"]}
        if p.get("size") is not None:
            if not _is_number(p["size"]) or p["size"] < 0:
                raise ValueError(f"point {p['label']!r}: size must be a non-negative number")
            point["size"] = p["size"]
        if p.get("group") is not None:
            point["group"] = _str(p["group"], "point group", 40)
        clean.append(point)
    if len({"size" in p for p in clean}) > 1:
        raise ValueError("give every point a size (bubble chart) or none")
    groups = {p["group"] for p in clean if "group" in p}
    if groups and any("group" not in p for p in clean):
        raise ValueError("give every point a group or none")
    if len(groups) > MAX_SCATTER_GROUPS:
        raise ValueError(f"scatter supports at most {MAX_SCATTER_GROUPS} groups (colours stay distinguishable); fold the rest into 'Other' or use small_multiples")
    out["points"] = clean
    for key in ("x_ref", "y_ref"):
        ref = spec.get(key)
        if isinstance(ref, dict):
            ref = {**ref, "value": _num(ref.get("value"))}
        if ref is not None:
            if not isinstance(ref, dict) or not _is_number(ref.get("value")):
                raise ValueError(f"{key} must be an object {{value, label?}}")
            out[key] = {"value": ref["value"], **({"label": _str(ref["label"], f"{key} label", 40)} if ref.get("label") else {})}
    for key in ("size_label", "x_prefix", "x_suffix"):
        if spec.get(key):
            out[key] = _str(spec[key], key, 40)


def _heatmap(spec, out):
    rows = _list(spec.get("rows"), "rows", 1, 20)
    cols = _list(spec.get("columns"), "columns", 1, 40)
    out["rows"] = [_str(str(r), "row label", 40) for r in rows]
    out["columns"] = [_str(str(c), "column label", 40) for c in cols]
    values = _list(spec.get("values"), "values", len(rows), len(rows))
    out["values"] = [_numbers(r, "a values row", len(cols), allow_none=True) for r in values]
    if all(v is None for r in out["values"] for v in r):
        raise ValueError("values has no numbers")


def _small_multiples(spec, out):
    out["categories"] = _categories(spec, maximum=200)
    if len(out["categories"]) < 2:
        raise ValueError("small_multiples needs at least 2 categories")
    out["series"] = _series(spec, out["categories"], minimum=2, maximum=12)
    if spec.get("panel_columns") is not None:
        if not isinstance(spec["panel_columns"], int) or not 1 <= spec["panel_columns"] <= 6:
            raise ValueError("panel_columns must be an integer 1-6")
        out["panel_columns"] = spec["panel_columns"]


def _response_curve(spec, out):
    x = _numbers(spec.get("x"), "x")
    if len(x) < 2 or any(b <= a for a, b in zip(x, x[1:])):
        raise ValueError("x must have at least 2 strictly increasing numbers")
    out["x"] = x
    lines = _list(spec.get("lines"), "lines", 1, MAX_SERIES)
    clean = []
    for l in lines:
        if not isinstance(l, dict):
            raise ValueError("each line must be an object {name, y, lower?, upper?, current_x?}")
        line = {"name": _str(l.get("name"), "line name", 60), "y": _numbers(l.get("y"), f"line {l.get('name')!r} y", len(x))}
        if (l.get("lower") is None) != (l.get("upper") is None):
            raise ValueError(f"line {l['name']!r}: give both lower and upper or neither")
        if l.get("lower") is not None:
            line["lower"] = _numbers(l["lower"], f"line {l['name']!r} lower", len(x))
            line["upper"] = _numbers(l["upper"], f"line {l['name']!r} upper", len(x))
            if any(lo > hi for lo, hi in zip(line["lower"], line["upper"])):
                raise ValueError(f"line {l['name']!r}: lower exceeds upper")
        if l.get("current_x") is not None:
            line["current_x"] = _in_range(l["current_x"], x, "current_x")
        clean.append(line)
    if len({l["name"] for l in clean}) != len(clean):
        raise ValueError("line names must be unique")
    out["lines"] = clean
    if spec.get("current_x") is not None:
        out["current_x"] = _in_range(spec["current_x"], x, "current_x")
    if spec.get("current_label"):
        out["current_label"] = _str(spec["current_label"], "current_label", 30)
    if spec.get("x_labels") is not None:
        out["x_labels"] = [_str(str(v), "x_labels item", 20) for v in _list(spec["x_labels"], "x_labels", len(x), len(x))]
    for key in ("x_prefix", "x_suffix"):
        if spec.get(key):
            out[key] = _str(spec[key], key, 20)


def _in_range(value, x, what):
    value = _num(value)
    if not _is_number(value) or not x[0] <= value <= x[-1]:
        raise ValueError(f"{what} must be a number within the x range {x[0]}..{x[-1]}")
    return value


def validate_spec(spec):
    """Check a plot request and return the clean spec handed to the renderer; raises ValueError naming the problem."""
    kind = spec.get("type")
    if kind not in PLOT_TYPES:
        raise ValueError(f"type must be one of {', '.join(PLOT_TYPES)}")
    out = {"type": kind, "title": _str(spec.get("title"), "title", MAX_TITLE)}
    for key, limit in (("subtitle", MAX_SUBTITLE), ("source", MAX_SOURCE), ("x_label", 60), ("y_label", 80), ("prefix", 8), ("suffix", 8)):
        if spec.get(key):
            out[key] = _str(spec[key], key, limit)
    if spec.get("decimals") is not None:
        if not isinstance(spec["decimals"], int) or not 0 <= spec["decimals"] <= 4:
            raise ValueError("decimals must be an integer 0-4")
        out["decimals"] = spec["decimals"]
    {"stacked_bar": lambda: _stacked(spec, out, area=False), "stacked_area": lambda: _stacked(spec, out, area=True),
     "waterfall": lambda: _waterfall(spec, out), "scatter": lambda: _scatter(spec, out), "heatmap": lambda: _heatmap(spec, out),
     "small_multiples": lambda: _small_multiples(spec, out), "response_curve": lambda: _response_curve(spec, out)}[kind]()
    return out


# --- rendering and posting ----------------------------------------------------------------

def renderer_command(script):
    """This interpreter when matplotlib and numpy are importable (the plots extra), else uv running the script's inline dependencies."""
    if all(importlib.util.find_spec(m) for m in ("matplotlib", "numpy")):
        return [sys.executable, "-I", script]
    uv = shutil.which("uv")
    if uv:
        return [uv, "run", "--quiet", "--no-project", "--script", script]
    raise RuntimeError("matplotlib and numpy are not installed and uv was not found: install them with `pip install 'slack-user-mcp[plots]'` "
                       "(or `uv tool install 'slack-user-mcp[plots]'`), or install uv so the renderer can fetch them on demand")


def render(spec, out_path):
    """Run render_plot.py in a subprocess; returns the renderer's one-line JSON (chosen font, type)."""
    with tempfile.TemporaryDirectory(prefix="slack-plot-") as tmp:
        # run a copy: uv refuses a script that sits inside its own cache, which is where uvx installs the package
        script = shutil.copyfile(RENDERER, os.path.join(tmp, "render_plot.py"))
        cmd = renderer_command(script)
        spec_path = os.path.join(tmp, "spec.json")
        with open(spec_path, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False)
        proc = subprocess.run([*cmd, spec_path, out_path], capture_output=True, text=True, encoding="utf-8", timeout=RENDER_TIMEOUT)
    if proc.returncode != 0:
        raise RuntimeError(f"render_plot.py failed ({proc.returncode}): {proc.stderr.strip()[-1500:]}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _alt_text(spec):
    parts = [spec["title"]] + ([spec["subtitle"]] if spec.get("subtitle") else [])
    return f"{spec['type'].replace('_', ' ')}: " + ". ".join(parts)


def post_plot(type, title, channel_id=None, thread_ts=None, text=None, alt_text=None, save_to=None, **spec):
    """Render a chart to PNG and post it as an image; without channel_id only render to save_to."""
    clean = validate_spec({"type": type, "title": title, **spec})
    if not channel_id and not save_to:
        raise ValueError("give channel_id to post, or save_to to only render")
    if channel_id:
        preflight_write(channel_id)
    with tempfile.TemporaryDirectory(prefix="slack-plot-") as tmp:
        path = os.path.expanduser(save_to) if save_to else os.path.join(tmp, f"{type}.png")
        if not path.lower().endswith(".png"):
            raise ValueError("save_to must end in .png")
        info = render(clean, path)
        result = {"type": type, "font": info["font"]}
        if save_to:
            result["path"] = path
        if channel_id:
            result.update(post_image(channel_id, path, alt_text=alt_text or _alt_text(clean), text=text, thread_ts=thread_ts))
        return result


# --- tool definition -----------------------------------------------------------------------

_NUMS = {"type": "array", "items": {"type": "number"}}
_CELL = {"type": ["number", "null"]}
_REF = {"type": "object", "description": "{value, label?}", "properties": {"value": {"type": "number"}, "label": S}, "required": ["value"]}
_SERIES = {"type": "array", "description": "[{name, values}] up to 8, values aligned with categories", "items": {
    "type": "object", "properties": {"name": S, "values": _NUMS}, "required": ["name", "values"]}}

PLOT_DESC = (
    "Render a chart Slack cannot draw natively to a 1600x900 PNG (dataviz palette, font with Vietnamese diacritics) and post it as an image; "
    "omit channel_id and give save_to to only render. type and fields: "
    "stacked_bar: categories, series, mode absolute|percent, segment_labels. "
    "stacked_area: categories, series, mode. "
    "waterfall: steps [{label, value, kind start|delta|total}] (start = base from 0, delta = floating +/-, total = running sum; e.g. base, channels, total), legend {total, up, down} names for the legend (default Total, Increase, Decrease). "
    "scatter: points [{label, x, y, size?, group?}] (size makes a bubble chart; at most 3 groups), x_ref/y_ref {value, label}, size_label, x_prefix/x_suffix. "
    "heatmap: rows, columns, values (matrix, null = empty). "
    "small_multiples: categories, series (2-12, shared y), panel_columns. "
    "response_curve: x (increasing), lines [{name, y, lower?, upper?, current_x?}], current_x, current_label, x_labels. "
    "Common: title, subtitle, source, x_label, y_label, prefix, suffix (value units), decimals. "
    "Validated locally before rendering; combo/dual-axis is not offered, use small_multiples."
)

TOOLS = {
    "slack_post_plot": (post_plot, PLOT_DESC, schema({
        "type": action_enum(*PLOT_TYPES),
        "title": {**S, "description": "Chart title (drawn on the image, max 120 chars)"},
        "channel_id": {**CH, "description": "Where to post; omit with save_to to only render"},
        "subtitle": S, "source": {**S, "description": "Source note at the bottom of the image"},
        "x_label": S, "y_label": S, "prefix": {**S, "description": "Value prefix, e.g. $"}, "suffix": {**S, "description": "Value suffix, e.g. x or %"},
        "decimals": I,
        "categories": {"type": "array", "items": S, "description": "stacked_bar, stacked_area, small_multiples: x labels"},
        "series": _SERIES,
        "mode": {"type": "string", "enum": ["absolute", "percent"]},
        "segment_labels": B,
        "steps": {"type": "array", "description": "waterfall: [{label, value, kind}]", "items": {
            "type": "object", "properties": {"label": S, "value": {"type": "number"}, "kind": {"type": "string", "enum": list(STEP_KINDS)}}, "required": ["label"]}},
        "legend": {"type": "object", "description": "waterfall: legend names", "properties": {"total": S, "up": S, "down": S}},
        "points": {"type": "array", "description": "scatter: [{label, x, y, size?, group?}]", "items": {
            "type": "object", "properties": {"label": S, "x": {"type": "number"}, "y": {"type": "number"}, "size": {"type": "number"}, "group": S},
            "required": ["label", "x", "y"]}},
        "x_ref": _REF, "y_ref": _REF, "size_label": S, "x_prefix": S, "x_suffix": S,
        "rows": {"type": "array", "items": S}, "columns": {"type": "array", "items": S},
        "values": {"type": "array", "items": {"type": "array", "items": _CELL}, "description": "heatmap matrix of numbers, rows x columns (null = empty cell)"},
        "panel_columns": I,
        "x": _NUMS, "x_labels": {"type": "array", "items": S},
        "lines": {"type": "array", "description": "response_curve: [{name, y, lower?, upper?, current_x?}]", "items": {
            "type": "object", "properties": {"name": S, "y": _NUMS, "lower": _NUMS, "upper": _NUMS, "current_x": {"type": "number"}}, "required": ["name", "y"]}},
        "current_x": {"type": "number"}, "current_label": S,
        "thread_ts": TS,
        "text": {"type": "string", "description": "Optional line above the image (also the notification fallback)"},
        "alt_text": S,
        "save_to": {"type": "string", "description": "Local .png path to keep the rendered image"},
    }, ["type", "title"])),
}
READ_ONLY = set()
DESTRUCTIVE = set()
