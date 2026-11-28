# /// script
# requires-python = ">=3.10"
# dependencies = ["matplotlib>=3.9,<4", "numpy>=1.26"]
# ///
"""Render one chart spec (JSON, already validated by tools/plots.py) to a 1600x900 PNG.

Usage: python render_plot.py spec.json out.png (matplotlib and numpy installed), or uv run --quiet --script render_plot.py spec.json out.png
Follows the dataviz skill: fixed categorical order, thin marks, hairline grid, 2px surface gaps, direct labels only where they fit.
"""
import json
import math
import sys
import textwrap

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

W, H, DPI = 8.0, 4.5, 200
SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
CATEGORICAL = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
SEQUENTIAL = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5", "#2a78d6", "#256abf",
              "#1c5cab", "#184f95", "#104281", "#0d366b"]
UP, DOWN, TOTAL = CATEGORICAL[0], CATEGORICAL[7], INK2
GAP = 1.4  # 2 css px at 2x, in points
MAX_BAR_PX = 48  # 24 css px at 2x
FONT_CANDIDATES = ("Inter", "Segoe UI", "Arial", "Helvetica Neue", "Noto Sans", "DejaVu Sans")
VIET_SAMPLE = "Đóng góp theo kênh ạảãấầẩẫậắằẳẵặẹẻẽếềểễệ ơườởỡợ"


# --- fonts and text ---------------------------------------------------------------

def pick_font():
    """First candidate that has every Vietnamese glyph in the sample, so diacritics never fall back to boxes."""
    for name in FONT_CANDIDATES:
        try:
            path = font_manager.findfont(font_manager.FontProperties(family=name), fallback_to_default=False)
        except ValueError:
            continue
        face = font_manager.get_font(path)
        if all(face.get_char_index(ord(c)) for c in VIET_SAMPLE if c != " "):
            return name
    return "DejaVu Sans"


def fmt(v, spec, decimals=None):
    """Compact number: 1,284 / 12.9K / 4.2M, with the spec's prefix and suffix."""
    p, s = spec.get("prefix", ""), spec.get("suffix", "")
    d = spec.get("decimals") if decimals is None else decimals
    a = abs(v)
    if a >= 1e6:
        body = f"{v / 1e6:.{1 if d is None else d}f}M"
    elif a >= 1e3:
        body = f"{v / 1e3:.{1 if d is None else d}f}K"
    elif d is not None:
        body = f"{v:,.{d}f}"
    else:
        body = f"{v:,.2f}".rstrip("0").rstrip(".") if a < 100 else f"{v:,.0f}"
    return f"{'-' if body.startswith('-') else ''}{p}{body.lstrip('-')}{s}"


def tick_fmt(spec, prefix_key="prefix", suffix_key="suffix"):
    """Axis tick formatter: compact K/M with up to 2 decimals, trailing zeros trimmed, so odd steps (0.25, 2.5M) stay exact."""
    p, s = spec.get(prefix_key, ""), spec.get(suffix_key, "")

    def f(v, _pos=None):
        a = abs(v)
        scale, unit = (1e6, "M") if a >= 1e6 else (1e3, "K") if a >= 1e3 else (1, "")
        body = f"{abs(v) / scale:.2f}".rstrip("0").rstrip(".")
        return f"{'-' if v < 0 and body != '0' else ''}{p}{body}{unit}{s}"

    return f


def fmt_pct(v, _pos=None):
    return f"{v:.0f}%"


