"""Build the LinkedIn carousel slides (1080x1350 PNG) from results/matrix.csv.

Usage: python3 -I report/linkedin/build.py
Writes slide-N.html next to this file, then renders each to slide-N.png with headless Chrome.
"""

import csv
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
MATRIX = HERE.parent.parent / "results" / "matrix.csv"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

W, H = 1080, 1350
INK, INK2, INK3, GRID, SURFACE = "#191919", "#5c5c5c", "#8a8a8a", "#e6e6e6", "#ffffff"
SETUPS = {  # key: (label, color)
    "rust": ("Rust", "#f47230"),
    "go": ("Go", "#00b894"),
    "octane-frankenphp": ("PHP · Octane (FrankenPHP)", "#257de0"),
    "php-fpm": ("PHP · PHP-FPM", "#a3a3a3"),
}
ORDER = ["rust", "go", "octane-frankenphp", "php-fpm"]

rows = list(csv.DictReader(open(MATRIX)))


def get(setup, test, conns=50, field="rps"):
    for r in rows:
        if r["setup"] == setup and r["test"] == test and int(r["connections"]) == conns:
            return r if field is None else float(r[field])
    raise KeyError((setup, test, conns))


def tick(t):
    return f"{t // 1000}k" if t else "0"


def fmt(v):
    return f"{round(v):,}"


def bar(x, y, w, h, color, r=4):
    """Horizontal bar, square at the baseline, rounded at the data end."""
    w = max(w, r)
    return (f'<path d="M{x},{y} H{x + w - r} Q{x + w},{y} {x + w},{y + r} V{y + h - r} '
            f'Q{x + w},{y + h} {x + w - r},{y + h} H{x} Z" fill="{color}"/>')


def page(n, eyebrow, title, subtitle, body, note=""):
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
html, body {{ margin: 0; width: {W}px; height: {H}px; background: {SURFACE}; }}
body {{ font-family: -apple-system, "Helvetica Neue", Helvetica, Arial, sans-serif; color: {INK};
       font-variant-numeric: tabular-nums; -webkit-font-smoothing: antialiased; }}
