#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# ///

from __future__ import annotations

import argparse
from pathlib import Path
from xml.etree import ElementTree as ET

import resize_box


PT_TO_MM = 25.4 / 72.0
SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"

LABEL_ATTR = f"{{{INKSCAPE_NS}}}label"
PATH_TAG = f"{{{SVG_NS}}}path"
RECT_TAG = f"{{{SVG_NS}}}rect"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convert generated SVG dielines to simple DXF.")
    parser.add_argument("input", type=Path, help="Input SVG")
    parser.add_argument("output", type=Path, help="Output DXF")
    parser.add_argument(
        "--curve-steps",
        type=int,
        default=24,
        help="Line segments per cubic Bezier curve. Defaults to 24.",
    )
    return parser.parse_args()


def cubic(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    mt = 1.0 - t
    return (
        mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0],
        mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1],
    )


def path_segments(d: str, curve_steps: int) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
    current: tuple[float, float] | None = None
    subpath_start: tuple[float, float] | None = None

    for command in resize_box.parse_path(d):
        if command.name == "M":
            current = command.points[0]
            subpath_start = current
        elif command.name == "L":
            if current is None:
                raise ValueError("Line command before move")
            end = command.points[0]
            segments.append((current, end))
            current = end
        elif command.name == "C":
            if current is None:
                raise ValueError("Curve command before move")
            previous = current
            p1, p2, p3 = command.points
            for step in range(1, curve_steps + 1):
                point = cubic(current, p1, p2, p3, step / curve_steps)
                segments.append((previous, point))
                previous = point
            current = p3
        elif command.name == "Z":
            if current is not None and subpath_start is not None:
                segments.append((current, subpath_start))
                current = subpath_start

    return segments


def rect_segments(rect: ET.Element) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    x = float(rect.get("x", "0"))
    y = float(rect.get("y", "0"))
    width = float(rect.get("width", "0"))
    height = float(rect.get("height", "0"))
    p1 = (x, y)
    p2 = (x + width, y)
    p3 = (x + width, y + height)
    p4 = (x, y + height)
    return [(p1, p2), (p2, p3), (p3, p4), (p4, p1)]


def clean_layer_name(name: str) -> str:
    cleaned = "".join(char if char.isalnum() else "_" for char in name.strip())
    return cleaned or "0"


def to_mm(point: tuple[float, float]) -> tuple[float, float]:
    return point[0] * PT_TO_MM, point[1] * PT_TO_MM


def line_entity(layer: str, start: tuple[float, float], end: tuple[float, float]) -> str:
    x1, y1 = to_mm(start)
    x2, y2 = to_mm(end)
    return (
        "0\nLINE\n"
        f"8\n{layer}\n"
        f"10\n{x1:.6f}\n20\n{y1:.6f}\n30\n0\n"
        f"11\n{x2:.6f}\n21\n{y2:.6f}\n31\n0\n"
    )


def svg_to_dxf(input_path: Path, output_path: Path, curve_steps: int) -> None:
    root = ET.parse(input_path).getroot()
    entities: list[str] = []

    for element in root.iter():
        if element.tag == PATH_TAG and element.get("d"):
            layer = clean_layer_name(element.get(LABEL_ATTR) or element.get("id") or "path")
            for start, end in path_segments(element.get("d", ""), curve_steps):
                entities.append(line_entity(layer, start, end))
        elif element.tag == RECT_TAG:
            layer = clean_layer_name(element.get(LABEL_ATTR) or element.get("id") or "rect")
            for start, end in rect_segments(element):
                entities.append(line_entity(layer, start, end))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n"
        "0\nSECTION\n2\nENTITIES\n"
        + "".join(entities)
        + "0\nENDSEC\n0\nEOF\n",
        encoding="ascii",
    )


def main() -> None:
    args = parse_args()
    svg_to_dxf(args.input, args.output, args.curve_steps)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
