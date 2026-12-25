"""Show every paired cold-sync change on a shared scale."""

from math import ceil


def plot(links, titles=("90.84 ms round trip", "209.39 ms round trip")):
    rows = [("1026", "1,026"), ("4098", "4,098"), ("8194", "8,194")]
    series = [("repeated", "#53728a"), ("combined", "#006759")]
    largest = max(
        abs(pair[k])
        for link in links.values()
        for n, _ in rows
        for pair in link[n]["paired"]
        for k, _ in series
    )
    step = max(1, ceil(largest / 4))

    def x(pct):
        return round(475 + 80 * pct / step, 1)

    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="624" '
        'viewBox="0 0 960 624" role="img" aria-labelledby="title desc">',
        '<title id="title">Change in synchronization time at three checkpoints</title>',
        '<desc id="desc">Six paired changes relative to the baseline per row. '
        "Positive values indicate slower synchronization. The dashed line is the one percent limit.</desc>",
        '<rect width="960" height="624" fill="#ffffff"/>',
        '<g fill="#152d3c" font-family="Arial, sans-serif">',
    ]

    def label(px, y, text, size=15, anchor="start", weight=400):
        svg.append(
            f'<text x="{px}" y="{y}" font-size="{size}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{text}</text>'
        )

    label(24, 34, "Change in synchronization time", 24, weight=700)
    label(
        24,
        59,
        "Each dot compares one fresh peer with the baseline in the same round. Positive values mean slower sync.",
    )
    for offset, (_, fill), label_text in zip(
        (30, 239), series, ("Repeated baseline", "Both commitments"), strict=True
    ):
        svg.append(f'<circle cx="{offset}" cy="87" r="6" fill="{fill}"/>')
        label(offset + 14, 92, label_text)
    svg.append(
        '<path d="M450 77v19" stroke="#ad4336" stroke-width="2" stroke-dasharray="4 2"/>'
    )
    label(464, 92, "1% limit")
    for role, title, top in (
        ("near", titles[0], 126),
        ("far", titles[1], 380),
    ):
        label(24, top, title, 18, weight=700)
        label(24, top + 26, "Blocks", weight=700)
        label(927, top + 26, "Median", anchor="end", weight=700)
        for tick in range(-4, 5):
            pos = x(step * tick)
            label(pos, top + 26, f"{step * tick}%", 14, "middle")
            color = "#9aaaae" if tick == 0 else "#e3eaee"
            svg.append(f'<path d="M{pos} {top + 35}v181" stroke="{color}"/>')
        svg.append(
            f'<path d="M{x(1)} {top + 35}v181" stroke="#ad4336" stroke-width="2" stroke-dasharray="4 3"/>'
        )
        for j, (n, caption) in enumerate(rows):
            y = top + 65 + j * 60
            label(24, y + 5, caption, 16)
            for shift, (key, fill) in zip((-12, 12), series, strict=True):
                group = links[role][n]
                for i, pair in enumerate(group["paired"]):
                    # Stagger all rounds consistently so nearby observations remain visible.
                    cy = y + shift + (i - 2.5) * 2.5
                    svg.append(
                        f'<circle cx="{x(pair[key])}" cy="{cy}" r="4.8" fill="{fill}" '
                        'stroke="white" stroke-width="0.8"/>'
                    )
                med = group[key]["median"]
                svg.append(
                    f'<path d="M{x(med)} {y + shift - 10}v20" stroke="#182c36" stroke-width="2"/>'
                )
                label(927, y + shift + 5, f"{med:+.2f}%", 15, "end")
    svg.append("</g></svg>")
    return "\n".join(svg) + "\n"
