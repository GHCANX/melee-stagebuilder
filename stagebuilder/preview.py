"""Render a bake plan to a PNG: the screenshot Melee Unlocked shows for an imported stage (Mods page preview).

Flat 2D drawing of what the bake produces: backgrounds, shapes in depth order (texture colour x tint), props as
silhouettes, moving shapes with their path, spawns. Needs Pillow."""
import math

from PIL import Image, ImageDraw, ImageFont

# Average colour of each bank texture (stagedoc.TEXTURES order); the editor uses the same table.
TEX_RGB = [(96, 170, 72), (130, 95, 60), (140, 140, 140), (165, 75, 55), (170, 120, 70), (160, 170, 180),
           (180, 225, 245), (230, 90, 30), (220, 195, 130), (150, 150, 160), (235, 235, 235), (60, 120, 200),
           (200, 195, 180), (120, 125, 130), (245, 245, 250), (40, 30, 70)]
BG = {"sky": ((70, 130, 230), (200, 225, 250)), "space": ((8, 6, 20), (30, 22, 60)),
      "sunset": ((70, 40, 100), (250, 150, 70)), "night": ((8, 12, 36), (40, 52, 105)),
      "host": ((60, 70, 110), (150, 160, 190))}
PROP_RGB = [(80, 160, 80), (115, 205, 100), (190, 185, 175), (225, 185, 125), (110, 210, 110), (235, 230, 215),
            (235, 60, 60), (255, 200, 120)]
PROP_BOX = [(0, 16, 28, 32), (0, 7, 26, 14), (0, 5.5, 17, 11), (0, 6, 12, 12), (0, 8.5, 13, 17), (0, 15, 13, 30),
            (6, 16, 16, 32), (0, 11.5, 8, 23)]


def _font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def render(plan, path, size=(960, 540)):
    W, H = size
    top, bot = BG.get(plan["backgrounds"][0], BG["sky"])
    im = Image.new("RGB", size)
    grad = ImageDraw.Draw(im)
    for y in range(H):
        t = y / (H - 1)
        grad.line([(0, y), (W, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    px = im.load()
    if plan["backgrounds"][0] == "space":
        import random
        rnd = random.Random(7)
        for _ in range(220):
            x, y = rnd.randrange(W), rnd.randrange(H)
            v = rnd.randrange(150, 255)
            px[x, y] = (v, v, v)
    d = ImageDraw.Draw(im, "RGBA")
    l, r, t, b = plan["points"]["camera"]
    sx = (W - 40) / (r - l)
    sy = (H - 60) / (t - b)
    s = min(sx, sy)
    cx, cy = (l + r) / 2, (t + b) / 2

    def P(x, y):
        return (W / 2 + (x - cx) * s, H / 2 - 10 - (y - cy) * s)

    tint = plan.get("light", [255, 255, 255])
    if tint in ([0, 0, 0],):
        tint = [255, 255, 255]

    def shade(rgb, k=1.0, extra=(255, 255, 255)):
        return tuple(max(0, min(255, int(rgb[i] * extra[i] / 255 * tint[i] / 255 * k))) for i in range(3))

    items = [(m["z"], "mesh", m, None) for m in plan["static"]]
    items += [(m["z"], "mesh", m, mv) for mv in plan["movers"] for m in mv["meshes"]]
    items += [(p["z"], "prop", p, None) for p in plan["props"]]
    for z, kind, m, mv in sorted(items, key=lambda q: q[0]):
        k = 0.65 if z < -10 else 1.0
        if kind == "prop":
            bx, by, bw, bh = PROP_BOX[m["kind"]]
            sc, a = m["scale"], math.radians(m["rot"])
            corners = [(bx - bw / 2, by - bh / 2), (bx + bw / 2, by - bh / 2), (bx + bw / 2, by + bh / 2),
                       (bx - bw / 2, by + bh / 2)]
            pts = [P(m["x"] + (u * math.cos(a) - v * math.sin(a)) * sc, m["y"] + (u * math.sin(a) + v * math.cos(a)) * sc)
                   for u, v in corners]
            d.polygon(pts, fill=shade(PROP_RGB[m["kind"]], k) + (235,))
            continue
        pts = [P(x, y) for x, y in m["outline"]]
        fill = shade(TEX_RGB[m["texture"]], k, m["tint"])
        d.polygon(pts, fill=fill + (255,), outline=shade(fill, 0.6) + (255,))
        if mv:
            a = mv["anim"]
            c = P(*mv["pivot"])
            if a["type"] == "move":
                e = P(mv["pivot"][0] + a["dx"], mv["pivot"][1] + a["dy"])
                d.line([c, e], fill=(255, 255, 255, 200), width=3)
                d.ellipse([e[0] - 5, e[1] - 5, e[0] + 5, e[1] + 5], outline=(255, 255, 255, 220), width=2)
            else:
                rr = 18
                d.arc([c[0] - rr, c[1] - rr, c[0] + rr, c[1] + rr], 30, 330, fill=(255, 255, 255, 220), width=3)
    f = _font(14)
    nat = plan.get("native") or {}
    bh_colors = {"crumble": (245, 158, 11), "bounce": (34, 197, 94), "conveyor": (56, 189, 248), "breakable": (239, 68, 68)}
    bh_tag = {"crumble": "CR", "bounce": "BN", "conveyor": "CV", "breakable": "BK"}
    for bh in nat.get("behaviours", []):
        name = bh.get("name")
        if name in bh_tag:
            q = P(bh["x"], bh["y"])
            col = bh_colors[name]
            d.rounded_rectangle([q[0] - 13, q[1] - 9, q[0] + 13, q[1] + 9], radius=4,
                                fill=(15, 18, 28, 210), outline=col + (240,), width=2)
            d.text((q[0] - 9, q[1] - 7), bh_tag[name], fill=col, font=f)
    for ob in nat.get("objects", []):
        q = P(ob["x"], ob["y"] + 6)
        is_flip = ob.get("name") == "flipper"
        col = (244, 114, 182) if is_flip else (56, 189, 248)
        d.ellipse([q[0] - 9, q[1] - 9, q[0] + 9, q[1] + 9], fill=(15, 18, 28, 210), outline=col + (240,), width=2)
        d.text((q[0] - 4, q[1] - 8), "F" if is_flip else "S", fill=col, font=f)
    for i, (x, y) in enumerate(plan["points"]["spawns"]):
        q = P(x, y + 6)
        d.ellipse([q[0] - 9, q[1] - 9, q[0] + 9, q[1] + 9], fill=(20, 20, 30, 200), outline=(255, 255, 255, 230), width=2)
        d.text((q[0] - 4, q[1] - 8), str(i + 1), fill=(255, 255, 255), font=f)
    d.rectangle([0, H - 44, W, H], fill=(0, 0, 0, 150))
    d.text((16, H - 38), plan["name"], fill=(255, 255, 255), font=_font(26))
    im.save(path)
    return path
