"""Generated artwork for the public website.

Everything here is vector artwork drawn from the persona (its colours, its kind,
its shape language), so a page carries real illustrations instead of empty
placeholders — and every install draws slightly different ones, because the
same seed that picks the theme also drives the drawing.

No external images, no stock photo, nothing to license: a product site that
ships its own illustrations looks exactly like a product site that ships its
own illustrations.
"""

# A small library of abstract marks. Each is a set of paths drawn inside a
# 0..120 canvas; the persona's colours are injected from its palette. The set
# is broad enough that two unrelated products never land on the same drawing.
_MARKS = {
    "wave": '<path d="M4 60 q14 -34 28 0 t28 0 t28 0 t28 0" fill="none" stroke="{a}" stroke-width="7" stroke-linecap="round"/>',
    "bars": '<rect x="10" y="52" width="14" height="40" rx="4" fill="{a}"/><rect x="34" y="34" width="14" height="58" rx="4" fill="{b}"/>'
            '<rect x="58" y="20" width="14" height="72" rx="4" fill="{a}"/><rect x="82" y="44" width="14" height="48" rx="4" fill="{b}"/>',
    "nodes": '<circle cx="24" cy="30" r="9" fill="{a}"/><circle cx="92" cy="26" r="7" fill="{b}"/>'
             '<circle cx="62" cy="70" r="10" fill="{a}"/><circle cx="100" cy="88" r="6" fill="{b}"/>'
             '<path d="M30 34 L56 64 M66 62 L92 32 M72 74 L94 84" stroke="{b}" stroke-width="3" fill="none"/>',
    "layers": '<path d="M60 12 L108 38 L60 64 L12 38 Z" fill="{a}" opacity=".9"/>'
              '<path d="M60 44 L108 70 L60 96 L12 70 Z" fill="{b}" opacity=".7"/>',
    "orbit": '<circle cx="60" cy="60" r="44" fill="none" stroke="{a}" stroke-width="5" opacity=".55"/>'
             '<circle cx="60" cy="16" r="9" fill="{b}"/><circle cx="60" cy="60" r="18" fill="{a}"/>',
    "grid": '<rect x="12" y="12" width="34" height="34" rx="6" fill="{a}"/><rect x="56" y="12" width="34" height="34" rx="6" fill="{b}" opacity=".65"/>'
            '<rect x="12" y="56" width="34" height="34" rx="6" fill="{b}" opacity=".65"/><rect x="56" y="56" width="34" height="34" rx="6" fill="{a}"/>',
    "pulse": '<path d="M6 62 h22 l10 -28 l14 52 l12 -34 h50" fill="none" stroke="{a}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>',
    "fold": '<path d="M14 14 h92 v92 h-92 z" fill="{b}" opacity=".35"/><path d="M14 14 h46 v46 h-46 z" fill="{a}"/>'
            '<path d="M60 60 h46 v46 h-46 z" fill="{a}" opacity=".6"/>',
    "ring": '<circle cx="60" cy="60" r="34" fill="none" stroke="{a}" stroke-width="10"/>'
            '<circle cx="60" cy="60" r="16" fill="{b}"/>',
    "arrow": '<path d="M18 92 L60 26 L102 92" fill="none" stroke="{a}" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>'
             '<path d="M40 92 L60 62 L80 92" fill="none" stroke="{b}" stroke-width="6" stroke-linecap="round"/>',
    "stack": '<rect x="18" y="70" width="84" height="16" rx="8" fill="{b}" opacity=".55"/>'
             '<rect x="26" y="46" width="68" height="16" rx="8" fill="{a}" opacity=".8"/>'
             '<rect x="36" y="22" width="48" height="16" rx="8" fill="{a}"/>',
    "wheel": '<circle cx="60" cy="60" r="42" fill="none" stroke="{b}" stroke-width="4" opacity=".5"/>'
             '<path d="M60 18 v42 l30 30" fill="none" stroke="{a}" stroke-width="6" stroke-linecap="round"/>'
             '<circle cx="60" cy="60" r="7" fill="{a}"/>',
}

# Map the persona kind to a mark family, so the art reads as belonging to the
# product (a video product gets motion, a finance product gets structure).
_FOR_KIND = {
    "video": ("wave", "pulse", "layers"),
    "messaging": ("nodes", "pulse", "fold"),
    "weather": ("wave", "orbit", "grid"),
    "pm": ("grid", "stack", "fold"),
    "sync": ("orbit", "layers", "ring"),
    "shipping": ("arrow", "stack", "bars"),
    "collab": ("nodes", "grid", "fold"),
    "cdn": ("grid", "layers", "stack"),
    "audio": ("wave", "ring", "pulse"),
    "health": ("pulse", "ring", "arrow"),
    "booking": ("arrow", "stack", "wheel"),
    "finance": ("bars", "stack", "wheel"),
}

_CANVAS = 'viewBox="0 0 120 120" fill="none" xmlns="http://www.w3.org/2000/svg"'


def _attr(v):
    """Escape a value interpolated into an SVG attribute (colours come from
    persona data today, but nothing here should trust that)."""
    import html
    return html.escape(str(v), quote=True)


def _pick(kind, rng):
    # a non-string kind (bad persona data) raised TypeError on the dict
    # lookup if unhashable, taking the whole site build down over artwork
    family = _FOR_KIND.get(kind) if isinstance(kind, str) else None
    return rng.choice(family or ("grid", "orbit", "wave"))


def feature_art(kind, color, accent, rng, variant=0):
    """One 120x120 illustration for a feature card."""
    mark = _MARKS[_pick(kind, rng)]
    color, accent = _attr(color), _attr(accent)
    return (f'<svg {_CANVAS} width="120" height="120" aria-hidden="true">'
            f'<rect width="120" height="120" rx="26" fill="{color}" opacity=".12"/>'
            + mark.format(a=color, b=accent) + '</svg>')


