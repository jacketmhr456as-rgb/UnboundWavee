"""Icon set variety — the favicon a crawler and a browser both read.

The current site ships one SVG mark chosen by the theme and a single 16x16 ICO
built from the persona colour. Two consequences:

  * an ICO with one 256-pixel body and a 16x16 header is not a valid multi-size
    icon; a browser that asks for 32 px gets a stretched 16 px image, and an
    icon-checker reports the file as broken — the opposite of "a real site"
  * the mark set is tied to four themes, so two installs on the same theme share
    the same picture

This module draws, per deploy:

  * which mark family the SVG favicon uses (independent of the theme, so two
    installs on the same theme still differ)
  * the corner radius and the gradient direction of the mark
  * a *real* multi-size ICO: 16, 32 and 48 px bodies, each drawn at its size
    (nearest-neighbour scaling of a 16 px body would be visibly wrong)

It produces bytes, not a directive, so `site.py` writes the result directly and
nothing here runs at request time.
"""
import hashlib
import re
import secrets
import struct

# mark families a product icon plausibly uses; the SVG body is built from these
MARKS = {
    "summit": '<path d="M6 24 L16 8 L26 24 Z" fill="#fff" opacity=".95"/>',
    "orbit": '<circle cx="16" cy="16" r="9" fill="none" stroke="#fff" stroke-width="3"/>'
             '<circle cx="16" cy="7" r="3" fill="#fff"/>',
    "stack": '<rect x="7" y="19" width="18" height="4" rx="2" fill="#fff"/>'
             '<rect x="9" y="13" width="14" height="4" rx="2" fill="#fff" opacity=".8"/>'
             '<rect x="11" y="7" width="10" height="4" rx="2" fill="#fff" opacity=".6"/>',
    "pulse": '<path d="M5 17 h5 l3 -7 l4 14 l3 -9 h7" fill="none" stroke="#fff" '
             'stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>',
    "fold": '<path d="M7 7 h18 v18 h-18 z" fill="#fff" opacity=".35"/>'
            '<path d="M7 7 h9 v9 h-9 z" fill="#fff"/>',
    "ring": '<circle cx="16" cy="16" r="8" fill="none" stroke="#fff" stroke-width="4"/>'
            '<circle cx="16" cy="16" r="2.5" fill="#fff"/>',
    "grid": '<rect x="6" y="6" width="9" height="9" rx="2" fill="#fff"/>'
            '<rect x="17" y="6" width="9" height="9" rx="2" fill="#fff" opacity=".65"/>'
            '<rect x="6" y="17" width="9" height="9" rx="2" fill="#fff" opacity=".65"/>'
            '<rect x="17" y="17" width="9" height="9" rx="2" fill="#fff"/>',
    "arrow": '<path d="M8 24 L16 9 L24 24" fill="none" stroke="#fff" stroke-width="4" '
             'stroke-linecap="round" stroke-linejoin="round"/>',
}

RADII = (0, 2, 4, 6, 8)
SIZES = (16, 32, 48)


def _u32(*parts):
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def shape(seed=None, edge=None):
    """One per-deploy icon shape."""
    seed = seed if seed is not None else secrets.token_hex(16)
    names = sorted(MARKS)
    return {
        "mark": names[_u32(seed, "mark") % len(names)],
        "radius": RADII[_u32(seed, "rad") % len(RADII)],
        "gradient": _u32(seed, "grad") % 2 == 0,
        "sizes": list(SIZES),
    }


def fresh(seed=None, edge=None):
    """Stored form (identity keeps it under "iconshape")."""
    return shape(seed, edge)


def valid(s):
    if not isinstance(s, dict):
        return False
    # isinstance first: an unhashable stored mark (a list/dict from a damaged
    # identity file) raised TypeError on `in MARKS` and crashed the repair
    # path instead of being repaired; and 4.0 == 4 let a float radius/sizes
    # through to be exported verbatim ("4.0"), which the site then rejected
    return bool(isinstance(s.get("mark"), str) and s["mark"] in MARKS
                and isinstance(s.get("radius"), int)
                and not isinstance(s.get("radius"), bool)
                and s["radius"] in RADII
                and isinstance(s.get("gradient"), bool)
                and isinstance(s.get("sizes"), list)
                and len(s["sizes"]) == len(SIZES)
                and all(isinstance(x, int) and not isinstance(x, bool)
                        for x in s["sizes"])
                and s["sizes"] == list(SIZES))


