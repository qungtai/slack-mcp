"""Draw mcpb/icon.png: a white speech bubble holding three rising bars on a blue rounded square. Original artwork, 512x512 with transparency.

Developer tool, not part of the package: needs matplotlib (uv run --extra plots python mcpb/make_icon.py).
"""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Polygon  # noqa: E402

BLUE, WHITE = "#2a78d6", "#ffffff"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")

fig = plt.figure(figsize=(5.12, 5.12), dpi=100)
fig.patch.set_alpha(0)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, 512)
ax.set_ylim(0, 512)
ax.axis("off")
ax.add_patch(FancyBboxPatch((16, 16), 480, 480, boxstyle="round,pad=0,rounding_size=104", fc=BLUE, ec="none"))
ax.add_patch(FancyBboxPatch((92, 168), 328, 224, boxstyle="round,pad=0,rounding_size=48", fc=WHITE, ec="none"))
ax.add_patch(Polygon([(148, 190), (148, 112), (226, 180)], closed=True, fc=WHITE, ec="none", joinstyle="round"))
for i, h in enumerate((56, 96, 136)):
    ax.add_patch(FancyBboxPatch((160 + i * 70, 208), 44, h, boxstyle="round,pad=0,rounding_size=8", fc=BLUE, ec="none"))
fig.savefig(OUT, dpi=100, transparent=True)
