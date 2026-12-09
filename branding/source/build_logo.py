"""Build the forgeron logo kit (symbol, small cut, wordmark, lockups) as clean SVG."""
import math, sys
from pathlib import Path

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
FER, BRAISE, CRAIE = "#1D1B18", "#E8590C", "#F3EEE7"

def f(v):
    v = round(v, 2)
    return ("%g" % v) if v != int(v) else str(int(v))

class Pen:
    """Emits absolute path data after scaling by s and translating by (ox, oy)."""
    def __init__(self, ox=0, oy=0, s=1): self.ox, self.oy, self.s = ox, oy, s
    def p(self, x, y): return f"{f(self.ox + self.s * x)} {f(self.oy + self.s * y)}"
    def r(self, v): return f(self.s * v)
    def path(self, *ops):
        out = []
        for op in ops:
            c, *a = op
            if c in "ML": out.append(c + self.p(*a))
            elif c == "H": out.append("H" + f(self.ox + self.s * a[0]))
            elif c == "V": out.append("V" + f(self.oy + self.s * a[0]))
            elif c == "C": out.append("C" + " ".join(self.p(a[i], a[i + 1]) for i in (0, 2, 4)))
            elif c == "A":  # rx, large, sweep, x, y
                out.append(f"A{self.r(a[0])} {self.r(a[0])} 0 {a[1]} {a[2]} " + self.p(a[3], a[4]))
            elif c == "Z": out.append("Z")
        return " ".join(out)
    def rect(self, x0, y0, x1, y1): return self.path(("M", x0, y0), ("H", x1), ("V", y1), ("H", x0), ("Z",))

# ---------- symbol (256 grid). Face 48 high, fold leg 28, gap 6 ----------
def anvil(pen):
    body = pen.path(("M", 24, 60), ("H", 198), ("V", 94), ("H", 232), ("V", 108), ("H", 200),
                    ("C", 188, 112, 184, 124, 184, 140), ("C", 184, 164, 200, 176, 216, 180), ("V", 200),
                    ("H", 88), ("V", 180), ("C", 104, 176, 120, 164, 120, 140), ("C", 120, 124, 116, 112, 104, 108),
                    ("H", 88), ("C", 64, 108, 40, 94, 24, 70), ("Z",))
    fold = pen.path(("M", 204, 60), ("L", 232, 88), ("H", 204), ("Z",))
    return body, fold
SYM_BBOX = (24, 60, 232, 200)

# ---------- small-size cut: heavier face, bigger fold, wider waist ----------
def anvil_small(pen):
    body = pen.path(("M", 16, 48), ("H", 180), ("V", 108), ("H", 240), ("V", 128), ("H", 200),
                    ("C", 184, 132, 176, 144, 176, 156), ("C", 176, 168, 196, 176, 216, 178), ("V", 208),
                    ("H", 56), ("V", 178), ("C", 76, 176, 96, 168, 96, 156), ("C", 96, 144, 88, 132, 72, 128),
                    ("C", 44, 126, 24, 96, 16, 68), ("Z",))
    fold = pen.path(("M", 192, 48), ("L", 240, 96), ("H", 192), ("Z",))
    return body, fold

# ---------- wordmark: geometric lowercase, x-height 112, stroke 24, bowls R58/r34 ----------
def ring(pen, cx, cy, R, r):
    return (pen.path(("M", cx - R, cy), ("A", R, 1, 1, cx + R, cy), ("A", R, 1, 1, cx - R, cy), ("Z",)) + " " +
            pen.path(("M", cx - r, cy), ("A", r, 1, 0, cx + r, cy), ("A", r, 1, 0, cx - r, cy), ("Z",)))

def L_f(pen):
    return [pen.path(("M", 12, -124), ("A", 40, 0, 1, 52, -164), ("H", 70), ("V", -140), ("H", 52),
                     ("A", 16, 0, 0, 36, -124), ("Z",)),
            pen.rect(12, -126, 36, 0), pen.rect(0, -112, 64, -88)]
def L_o(pen): return [ring(pen, 58, -56, 58, 34)]
def L_r(pen):
    return [pen.rect(0, -112, 24, 0),
            pen.path(("M", 0, -64), ("A", 48, 0, 1, 48, -112), ("H", 66), ("V", -88), ("H", 48),
                     ("A", 24, 0, 0, 24, -64), ("Z",))]
def L_n(pen):
    return [pen.rect(0, -112, 24, 0), pen.rect(72, -66, 96, 0),
            pen.path(("M", 0, -64), ("A", 48, 0, 1, 96, -64), ("H", 72), ("A", 24, 0, 0, 24, -64), ("Z",))]