def hero_art(kind, color, accent, rng):
    """A larger composition for the hero panel: the mark, a soft backdrop and
    two orbiting accents, sized for a 520x420 slot."""
    mark = _MARKS[_pick(kind, rng)]
    color, accent = _attr(color), _attr(accent)
    # gradient ids must be unique per document: two hero panels on one page
    # with the fixed ids hbg/hln both rendered with the first one's colours
    import hashlib
    _gid = hashlib.sha256(f"{kind}:{color}:{accent}:{mark}".encode()).hexdigest()[:8]
    return f'''<svg viewBox="0 0 520 420" width="520" height="420" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
<defs><radialGradient id="hbg-{_gid}" cx=".35" cy=".3" r=".85"><stop offset="0" stop-color="{color}" stop-opacity=".35"/>
<stop offset="1" stop-color="{color}" stop-opacity="0"/></radialGradient>
<linearGradient id="hln-{_gid}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{color}"/><stop offset="1" stop-color="{accent}"/></linearGradient></defs>
<rect width="520" height="420" rx="28" fill="#11151d"/>
<rect width="520" height="420" rx="28" fill="url(#hbg-{_gid})"/>
<g transform="translate(150 96) scale(1.85)">{mark.format(a=color, b=accent)}</g>
<rect x="24" y="24" width="88" height="8" rx="4" fill="url(#hln-{_gid})" opacity=".8"/>
<circle cx="452" cy="356" r="34" fill="none" stroke="{accent}" stroke-width="3" opacity=".45"/>
<circle cx="452" cy="356" r="10" fill="{accent}" opacity=".8"/>
<rect x="60" y="352" width="90" height="6" rx="3" fill="{color}" opacity=".35"/>
</svg>'''


def customer_logos(rng, count=6):
    """Six invented company wordmarks, drawn as text on a soft chip.

    These are placeholder customers, not claims: the names are deliberately
    generic and none of them is a real company. They exist because a product page
    without any "who uses it" row reads as a template, not because a real vendor
    list would be honest to invent. Anything that looked like a genuine
    endorsement (a real brand, a real person, a real quote) is out of scope."""
    names = ["Northwind", "Talbot & Co", "Fenwick", "Marisol", "Bluepeak", "Cinder",
             "Ravensby", "Orpen", "Dunmore", "ASHLAR", "Verity", "Halcyon",
             "Kestrel", "Ionics", "Plume", "Sable Ridge", "Cadwell", "Aperture"]
    # sample() raises for count > len(names) or count < 0; clamp instead of
    # taking the whole site build down over a display count
    try:
        # bool is not a count of 1; int(float("inf")) raises OverflowError
        count = 6 if isinstance(count, bool) else max(0, min(len(names), int(count)))
    except (TypeError, ValueError, OverflowError):
        count = 6
    picked = rng.sample(names, count)
    cells = []
    for n in picked:
        letters = "".join(w[0] for w in n.replace("&", "").split() if w)[:2].upper() or n[:2].upper()
        cells.append(
            f'<div class="logo-cell"><span class="logo-badge">{letters}</span>'
            # "Talbot & Co" went out with a raw & (invalid HTML)
            f'<span class="logo-name">{_attr(n)}</span></div>')
    return '<div class="logos">' + "".join(cells) + '</div>'


def stat_row(rng):
    """Three product numbers, deliberately rounded and marked as illustrative.

    A page's stats block is a demo figure, not a measurement: it is rounded (so it
    never reads as a precise telemetry claim) and labelled. The layout is what a
    real product page has, and that is all this is imitating."""
    uptime = 99.9 + rng.random() * 0.09
    reqs = rng.choice([12, 18, 26, 31, 44, 58, 73, 96])
    latency = rng.randint(38, 92) // 5 * 5
    return (
        '<div class="stats">'
        f'<div><b>{uptime:.2f}%</b><span>uptime, last 90 days<sup>*</sup></span></div>'
        f'<div><b>{reqs}M</b><span>requests this month<sup>*</sup></span></div>'
        f'<div><b>{latency} ms</b><span>median response<sup>*</sup></span></div>'
        '<p class="mut small center" style="grid-column:1/-1;margin:6px 0 0">'
        '<sup>*</sup>Illustrative figures for this demo page.</p>'
        '</div>'
    )


def quote(rng):
    """One illustrative quote for the page.

    Marked as an example, not a testimonial: the author is an invented persona
    with no surname that matches a real person, and the wording is generic advice
    rather than a claim about results. A demo product page needs this block to look
    like a product page; it must not read as a real customer's signed statement."""
    people = [("Nadia O.", "Head of Platform", "Northwind"),
              ("Elias B.", "CTO", "Fenwick"),
              ("Mira S.", "Engineering Lead", "Bluepeak"),
              ("Tomas K.", "Founder", "Cinder"),
              ("Ruth A.", "VP Engineering", "Halcyon")]
    name, role, company = rng.choice(people)
    body = rng.choice([
        "We moved over in a weekend and the questions about loading stopped within the week.",
        "The migration took a morning. Nothing broke, and our numbers got better the same month.",
        "It is the first piece of infrastructure our whole team stopped complaining about.",
        "Everything that used to be a dashboard argument is now just a page we read.",
    ])
    return (f'<div class="quote"><p>&ldquo;{body}&rdquo;</p>'
            f'<footer><span class="av">{"".join(p[0] for p in name.split()[:2])}</span>'
            f'<span><b>{name}</b> &middot; {role}, {company}'
            f'<br><small class="mut">Illustrative example, not a real customer.</small></span></footer></div>')