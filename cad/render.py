"""README için renkli montaj görselleri üretir: python cad/render.py"""
import sys
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

sys.path.insert(0, str(Path(__file__).parent))
import cancik_cad as cc

OUT = cc.OUT


def tris(shape, tol=0.4):
    verts, faces = shape.tessellate(tol, 0.3)
    v = np.array([(p.x, p.y, p.z) for p in verts])
    return v[np.array(faces)]


def collect(asm):
    items = []
    for name, child in asm.objects.items():
        if child.obj is None:
            continue
        shape = child.obj.val() if hasattr(child.obj, "val") else child.obj
        shape = cc.cq.Compound.makeCompound([s for s in child.obj.vals()]) if hasattr(child.obj, "vals") else shape
        col = child.color.toTuple() if child.color else (0.5, 0.5, 0.5, 1)
        items.append((name, tris(shape), col))
    return items


def draw(items, path, elev, azim, skip=(), title=None):
    light = np.array([0.4, -0.6, 0.9]); light /= np.linalg.norm(light)
    all_t, all_c = [], []
    for name, t, col in items:
        if name in skip:
            continue
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
        shade = 0.45 + 0.55 * np.abs(n @ light)
        c = np.clip(np.outer(shade, col[:3]) + 0.06, 0, 1)
        a = np.full((len(t), 1), col[3] if len(col) > 3 else 1.0)
        all_t.append(t); all_c.append(np.hstack([c, a]))
    t = np.vstack(all_t); c = np.vstack(all_c)
    fig = plt.figure(figsize=(9, 7), dpi=130)
    ax = fig.add_subplot(111, projection="3d")
    ax.add_collection3d(Poly3DCollection(t, facecolors=c, edgecolors="none"))
    pts = t.reshape(-1, 3)
    lo, hi = pts.min(0), pts.max(0); mid = (lo + hi) / 2; r = (hi - lo).max() / 2
    ax.set_xlim(mid[0] - r, mid[0] + r); ax.set_ylim(mid[1] - r, mid[1] + r); ax.set_zlim(mid[2] - r, mid[2] + r)
    ax.set_box_aspect((1, 1, 1)); ax.view_init(elev=elev, azim=azim); ax.set_axis_off()
    if title:
        ax.set_title(title, fontsize=13)
    fig.savefig(path, bbox_inches="tight", facecolor="white"); plt.close(fig)
    print("->", path)


if __name__ == "__main__":
    head, cover, base, shell = cc.make_head(), cc.make_back_cover(), cc.make_base_plate(), cc.make_shell()
    items = collect(cc.make_assembly(head, cover, base, shell))
    draw(items, OUT / "render_front.png", 22, 35, title="Cancik - full assembly")
    # "Açık" hali: ekranda gözler, çenede yeşil ışık
    zh = 3.0 + cc.BASE_T + cc.SHELL_H
    xf = cc.HEAD_X + cc.HEAD_D / 2 - cc.VISOR[3] - 0.2
    on = []
    for n, tr, col in items:
        if n == "oled_1in3":
            col = (0.02, 0.02, 0.03, 1)
        if n == "ws2812_stick":
            continue
        on.append((n, tr, col))
    for sy in (-1, 1):
        eye = cc.cq.Workplane("YZ").rect(11, 15).extrude(0.4).edges("|X").fillet(4.5) \
            .translate((xf, sy * 8.5, zh + cc.OLED_Z))
        on.append(("eye", tris(eye.val()), (0.85, 1.0, 0.95, 1)))
    glow = cc.cq.Workplane("YZ").rect(cc.LED_SLOT[0], 5).extrude(0.4).edges("|X").fillet(2.4) \
        .translate((cc.HEAD_X + cc.HEAD_D / 2 + 0.6, 0, zh + cc.LED_Z))
    on.append(("glow", tris(glow.val()), (0.0, 1.0, 0.43, 1)))
    draw(on, OUT / "render_finished.png", 14, 28, title="Cancik - finished (eyes + signature light on)")
    draw(items, OUT / "render_back.png", 25, 215, skip=("back_cover", "body_shell"), title="Shell and back cover off")
    draw(items, OUT / "render_side.png", 5, 90, title="Side view")
    hp = [("head", tris(head.val()), (0.15, 0.15, 0.15, 1))]
    draw(hp, OUT / "render_head_front.png", 15, 20, title="Head (printed part)")