def L_e(pen):
    a = math.radians(35)
    ox, oy = 58 + 58 * math.cos(a), -56 + 58 * math.sin(a)
    ix, iy = 58 + 34 * math.cos(a), -56 + 34 * math.sin(a)
    sx_o, sx_i = 58 + math.sqrt(58**2 - 12**2), 58 + math.sqrt(34**2 - 12**2)   # ring starts under the bar
    return [pen.path(("M", sx_o, -44), ("A", 58, 1, 0, ox, oy), ("L", ix, iy), ("A", 34, 1, 1, sx_i, -44), ("Z",)),
            pen.rect(20, -68, 100, -44)]
def L_g(pen):
    return [ring(pen, 58, -56, 58, 34), pen.rect(92, -112, 116, 10),
            pen.path(("M", 116, 8), ("A", 58, 0, 1, 0, 8), ("H", 24), ("A", 34, 0, 0, 92, 8), ("Z",))]

WORD = [(L_f, 0), (L_o, 76), (L_r, 206), (L_g, 282), (L_e, 408), (L_r, 538), (L_o, 614), (L_n, 744)]
WORD_W, ASC, DESC, XH = 840, 164, 66, 112

def wordmark(ox, base, s):
    paths = []
    for fn, x in WORD:
        paths += fn(Pen(ox + s * x, base, s))
    return paths

# ---------- SVG assembly ----------
def svg(view, title, groups, w=None, h=None):
    vx, vy, vw, vh = view
    w = w or vw; h = h or vh
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{f(vx)} {f(vy)} {f(vw)} {f(vh)}" width="{f(w)}" height="{f(h)}" role="img" aria-labelledby="title">',
           f'  <title id="title">{title}</title>']
    for gid, color, paths in groups:
        out.append(f'  <g id="{gid}" fill="{color}">')
        out += [f'    <path fill-rule="evenodd" d="{p}"/>' for p in paths]
        out.append("  </g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"

def write(name, text): (OUT / name).write_text(text)

for suffix, body_c in (("", FER), ("-on-dark", CRAIE)):
    b, fo = anvil(Pen())
    write(f"forgeron-symbol{suffix}.svg", svg((0, 0, 256, 256), "forgeron", [("anvil", body_c, [b]), ("fold", BRAISE, [fo])]))
    b, fo = anvil_small(Pen())
    write(f"forgeron-symbol-small{suffix}.svg", svg((0, 0, 256, 256), "forgeron", [("anvil", body_c, [b]), ("fold", BRAISE, [fo])]))

    # horizontal lockup: f ascender aligns with the anvil top, x-height centred on the symbol
    s = 72 / XH
    base = 60 + ASC * s
    sym = anvil(Pen(-8, 0))
    word = wordmark(264, base, s)
    right = 264 + WORD_W * s
    write(f"forgeron-horizontal{suffix}.svg",
          svg((0, 44, right + 16, 180), "forgeron",
              [("anvil", body_c, [sym[0]]), ("fold", BRAISE, [sym[1]]), ("wordmark", body_c, word)]))

    # stacked lockup
    s2 = 0.5
    ww = WORD_W * s2
    W = ww + 48
    sx = (W - 208) / 2 - 24
    sym = anvil(Pen(sx, -44))          # symbol top at y=16
    base2 = 16 + 140 + 36 + ASC * s2
    word = wordmark(24, base2, s2)
    H = base2 + DESC * s2 + 20
    write(f"forgeron-stacked{suffix}.svg",
          svg((0, 0, W, H), "forgeron",
              [("anvil", body_c, [sym[0]]), ("fold", BRAISE, [sym[1]]), ("wordmark", body_c, word)]))

    # wordmark only
    write(f"forgeron-wordmark{suffix}.svg",
          svg((-8, -ASC - 8, WORD_W + 16, ASC + DESC + 16), "forgeron", [("wordmark", body_c, wordmark(0, 0, 1))]))
print("ok")

# favicon tile: small cut in craie + braise on a fer rounded square (works on light and dark tab bars)
s = 0.8
b, fo = anvil_small(Pen(128 - s * 128, 124 - s * 128, s))
tile = '<rect width="256" height="256" rx="56" fill="%s"/>' % FER
txt = svg((0, 0, 256, 256), "forgeron", [("anvil", CRAIE, [b]), ("fold", BRAISE, [fo])])
write("forgeron-icon-tile.svg", txt.replace('  <g id="anvil"', "  " + tile + '\n  <g id="anvil"', 1))
