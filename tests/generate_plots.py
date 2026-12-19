#!/usr/bin/env python3
"""Generate PNG charts from the recorded local CSV measurements using ImageMagick."""

import csv
import html
import pathlib
import shutil
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent
COLORS = ("#1769aa", "#c62828", "#2e7d32", "#7b1fa2", "#ef6c00")


def read_csv(name):
    with (ROOT / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def chart(title, x_label, y_label, series, output):
    width, height = 960, 600
    left, right, top, bottom = 95, 35, 85, 100
    plot_w, plot_h = width - left - right, height - top - bottom
    xs = [float(x) for _, points in series for x, _ in points]
    ys = [float(y) for _, points in series for _, y in points]
    xmin, xmax = min(xs), max(xs)
    if xmin == xmax:
        xmax = xmin + 1
    ymax = max(ys) if ys else 1
    ymax = ymax * 1.12 if ymax else 1

    def sx(x):
        return left + (float(x) - xmin) * plot_w / (xmax - xmin)

    def sy(y):
        return top + plot_h - float(y) * plot_h / ymax

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="{width/2}" y="42" text-anchor="middle" font-family="Arial" font-size="24" font-weight="bold">{html.escape(title)}</text>']
    for tick in range(6):
        value = ymax * tick / 5
        y = sy(value)
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" stroke="#dddddd"/>')
        parts.append(f'<text x="{left-12}" y="{y+5:.1f}" text-anchor="end" font-family="Arial" font-size="13">{value:.2g}</text>')
    for value in sorted(set(xs)):
        x = sx(value)
        parts.append(f'<line x1="{x:.1f}" y1="{top+plot_h}" x2="{x:.1f}" y2="{top+plot_h+6}" stroke="#333"/>')
        parts.append(f'<text x="{x:.1f}" y="{top+plot_h+24}" text-anchor="middle" font-family="Arial" font-size="13">{value:g}</text>')
    parts.extend([f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top+plot_h}" stroke="#333"/>',
                  f'<line x1="{left}" y1="{top+plot_h}" x2="{width-right}" y2="{top+plot_h}" stroke="#333"/>',
                  f'<text x="{left+plot_w/2}" y="{height-28}" text-anchor="middle" font-family="Arial" font-size="16">{html.escape(x_label)}</text>',
                  f'<text x="25" y="{top+plot_h/2}" text-anchor="middle" transform="rotate(-90 25 {top+plot_h/2})" font-family="Arial" font-size="16">{html.escape(y_label)}</text>'])
    for index, (label, points) in enumerate(series):
        color = COLORS[index % len(COLORS)]
        coords = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in points)
        parts.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="3"/>')
        for x, y in points:
            parts.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="5" fill="{color}"/>')
        ly = top + 22 + index * 24
        parts.append(f'<line x1="{left+12}" y1="{ly}" x2="{left+42}" y2="{ly}" stroke="{color}" stroke-width="3"/>')
        parts.append(f'<text x="{left+50}" y="{ly+5}" font-family="Arial" font-size="14">{html.escape(label)}</text>')
    parts.append('</svg>')
    svg = output.with_suffix(".svg")
    svg.write_text("\n".join(parts), encoding="utf-8")
    converter = shutil.which("convert")
    if not converter:
        raise RuntimeError("ImageMagick 'convert' is required to create PNG charts")
    subprocess.run([converter, str(svg), str(output)], check=True)


def main():
    part1 = read_csv("Part1_throughput.csv")
    part1_series = []
    for mode in ("single", "multi"):
        part1_series.append((mode.capitalize(), [
            (r["clients"], r["aggregate_throughput_bytes_per_second"])
            for r in part1 if r["mode"] == mode
        ]))
    chart("Part 1: Local Loopback Throughput", "Concurrent clients", "Aggregate bytes/second",
          part1_series, ROOT / "Part1_throughput.png")

    fault = read_csv("Part2_failure_probability_tests.csv")
    fault_series = []
    fault_throughput = []
    for case in ("Case1", "Case2"):
        fault_series.append((case, [
            (float(r["configured_probability"]), int(r["redundant_data_bytes"]))
            for r in fault if r["case"] == case
        ]))
        fault_throughput.append((case, [
            (float(r["configured_probability"]), float(r["useful_throughput_bytes_per_second"]))
            for r in fault if r["case"] == case
        ]))
    chart("Part 2: Redundant Data by Configured Probability", "Failure probability", "Redundant data bytes",
          fault_series, ROOT / "Part2_redundant_bytes.png")
    chart("Part 2: Useful Throughput by Configured Probability", "Failure probability", "Useful bytes/second",
          fault_throughput, ROOT / "Part2_throughput.png")

    enhanced = read_csv("Part2_Case2_Enhanced_tests.csv")
    enhanced_series = []
    for probability in ("0.0", "0.05", "0.10", "0.20"):
        enhanced_series.append((f"p={probability}", [
            (int(r["connections"]), int(r["useful_bytes"]) / float(r["elapsed_seconds"]))
            for r in enhanced if r["probability"] == probability
        ]))
    chart("Case 2 Enhanced: Local Loopback Throughput", "Worker connections", "Useful bytes/second",
          enhanced_series, ROOT / "Part2_Case2_Enhanced_throughput.png")
    print("Wrote Part1_throughput.png, Part2_throughput.png, Part2_redundant_bytes.png, and Part2_Case2_Enhanced_throughput.png")


if __name__ == "__main__":
    main()