.slide {{ box-sizing: border-box; width: {W}px; height: {H}px; padding: 80px 80px 64px; display: flex; flex-direction: column; }}
.eyebrow {{ font-size: 26px; color: {INK2}; letter-spacing: 0.02em; display: flex; justify-content: space-between; }}
h1 {{ font-size: 60px; line-height: 1.12; font-weight: 700; letter-spacing: -0.02em; margin: 28px 0 0; }}
.sub {{ font-size: 30px; line-height: 1.35; color: {INK2}; margin: 20px 0 0; }}
.chart {{ flex: 1; min-height: 0; margin-top: 44px; position: relative; }}
.chart svg {{ display: block; }}
svg text {{ font-family: inherit; }}
.note {{ font-size: 24px; line-height: 1.4; color: {INK2}; margin: 16px 0 28px; }}
.foot {{ border-top: 2px solid {GRID}; padding-top: 24px; font-size: 26px; color: {INK2}; display: flex; justify-content: space-between; gap: 24px; }}
.foot b {{ color: {INK}; font-weight: 600; }}
</style></head><body><div class="slide">
<div class="eyebrow"><span>Laravel PHP vs Rust vs Go</span><span>Apple M4 · median of 3 runs</span></div>
<h1>{title}</h1>
<p class="sub">{subtitle}</p>
<div class="chart">{body}</div>
{f'<p class="note">{note}</p>' if note else ''}
<div class="foot"><b>github.com/mertbag96/laravel-url-shortener-benchmark</b><span>{n} / 4</span></div>
</div></body></html>"""


def hbars(items, width, row_h=150, bar_h=64, name_size=32, value_size=38, extra=None):
    """items: [(key, value)]; one bar per row with the name above it and the value after it."""
    vmax = max(v for _, v in items)
    plot_w = width - 190
    svg = [f'<svg width="{width}" height="{len(items) * row_h}" role="img">']
    for i, (key, v) in enumerate(items):
        label, color = SETUPS[key]
        y = i * row_h
        w = plot_w * v / vmax
        svg.append(f'<text x="0" y="{y + name_size}" font-size="{name_size}" fill="{INK}" font-weight="500">{label}</text>')
        svg.append(bar(0, y + name_size + 16, w, bar_h, color))
        svg.append(f'<text x="{w + 16}" y="{y + name_size + 16 + bar_h / 2}" dy="0.35em" font-size="{value_size}" '
                   f'font-weight="700" fill="{INK}">{fmt(v)}</text>')
        if extra and extra.get(key):
            svg.append(f'<text x="{w + 16}" y="{y + name_size + 16 + bar_h + 26}" font-size="24" fill="{INK2}">{extra[key]}</text>')
    svg.append("</svg>")
    return "".join(svg)


def slide1():
    items = [(k, get(k, "redirect")) for k in ORDER]
    fpm = get("php-fpm", "redirect")
    extra = {k: f"{v / fpm:.1f}× PHP-FPM" for k, v in items if k != "php-fpm"}
    body = hbars(items, W - 160, row_h=168, bar_h=64, extra=extra)
    return page(
        1, "", "Rust and Go served 14–16× as many redirects as PHP-FPM.",
        "I built the same Laravel app in PHP, Rust and Go. Requests per second for <b style='color:#191919'>GET /{slug}</b> (look up, record the click, redirect) at 50 connections.",
        body,
    )


def slide2():
    panels = [("redirect", "Redirect"), ("dashboard", "Dashboard (Inertia page)"),
              ("stats", "Link stats (Inertia page)"), ("create", "Create a link (POST)")]
    pw, gap = 440, 40
    cells = []
    for i, (test, name) in enumerate(panels):
        items = [(k, get(k, test)) for k in ORDER]
        vmax = max(v for _, v in items)
        x0, y0 = (i % 2) * (pw + gap), (i // 2) * 395
        cells.append(f'<g transform="translate({x0},{y0})">')
        cells.append(f'<text x="0" y="30" font-size="32" font-weight="700" fill="{INK}">{name}</text>')
        for j, (k, v) in enumerate(items):
            label, color = SETUPS[k]
            y = 56 + j * 78
            w = (pw - 120) * v / vmax
            short = {"octane-frankenphp": "Octane", "php-fpm": "PHP-FPM"}.get(k, label)
            cells.append(f'<text x="0" y="{y + 22}" font-size="24" fill="{INK2}">{short}</text>')
            cells.append(bar(0, y + 32, w, 36, color))
            cells.append(f'<text x="{w + 12}" y="{y + 50}" dy="0.35em" font-size="28" font-weight="700" fill="{INK}">{fmt(v)}</text>')
        cells.append("</g>")
    body = f'<svg width="{2 * pw + gap}" height="770" role="img">{"".join(cells)}</svg>'
    r = lambda a, b, t: get(a, t) / get(b, t)
    return page(
        2, "", "The gap narrows on real pages, and Go wins the stats page.",
        f"Requests per second at 50 connections. On the dashboard, Rust is {r('rust', 'octane-frankenphp', 'dashboard'):.1f}× Octane, not 16×. Each panel has its own scale.",
        body,
    )


def slide3():
    conns = [1, 10, 50, 100, 200]
    cw, ch = W - 160, 610
    left, right, top, bottom = 90, 250, 20, 70
    ymax = 13000
    xs = {c: left + i * (cw - left - right) / (len(conns) - 1) for i, c in enumerate(conns)}
    y = lambda v: top + (ch - top - bottom) * (1 - v / ymax)
    s = [f'<svg width="{cw}" height="{ch}" role="img">']
    for t in range(0, ymax + 1, 2000):
        s.append(f'<line x1="{left}" x2="{cw - right + 20}" y1="{y(t)}" y2="{y(t)}" stroke="{GRID}" stroke-width="2"/>')
        s.append(f'<text x="{left - 16}" y="{y(t)}" dy="0.35em" text-anchor="end" font-size="24" fill="{INK3}">{tick(t)}</text>')
    for c in conns:
        s.append(f'<text x="{xs[c]}" y="{ch - bottom + 44}" text-anchor="middle" font-size="26" fill="{INK2}">{c}</text>')
    s.append(f'<text x="{(left + cw - right) / 2}" y="{ch - 2}" text-anchor="middle" font-size="24" fill="{INK3}">concurrent connections</text>')
    ends = []
    for k in ORDER:
        label, color = SETUPS[k]
        pts = [(c, get(k, "redirect", c, None)) for c in conns]
        good = [(c, float(r["rps"])) for c, r in pts if r["valid"] == "yes"]
        bad = [(c, float(r["rps"])) for c, r in pts if r["valid"] != "yes"]
        d = " ".join(f"{'M' if i == 0 else 'L'}{xs[c]:.1f},{y(v):.1f}" for i, (c, v) in enumerate(good))
        s.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="5" stroke-linejoin="round"/>')
        for c, v in good:
            s.append(f'<circle cx="{xs[c]}" cy="{y(v)}" r="9" fill="{color}" stroke="{SURFACE}" stroke-width="3"/>')
        for c, v in bad:
            lc, lv = good[-1]
            s.append(f'<path d="M{xs[lc]},{y(lv)} L{xs[c]},{y(v)}" stroke="{color}" stroke-width="4" stroke-dasharray="8 8" fill="none"/>')
            s.append(f'<circle cx="{xs[c]}" cy="{y(v)}" r="10" fill="{SURFACE}" stroke="{INK2}" stroke-width="4"/>')
        last_c, last_v = (bad or good)[-1]
        ends.append([y(last_v), label, k, bad])
    # End labels, nudged apart so they never overlap.
    ends.sort()
    for i in range(1, len(ends)):
        ends[i][0] = max(ends[i][0], ends[i - 1][0] + 60)
    for ypos, label, k, bad in ends:
        name = {"octane-frankenphp": "Octane", "php-fpm": "PHP-FPM"}.get(k, label)
        s.append(f'<text x="{cw - right + 40}" y="{ypos}" dy="0.35em" font-size="30" font-weight="700" fill="{INK}">{name}</text>')
        if bad:
            s.append(f'<text x="{cw - right + 40}" y="{ypos + 34}" dy="0.35em" font-size="22" fill="{INK2}">failed at 200</text>')
    s.append("</svg>")
    fpm = get("php-fpm", "redirect", 200, None)
    return page(
        3, "", "Rust, Go and Octane hold steady under load.",
        "Redirect requests per second from 1 to 200 concurrent connections. PHP-FPM tops out around 730.",
        "".join(s),
        note=f"At 200 connections only {float(fpm['expected_pct']):.0f}% of PHP-FPM requests succeeded; nginx returned 502 for the rest. "
             "That comes from macOS's limit of 128 queued connections, so it's marked as failed (hollow point).",
    )


def slide4():
    items = sorted(((k, get(k, "dashboard", 50, "peak_memory_mb")) for k in ORDER), key=lambda kv: -kv[1])
    body = hbars(items, W - 160, row_h=168, bar_h=64)
    body = body.replace(">%s<" % fmt(items[0][1]), ">%s MB<" % fmt(items[0][1]))
    for k, v in items[1:]:
        body = body.replace(f">{fmt(v)}</text>", f">{fmt(v)} MB</text>", 1)
    return page(
        4, "", "Rust and Go run in under 70 MB. PHP needs 300–400 MB.",
        "Peak memory of the whole server while serving the dashboard at 50 connections.",
        body,
        note="PHP-FPM: master plus 10 workers. Octane: FrankenPHP plus 10 PHP workers. Full results for all 7 setups and 7 endpoints are in the repo.",
    )


for n, build in enumerate([slide1, slide2, slide3, slide4], start=1):
    html = HERE / f"slide-{n}.html"
    html.write_text(build())
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    f"--window-size={W},{H}", f"--screenshot={HERE / f'slide-{n}.png'}", html.as_uri()],
                   check=True, capture_output=True)
    print("wrote", HERE / f"slide-{n}.png")
