"""Render the review figures deterministically from the published records."""

import argparse
from html import escape
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "results/figures"
MANIFEST = json.loads((ROOT / "review/manifest.json").read_bytes())
INK, MUTED, BLUE, RUST = "#122d40", "#445d70", "#116787", "#a83a16"


def record(name):
    return json.loads((ROOT / MANIFEST["evidence"][name]["artifact"]).read_bytes())


class Figure:
    def __init__(self, height, title, subtitle):
        self.items = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 {height}" width="1200" height="{height}" role="img" aria-labelledby="title desc">',
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(subtitle)}</desc>',
            '<g font-family="Arial, Helvetica, sans-serif" style="font-variant-numeric:tabular-nums">',
        ]
        self.rect(0, 0, 1200, height, "#eef3f6")
        self.label(36, 48, title, 31, INK, True)
        self.label(36, 80, subtitle, 19, MUTED)

    def label(self, x, y, value, size=17, color=INK, bold=False, align="start"):
        weight = "bold" if bold else "normal"
        self.items.append(
            f'<text x="{x:g}" y="{y:g}" font-size="{size}" font-weight="{weight}" text-anchor="{align}" fill="{color}">{escape(str(value))}</text>'
        )

    def rect(self, x, y, w, h, color, r=0):
        self.items.append(
            f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{r}" fill="{color}"/>'
        )

    def finish(self):
        return "\n".join([*self.items, "</g>", "</svg>", ""])


def panel(svg, x, y, title, note, series, limit, unit, lo, hi):
    svg.rect(x, y, 566, 383, "white", 11)
    svg.label(x + 20, y + 34, title, 23, INK, True)
    svg.label(x + 20, y + 61, note, 17, MUTED)
    left = x + 85

    def axis(value):
        return left + 370 * (value - lo) / (hi - lo)

    height = 24 * len(series)
    top = y + 101
    svg.rect(axis(limit), top, axis(hi) - axis(limit), height, "#fff1eb")
    for val, label, color in [(0, "0", MUTED), (limit, f"Limit +{limit}{unit}", RUST)]:
        align = "start" if val and axis(limit) - axis(0) < 55 else "middle"
        svg.label(axis(val), y + 91, label, 16, color, True, align)
        svg.rect(axis(val) - 0.8, top, 1.6, height, color)
    misses = 0
    for i, (name, value) in enumerate(series):
        if not lo < value < hi:
            raise ValueError("measurement outside plot range")
        misses += value >= limit
        color = RUST if value >= limit else BLUE
        cy = top + i * 24 + 12
        pos = axis(value)
        svg.label(x + 20, cy + 6, name, 16, MUTED)
        svg.rect(min(pos, axis(0)), cy - 1.5, abs(pos - axis(0)), 3, color)
        if value >= limit:
            svg.rect(pos - 5, cy - 5, 10, 10, color)
        else:
            svg.items.append(f'<circle cx="{pos:g}" cy="{cy:g}" r="5" fill="{color}"/>')
        svg.label(x + 546, cy + 6, f"{value:+.3f}", 17, color, True, "end")
    svg.label(
        x + 20,
        y + 367,
        f"{misses} of {len(series)} observations at or above the limit",
        16,
        RUST if misses else MUTED,
        True,
    )


def performance():
    svg = Figure(
        942,
        "Performance against the proposed limits",
        "Each row compares an enabled run with its designated control. Squares mark missed limits.",
    )
    limits = MANIFEST["acceptance"]
    links = record("receivers")["links"]
    sync = [
        (f"{place} {i + 1}", pair["combined"])
        for link, place in [("near", "UK"), ("far", "JP")]
        for i, pair in enumerate(links[link]["8194"]["paired"])
    ]
    scheduled = record("scheduled")["paired"]

    def timings(key):
        return [(f"Pair {i + 1}", row["compact"][key] / 1e6) for i, row in enumerate(scheduled)]

    rss = [
        (f"Pair {i + 1}", r["delta"]["peakRssPercent"])
        for i, r in enumerate(record("replay")["runs"])
    ]
    panel(
        svg,
        24,
        104,
        "Synchronization time (%)",
        "encoding-new   /   8,194 blocks per receiver",
        sync,
        limits["extraSyncPercentBelow"],
        "%",
        -8,
        17,
    )
    panel(
        svg,
        610,
        104,
        "Forging p99 (ms)",
        "validate-compact   /   scheduled private payments",
        timings("forgeNs"),
        limits["extraForgeP99MsBelow"],
        " ms",
        -0.08,
        1.2,
    )
    panel(
        svg,
        24,
        501,
        "Validation p99 (ms)",
        "validate-compact   /   scheduled private payments",
        timings("validationNs"),
        limits["extraValidationP99MsBelow"],
        " ms",
        -0.52,
        1.4,
    )
    panel(
        svg,
        610,
        501,
        "Peak resident memory (%)",
        "cloud-encoder   /   mainnet epochs 640–669",
        rss,
        limits["extraPeakRssPercentBelow"],
        "%",
        -6.2,
        5.6,
    )
    svg.label(
        36,
        920,
        "Completed pairs only. Four Japan rounds and the eighth mainnet pair are missing. No production bounds inferred.",
        18,
        MUTED,
    )
    return svg.finish()


def figures():
    return {"performance.svg": performance()}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    for name, content in figures().items():
        path = OUTPUT / name
        if args.check:
            if path.read_bytes() != content.encode():
                raise ValueError(f"stale figure {name}")
        else:
            OUTPUT.mkdir(exist_ok=True, parents=True)
            path.write_text(content)