def text_on(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return INK if lum > 0.62 else "#ffffff"


def wrap(text, width):
    return "\n".join(textwrap.wrap(str(text), width=width, break_long_words=False)) or str(text)


# --- figure scaffolding --------------------------------------------------------------

class Frame:
    """Figure with title, subtitle, legend row and source note laid out in inches; plots draw into self.rect."""

    def __init__(self, spec, legend=None, left=0.5, right=0.45, bottom=0.5, extra_top=0.0):
        self.spec, self.left, self.right = spec, left, right
        self.fig = plt.figure(figsize=(W, H), dpi=DPI, facecolor=SURFACE)
        y = 0.28
        title = wrap(spec["title"], 62)
        self.fig.text(0.5 / W, 1 - y / H, title, color=INK, fontsize=14.5, fontweight="bold", va="top", ha="left", linespacing=1.15)
        y += 0.27 * (title.count("\n") + 1) + 0.04
        if spec.get("subtitle"):
            sub = wrap(spec["subtitle"], 104)
            self.fig.text(0.5 / W, 1 - y / H, sub, color=INK2, fontsize=9.5, va="top", ha="left", linespacing=1.25)
            y += 0.19 * (sub.count("\n") + 1) + 0.04
        if legend:
            y += 0.04
            self.legend(legend, y)
            y += 0.24 * self.legend_rows
        if spec.get("y_label"):
            self.ylabel_y = y + 0.06
            y += 0.24
        self.top = y + 0.08 + extra_top
        self.bottom = bottom + (0.2 if spec.get("source") else 0) + (0.24 if spec.get("x_label") else 0)
        if spec.get("source"):
            self.fig.text(0.5 / W, 0.18 / H, spec["source"], color=MUTED, fontsize=7.5, va="center", ha="left")

    def legend(self, entries, y):
        handles = [Line2D([], [], marker="o", ls="", color=c, markersize=6.5, markeredgewidth=0) for _, c in entries]
        labels = [n for n, _ in entries]
        chars = sum(len(n) + 4 for n in labels)
        self.legend_rows = 1 if chars <= 86 else 2
        ncol = math.ceil(len(entries) / self.legend_rows)
        self.fig.legend(handles, labels, loc="upper left", bbox_to_anchor=(0.5 / W, 1 - y / H), ncol=ncol, frameon=False,
                        handletextpad=0.2, columnspacing=1.5, fontsize=8.7, labelcolor=INK2, borderpad=0, borderaxespad=0,
                        labelspacing=0.5, handlelength=1.0)

    @property
    def axes_px(self):
        return (W - self.left - self.right) * DPI, (H - self.top - self.bottom) * DPI

    def axes(self):
        ax = self.fig.add_axes([self.left / W, self.bottom / H, (W - self.left - self.right) / W, (H - self.top - self.bottom) / H],
                               facecolor=SURFACE)
        style_axes(ax)
        if self.spec.get("y_label"):
            self.fig.text(0.5 / W, 1 - self.ylabel_y / H, self.spec["y_label"], color=INK2, fontsize=8.5, va="top", ha="left")
        if self.spec.get("x_label"):
            ax.set_xlabel(self.spec["x_label"], color=INK2, fontsize=8.7, labelpad=6)
        self.ax = ax
        return ax

    def fit_left(self, ax):
        """Widen the left margin so the y tick labels sit just inside the figure edge."""
        self.fig.canvas.draw()
        r = self.fig.canvas.get_renderer()
        width = max((t.get_window_extent(r).width for t in ax.get_yticklabels() if t.get_text()), default=0) / DPI
        self.left = max(0.5, width + 0.5 + 0.1)
        pos = ax.get_position()
        ax.set_position([self.left / W, pos.y0, (W - self.left - self.right) / W, pos.height])

    def save(self, path):
        self.fig.savefig(path, dpi=DPI, facecolor=SURFACE)
        plt.close(self.fig)


def style_axes(ax, grid_axis="y"):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.spines["bottom"].set_linewidth(0.7)
    ax.tick_params(axis="both", length=0, labelsize=8.7, labelcolor=INK2, pad=5)
    if grid_axis:
        ax.grid(axis=grid_axis, color=GRID, linewidth=0.7, linestyle="-")
    ax.set_axisbelow(True)


def text_width_px(ax, s, size, weight="normal"):
    r = ax.figure.canvas.get_renderer()
    t = ax.text(0, 0, s, fontsize=size, fontweight=weight)
    w = t.get_window_extent(r).width
    t.remove()
    return w


def bar_width(frame, n):
    slot = frame.axes_px[0] / max(n, 1)
    return min(0.62, MAX_BAR_PX / slot)


def wrap_width(n, left=0.95, right=0.45):
    return max(6, int((W - left - right) / max(n, 1) * 14))


def tick_bottom(labels):
    """Bottom margin (in) for category tick labels, from how many lines they wrap to."""
    return 0.34 + 0.17 * max(wrap(l, wrap_width(len(labels))).count("\n") + 1 for l in labels)


def wrapped_ticks(ax, labels, frame, size=8.7):
    width = max(6, int(frame.axes_px[0] / max(len(labels), 1) / DPI * 14))
    return [wrap(l, width) for l in labels]


def sparse_ticks(n, limit=8):
    if n <= limit:
        return list(range(n))
    step = (n - 1) / (limit - 1)
    return sorted({round(i * step) for i in range(limit)})


def series_colors(n):
    return CATEGORICAL[:n]


# --- stacked bar / area -----------------------------------------------------------------

def stacked_matrix(spec):
    vals = np.array([s["values"] for s in spec["series"]], dtype=float)
    if spec.get("mode") == "percent":
        totals = vals.sum(axis=0)
        totals[totals == 0] = 1
        vals = vals / totals * 100
    return vals


def stacked_bar(spec):
    series, cats = spec["series"], spec["categories"]
    colors = series_colors(len(series))
    f = Frame(spec, legend=list(zip([s["name"] for s in series], colors)) if len(series) > 1 else None, bottom=tick_bottom(cats))
    ax = f.axes()
    vals = stacked_matrix(spec)
    pct = spec.get("mode") == "percent"
    x = np.arange(len(cats))
    w = bar_width(f, len(cats))
    bottoms = np.zeros(len(cats))
    for i in range(len(series)):
        ax.bar(x, vals[i], bottom=bottoms, width=w, color=colors[i], edgecolor=SURFACE, linewidth=GAP, zorder=3)
        bottoms = bottoms + vals[i]
    ymax = 100 if pct else bottoms.max()
    ax.set_ylim(0, ymax * (1.0 if pct else 1.12))
    ax.spines["bottom"].set_zorder(5)
    ax.set_xlim(-0.6, len(cats) - 0.4)
    ax.set_xticks(x, wrapped_ticks(ax, cats, f))
    if pct:
        ax.yaxis.set_major_formatter(fmt_pct)
    else:
        ax.yaxis.set_major_formatter(tick_fmt(spec))
    f.fit_left(ax)
    if spec.get("segment_labels", pct):
        seg_px = f.axes_px[1] / ax.get_ylim()[1]
        cell_w = w * f.axes_px[0] / len(cats)
        cells = []
        for i in range(len(series)):
            below = vals[:i, :].sum(axis=0)
            for j in range(len(cats)):
                label = fmt_pct(vals[i][j]) if pct else fmt(series[i]["values"][j], spec)
                cells.append((x[j], below[j] + vals[i][j] / 2, label, vals[i][j] * seg_px, colors[i]))
        big = [c for c in cells if c[3] > 12]  # segments too thin to carry any label are ignored
        if all(h > 26 and cell_w > text_width_px(ax, label, 7.5) + 14 for _x, _y, label, h, _c in big):
            for cx, cy, label, _h, color in big:
                ax.text(cx, cy, label, ha="center", va="center", fontsize=7.5, color=text_on(color), zorder=4)
    if not pct:
        label_idx = range(len(cats)) if len(cats) <= 14 else sorted({0, len(cats) - 1, int(bottoms.argmax())})
        for j in label_idx:
            ax.text(x[j], bottoms[j] + ymax * 0.015, fmt(bottoms[j], spec), ha="center", va="bottom", fontsize=8, color=INK, zorder=4)
    return f


def stacked_area(spec):
    series, cats = spec["series"], spec["categories"]
    colors = series_colors(len(series))
    f = Frame(spec, legend=list(zip([s["name"] for s in series], colors)) if len(series) > 1 else None, bottom=0.45)
    ax = f.axes()
    vals = stacked_matrix(spec)
    pct = spec.get("mode") == "percent"
    x = np.arange(len(cats))
    polys = ax.stackplot(x, vals, colors=colors, linewidth=0.9, edgecolor=SURFACE, zorder=3)
    for p in polys:
        p.set_edgecolor(SURFACE)
    ax.set_xlim(0, len(cats) - 1)
    ax.set_ylim(0, 100 if pct else vals.sum(axis=0).max() * 1.08)
    ticks = sparse_ticks(len(cats))
    ax.set_xticks(ticks, [cats[i] for i in ticks])
    ax.yaxis.set_major_formatter(fmt_pct if pct else tick_fmt(spec))
    f.fit_left(ax)
    return f


# --- waterfall ---------------------------------------------------------------------------------

def waterfall(spec):
    steps = spec["steps"]
    labels = {"total": "Total", "up": "Increase", "down": "Decrease", **spec.get("legend", {})}
    run, bars = 0.0, []
    for s in steps:
        kind = s.get("kind", "delta")
        if kind == "start":
            lo, hi, run, color = 0.0, s["value"], s["value"], TOTAL
        elif kind == "total":
            lo, hi, color = 0.0, run, TOTAL
        else:
            lo, hi = run, run + s["value"]
            run, color = hi, UP if s["value"] >= 0 else DOWN
        bars.append({"label": s["label"], "lo": min(lo, hi), "hi": max(lo, hi), "end": hi, "color": color, "value": hi - lo if kind == "delta" else hi, "kind": kind})
    used = []
    for key, color in (("total", TOTAL), ("up", UP), ("down", DOWN)):
        if any(b["color"] == color for b in bars):
            used.append((labels[key], color))
    f = Frame(spec, legend=used if len(used) > 1 else None, bottom=tick_bottom([s["label"] for s in steps]))
    ax = f.axes()
    x = np.arange(len(bars))
    w = bar_width(f, len(bars))
    for i, b in enumerate(bars):
        ax.bar(i, b["hi"] - b["lo"], bottom=b["lo"], width=w, color=b["color"], edgecolor=SURFACE, linewidth=GAP, zorder=3)
    for i in range(len(bars) - 1):
        ax.plot([i + w / 2, i + 1 - w / 2], [bars[i]["end"]] * 2, color=AXIS, linewidth=0.7, zorder=2)
    ymax = max(b["hi"] for b in bars)
    ymin = min(0, min(b["lo"] for b in bars))
    span = ymax - ymin
    ax.set_ylim(ymin - (span * 0.06 if ymin < 0 else 0), ymax + span * 0.12)
    ax.set_xlim(-0.6, len(bars) - 0.4)
    ax.set_xticks(x, wrapped_ticks(ax, [b["label"] for b in bars], f))
    ax.yaxis.set_major_formatter(tick_fmt(spec))
    ax.axhline(0, color=AXIS, linewidth=0.7, zorder=2)
    for i, b in enumerate(bars):
        signed = b["value"] if b["kind"] == "delta" else b["end"]
        text = ("+" if signed > 0 and b["kind"] == "delta" else "") + fmt(signed, spec)
        up = signed >= 0
        ax.text(i, b["hi"] + span * 0.015 if up else b["lo"] - span * 0.015, text, ha="center", va="bottom" if up else "top", fontsize=8.2, color=INK, zorder=4)
    f.fit_left(ax)
    return f


# --- scatter / bubble ---------------------------------------------------------------------------

def place_labels(ax, pts, sizes_pt, texts, fontsize=8.2):
    """Greedy label placement: first of 8 candidate offsets whose box hits no earlier label, point or edge."""
    fig = ax.figure
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    axbox = ax.get_window_extent(r)
    px = DPI / 72
    placed, taken = [], []
    disp = ax.transData.transform(pts)
    for (x, y), rad in zip(disp, sizes_pt):
        taken.append((x - rad * px, y - rad * px, x + rad * px, y + rad * px))
    out = []
    for k, (txt, (x, y), rad) in enumerate(zip(texts, disp, sizes_pt)):
        t = ax.text(0, 0, txt, fontsize=fontsize)
        bb = t.get_window_extent(r)
        t.remove()
        tw, th = bb.width, bb.height
        gap = (rad + 3) * px
        cands = [(gap, -th / 2), (-gap - tw, -th / 2), (-tw / 2, gap), (-tw / 2, -gap - th),
                 (gap * 0.75, gap * 0.75), (-gap * 0.75 - tw, gap * 0.75), (gap * 0.75, -gap * 0.75 - th), (-gap * 0.75 - tw, -gap * 0.75 - th)]
        best, best_cost = None, None
        for dx, dy in cands:
            box = (x + dx, y + dy, x + dx + tw, y + dy + th)
            cost = sum(overlap(box, o) for o in placed) + sum(overlap(box, o) for j, o in enumerate(taken) if j != k)
            if box[0] < axbox.x0 or box[2] > axbox.x1 or box[1] < axbox.y0 or box[3] > axbox.y1:
                cost += 1e6
            if best_cost is None or cost < best_cost:
                best, best_cost = (dx, dy, box), cost
            if cost == 0:
                break
        dx, dy, box = best
        placed.append(box)
        out.append((txt, (x + dx, y + dy)))
    for txt, (x, y) in out:
        ax.text(*ax.transData.inverted().transform((x, y)), txt, fontsize=fontsize, color=INK, va="bottom", ha="left", zorder=6)


def overlap(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0


def scatter(spec):
    pts = spec["points"]
    groups = list(dict.fromkeys(p["group"] for p in pts if p.get("group")))
    color_of = {g: CATEGORICAL[i] for i, g in enumerate(groups)}
    sizes = [p.get("size") for p in pts]
    bubble = all(s is not None for s in sizes)
    f = Frame(spec, legend=[(g, color_of[g]) for g in groups] if len(groups) > 1 else None, bottom=0.5, right=0.55)
    ax = f.axes()
    xs, ys = np.array([p["x"] for p in pts], float), np.array([p["y"] for p in pts], float)
    if bubble:
        smax = max(sizes) or 1
        area = [40 + 760 * (s / smax) for s in sizes]
    else:
        area = [70] * len(pts)
    colors = [color_of.get(p.get("group"), CATEGORICAL[0]) for p in pts]
    ax.scatter(xs, ys, s=area, c=colors, alpha=0.88, edgecolors=SURFACE, linewidths=GAP, zorder=4)
    px = (xs.max() - xs.min()) or 1
    py = (ys.max() - ys.min()) or 1
    ax.set_xlim(min(xs.min() - px * 0.12, 0 if xs.min() >= 0 and xs.min() < px * 0.3 else xs.min() - px * 0.12), xs.max() + px * 0.14)
    ax.set_ylim(min(ys.min() - py * 0.15, 0 if ys.min() >= 0 and ys.min() < py * 0.3 else ys.min() - py * 0.15), ys.max() + py * 0.15)
    style_axes(ax, grid_axis="both")
    ax.xaxis.set_major_formatter(tick_fmt(spec, "x_prefix", "x_suffix"))
    ax.yaxis.set_major_formatter(tick_fmt(spec))
    for key, line, axis in (("x_ref", ax.axvline, "x"), ("y_ref", ax.axhline, "y")):
        ref = spec.get(key)
        if ref:
            line(ref["value"], color=AXIS, linewidth=1.0, zorder=2)
            lim = ax.get_ylim() if axis == "y" else ax.get_xlim()
            if ref.get("label"):
                if axis == "y":
                    ax.text(ax.get_xlim()[1], ref["value"], " " + ref["label"], fontsize=7.8, color=INK2, va="bottom", ha="right", zorder=3)
                else:
                    ax.text(ref["value"], lim[1], ref["label"] + " ", fontsize=7.8, color=INK2, va="top", ha="right", zorder=3)
    f.fit_left(ax)
    radii = [math.sqrt(a) / 2 for a in area]
    place_labels(ax, list(zip(xs, ys)), radii, [p["label"] for p in pts])
    if bubble and spec.get("size_label"):
        f.fig.text((W - 0.45) / W, 0.18 / H, spec['size_label'], color=MUTED, fontsize=7.5, ha="right", va="center")
    return f


# --- heatmap -----------------------------------------------------------------------------------

def heatmap(spec):
    rows, cols = spec["rows"], spec["columns"]
    data = np.array([[np.nan if v is None else v for v in r] for r in spec["values"]], dtype=float)
    f = Frame(spec, bottom=0.45, right=0.45, extra_top=0.1)
    ax = f.axes()
    ax.grid(False)
    cmap = LinearSegmentedColormap.from_list("seq", SEQUENTIAL)
    vmin, vmax = np.nanmin(data), np.nanmax(data)
    rng = (vmax - vmin) or 1
    masked = np.ma.masked_invalid(data)
    ax.pcolormesh(masked, cmap=cmap, vmin=vmin, vmax=vmax, edgecolors=SURFACE, linewidth=GAP, zorder=3)
    ax.set_facecolor(GRID)
    ax.set_xlim(0, len(cols))
    ax.set_ylim(len(rows), 0)
    ax.set_xticks(np.arange(len(cols)) + 0.5, wrapped_ticks(ax, cols, f))
    ax.set_yticks(np.arange(len(rows)) + 0.5, rows)
    ax.spines["bottom"].set_visible(False)
    f.fit_left(ax)
    cell_w, cell_h = f.axes_px[0] / len(cols), f.axes_px[1] / len(rows)
    cell_decimals = spec.get("decimals", 1 if vmax >= 1e6 else 0)
    for i in range(len(rows)):
        for j in range(len(cols)):
            if np.isnan(data[i][j]):
                continue
            label = fmt(data[i][j], spec, decimals=cell_decimals)
            if cell_w > text_width_px(ax, label, 7.5) + 12 and cell_h > 24:
                fill = cmap((data[i][j] - vmin) / rng)
                hexfill = "#%02x%02x%02x" % tuple(int(c * 255) for c in fill[:3])
                ax.text(j + 0.5, i + 0.5, label, ha="center", va="center", fontsize=7.5, color=text_on(hexfill), zorder=4)
    # scale legend, top right: low value, gradient, high value
    gx, gy, gw = W - 0.45 - 0.75 - 1.4, H - f.top + 0.06, 1.4
    cax = f.fig.add_axes([gx / W, gy / H, gw / W, 0.09 / H])
    cax.imshow(np.linspace(0, 1, 256)[None, :], aspect="auto", cmap=cmap)
    cax.set_axis_off()
    f.fig.text((gx - 0.08) / W, (gy + 0.045) / H, fmt(vmin, spec), fontsize=7.8, color=INK2, ha="right", va="center")
    f.fig.text((gx + gw + 0.08) / W, (gy + 0.045) / H, fmt(vmax, spec), fontsize=7.8, color=INK2, ha="left", va="center")
    return f


# --- small multiples ---------------------------------------------------------------------------

def small_multiples(spec):
    series, cats = spec["series"], spec["categories"]
    n = len(series)
    ncols = min(spec.get("panel_columns") or (3 if n > 4 else n), n)
    nrows = math.ceil(n / ncols)
    f = Frame(spec, bottom=0.42, extra_top=0.28)
    ymax = max(max(s["values"]) for s in series)
    ymin = min(0, min(min(s["values"]) for s in series))
    locator = matplotlib.ticker.MaxNLocator(3, steps=[1, 2, 2.5, 5, 10])
    ticks = locator.tick_values(ymin, ymax)
    top = ticks[-1]
    gs = f.fig.add_gridspec(nrows, ncols, left=1.05 / W, right=1 - 0.3 / W, top=1 - f.top / H, bottom=f.bottom / H, wspace=0.3, hspace=0.62)
    xs = np.arange(len(cats))
    pad = (len(cats) - 1) * 0.3  # room on the right for the end label
    for k, s in enumerate(series):
        ax = f.fig.add_subplot(gs[k // ncols, k % ncols], facecolor=SURFACE)
        style_axes(ax)
        ax.plot(xs, s["values"], color=CATEGORICAL[0], linewidth=1.5, solid_capstyle="round", zorder=3)
        ax.plot([xs[-1]], [s["values"][-1]], "o", color=CATEGORICAL[0], markersize=6, markeredgecolor=SURFACE, markeredgewidth=GAP, zorder=4)
        ax.set_ylim(min(ticks[0], ymin), top)
        ax.set_xlim(0, len(cats) - 1 + pad)
        ax.set_yticks(ticks)
        ax.yaxis.set_major_formatter(tick_fmt(spec))
        ax.tick_params(labelsize=7.5)
        ax.tick_params(labelleft=k % ncols == 0)
        last_row = k + ncols >= n
        ax.set_xticks([0, len(cats) - 1] if last_row else [], [cats[0], cats[-1]] if last_row else [])
        if last_row:
            labels = ax.get_xticklabels()
            labels[0].set_ha("left")
            labels[1].set_ha("right")
            ax.tick_params(axis="x", labelsize=7.5)
        ax.set_title(s["name"], loc="left", fontsize=9, fontweight="bold", color=INK, pad=6)
        ax.annotate(fmt(s["values"][-1], spec), (xs[-1], s["values"][-1]), xytext=(7, 0), textcoords="offset points", fontsize=7.8,
                    color=INK, ha="left", va="center", zorder=5)
    return f


# --- response curve -----------------------------------------------------------------------------

def response_curve(spec):
    lines, x = spec["lines"], np.array(spec["x"], float)
    colors = series_colors(len(lines))
    f = Frame(spec, legend=list(zip([l["name"] for l in lines], colors)) if len(lines) > 1 else None, bottom=0.5, right=0.45)
    ax = f.axes()
    ymin, ymax = 0, 0
    for l, c in zip(lines, colors):
        y = np.array(l["y"], float)
        if l.get("lower") and l.get("upper"):
            ax.fill_between(x, l["lower"], l["upper"], color=c, alpha=0.14, linewidth=0, zorder=2)
            ymin = min(ymin, min(l["lower"]))
            ymax = max(ymax, max(l["upper"]))
        ymin = min(ymin, y.min())
        ymax = max(ymax, y.max())
        ax.plot(x, y, color=c, linewidth=1.6, solid_capstyle="round", zorder=3)
    shared = {l.get("current_x", spec.get("current_x")) for l in lines}
    for l, c in zip(lines, colors):
        cx = l.get("current_x", spec.get("current_x"))
        if cx is not None:
            ax.plot([cx], [np.interp(cx, x, l["y"])], "o", color=c, markersize=7.5, markeredgecolor=SURFACE, markeredgewidth=GAP, zorder=5)
    if len(shared) == 1 and None not in shared:
        cx = shared.pop()
        ax.axvline(cx, color=AXIS, linewidth=0.9, zorder=1)
        ax.text(cx, 1.0, " " + spec.get("current_label", "Current"), transform=ax.get_xaxis_transform(), fontsize=7.8, color=INK2, va="top", ha="left")
    ax.set_xlim(x.min(), x.max())
    span = ymax - ymin or 1
    ax.set_ylim(ymin - (span * 0.08 if ymin < 0 else 0), ymax + span * 0.08)
    if spec.get("x_labels"):
        ax.set_xticks(x, spec["x_labels"])
    else:
        ax.xaxis.set_major_formatter(tick_fmt(spec, "x_prefix", "x_suffix"))
    ax.yaxis.set_major_formatter(tick_fmt(spec))
    f.fit_left(ax)
    if len(lines) <= 4:
        f.fig.canvas.draw()
        ends = sorted(((l["y"][-1], l["name"], c) for l, c in zip(lines, colors)), key=lambda e: e[0])
        pix = [ax.transData.transform((x[-1], e[0]))[1] for e in ends]
        if all(b - a > 14 for a, b in zip(pix, pix[1:])):
            f.right = 1.1
            pos = ax.get_position()
            ax.set_position([pos.x0, pos.y0, (W - f.left - f.right) / W, pos.height])
            for yv, name, _c in ends:
                ax.annotate(f"{name}", (x[-1], yv), xytext=(6, 0), textcoords="offset points", fontsize=8, color=INK2, va="center", ha="left", annotation_clip=False)
    return f


# --- entry ----------------------------------------------------------------------------------------

RENDERERS = {"stacked_bar": stacked_bar, "stacked_area": stacked_area, "waterfall": waterfall, "scatter": scatter,
             "heatmap": heatmap, "small_multiples": small_multiples, "response_curve": response_curve}


def main(spec_path, out_path):
    with open(spec_path, encoding="utf-8") as fh:
        spec = json.load(fh)
    font = pick_font()
    plt.rcParams.update({"font.family": [font, "DejaVu Sans"], "axes.unicode_minus": False, "text.color": INK})
    RENDERERS[spec["type"]](spec).save(out_path)
    print(json.dumps({"font": font, "type": spec["type"]}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