def _color(v, fallback="#2f6fed"):
    """A #rrggbb colour or the fallback: colours land raw in SVG attributes
    and are parsed as hex in the ICO, so anything else is rejected here."""
    return v if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else fallback


def svg(s, color, accent):
    """The SVG favicon body for this shape."""
    if not isinstance(s, dict):
        s = {}
    color, accent = _color(color), _color(accent, "#16b8a6")
    g = ('<linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
         f'<stop offset="0" stop-color="{color}"/><stop offset="1" stop-color="{accent}"/>'
         '</linearGradient>') if s.get("gradient") else ''
    fill = 'url(#g)' if s.get("gradient") else color
    r = s.get("radius") if (isinstance(s.get("radius"), int)
                            and not isinstance(s.get("radius"), bool)
                            and s["radius"] in RADII) else 0
    # an unhashable mark raised TypeError in dict.get; fall back instead
    body = MARKS.get(s["mark"], MARKS["summit"]) if isinstance(s.get("mark"), str) \
        else MARKS["summit"]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
            f'<defs>{g}</defs>'
            f'<rect width="32" height="32" rx="{r}" fill="{fill}"/>'
            f'{body}</svg>')


def _bmp(size, color, accent, radius):
    """One DIB body for a given pixel size: a rounded square with a light mark.

    Drawn pixel by pixel on purpose — a 16 px body scaled up to 48 px is the
    thing an icon checker flags, and the whole point here is that the file is a
    real icon.
    """
    c = _color(color).lstrip("#")
    a = _color(accent, "#16b8a6").lstrip("#")
    ar, ag, ab = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    xr, xg, xb = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
    half = size / 2.0
    # BGRA, bottom-up, as the ICO format stores a 32-bit DIB
    px = bytearray()
    for y in range(size):
        for x in range(size):
            # rounded corners: outside the radius the pixel is transparent
            dx = abs(x - half + 0.5)
            dy = abs(y - half + 0.5)
            corner = dx > (half - radius) and dy > (half - radius)
            if corner:
                d = ((dx - (half - radius)) ** 2 + (dy - (half - radius)) ** 2) ** 0.5
                if d > radius:
                    px += bytes((0, 0, 0, 0))
                    continue
            # a soft diagonal band gives the icon a mark without a second draw
            t = (x + y) / (2.0 * size)
            r = int(ar + (xr - ar) * t)
            g = int(ag + (xg - ag) * t)
            b = int(ab + (xb - ab) * t)
            # the mark: a light diagonal stroke through the middle third
            if abs((x - y)) <= max(1, size // 12) and size * 0.22 <= x <= size * 0.78:
                r = g = b = 255
            px += bytes((b, g, r, 255))
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(px), 0, 0, 0, 0)
    and_mask = b"\0" * (((size + 31) // 32) * 4 * size)
    return header + bytes(px) + and_mask


def ico(s, color, accent):
    """A real multi-size ICO: one image entry per size, each drawn at its size."""
    if not isinstance(s, dict):
        s = {}
    # only the drawn sizes: a stored 100000 would allocate a giant DIB
    sizes = list(SIZES)
    radius = (s["radius"] if (isinstance(s.get("radius"), int)
                              and not isinstance(s.get("radius"), bool)
                              and s["radius"] in RADII) else 0) * 2
    bodies = [(sz, _bmp(sz, color, accent, min(radius * sz // 32, sz // 2))) for sz in sizes]
    out = bytearray(struct.pack("<HHH", 0, 1, len(bodies)))
    offset = 6 + 16 * len(bodies)
    for sz, body in bodies:
        out += struct.pack("<BBBBHHII", sz % 256, sz % 256, 0, 0, 1, 32, len(body), offset)
        offset += len(body)
    for _sz, body in bodies:
        out += body
    return bytes(out)