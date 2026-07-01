from __future__ import annotations

import argparse
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree as ET


SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
SODIPODI_NS = "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"

LABEL_ATTR = f"{{{INKSCAPE_NS}}}label"
DOCNAME_ATTR = f"{{{SODIPODI_NS}}}docname"

PATH_TAG = f"{{{SVG_NS}}}path"
RECT_TAG = f"{{{SVG_NS}}}rect"

TOKEN_RE = re.compile(
    r"[MmLlCcZz]|[-+]?(?:(?:\d+\.\d*)|(?:\.\d+)|(?:\d+))(?:[eE][-+]?\d+)?"
)


@dataclass(frozen=True)
class Command:
    name: str
    points: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Anchors:
    left_fold_x: float
    right_fold_x: float
    top_fold_y: float
    top_outer_y: float
    top_back_y: float
    left_back_outer_y: float
    right_back_outer_y: float
    left_back_inner_y: float
    right_back_inner_y: float
    notch_left_x: float
    notch_right_x: float
    notch_bottom_y: float
    back_bottom_y: float
    bottom_fold_y: float
    flap_height: float


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Resize an annotated cardboard box SVG by side/flap height percentage."
    )
    parser.add_argument(
        "scale",
        help="Height scale percentage. Example: 90 writes 90.svg by default.",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=Path("templates/template.svg"),
        help="Annotated source SVG template. Defaults to templates/template.svg.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Output SVG path. Defaults to <scale>.svg.",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=2.0,
        help="Coordinate tolerance in SVG points for fold/edge classification.",
    )
    return parser.parse_args(argv)


def default_output(scale: str) -> Path:
    safe = scale.strip().removesuffix("%").replace("/", "-")
    return Path(f"{safe}.svg")


def as_float(scale: str) -> float:
    try:
        return float(scale.strip().removesuffix("%"))
    except ValueError as exc:
        raise SystemExit(f"Invalid scale percentage: {scale}") from exc


def tokenize_path(d: str) -> list[str]:
    return TOKEN_RE.findall(d)


def is_command(token: str) -> bool:
    return len(token) == 1 and token.isalpha()


def parse_path(d: str) -> list[Command]:
    tokens = tokenize_path(d)
    commands: list[Command] = []
    index = 0
    active = ""
    current = (0.0, 0.0)
    subpath_start = (0.0, 0.0)

    while index < len(tokens):
        if is_command(tokens[index]):
            active = tokens[index]
            index += 1

        if active in {"M", "m"}:
            if index + 1 >= len(tokens):
                raise ValueError("Incomplete move command")
            x = float(tokens[index])
            y = float(tokens[index + 1])
            index += 2
            if active == "m":
                x += current[0]
                y += current[1]
            current = (x, y)
            subpath_start = current
            commands.append(Command("M", (current,)))
            active = "L" if active == "M" else "l"
        elif active in {"L", "l"}:
            while index < len(tokens) and not is_command(tokens[index]):
                if index + 1 >= len(tokens):
                    raise ValueError("Incomplete line command")
                x = float(tokens[index])
                y = float(tokens[index + 1])
                index += 2
                if active == "l":
                    x += current[0]
                    y += current[1]
                current = (x, y)
                commands.append(Command("L", (current,)))
        elif active in {"C", "c"}:
            while index < len(tokens) and not is_command(tokens[index]):
                if index + 5 >= len(tokens):
                    raise ValueError("Incomplete cubic command")
                raw_points = [
                    (float(tokens[index]), float(tokens[index + 1])),
                    (float(tokens[index + 2]), float(tokens[index + 3])),
                    (float(tokens[index + 4]), float(tokens[index + 5])),
                ]
                index += 6
                if active == "c":
                    points = tuple((current[0] + x, current[1] + y) for x, y in raw_points)
                else:
                    points = tuple(raw_points)
                current = points[-1]
                commands.append(Command("C", points))
        elif active in {"Z", "z"}:
            commands.append(Command("Z", ()))
            current = subpath_start
            active = ""
        else:
            raise ValueError(f"Unsupported or missing SVG path command near token {index}: {active!r}")

    return commands


def format_number(value: float) -> str:
    if math.isclose(value, round(value), abs_tol=1e-9):
        return str(int(round(value)))
    return f"{value:.4f}".rstrip("0").rstrip(".")


def serialize_path(commands: list[Command]) -> str:
    parts: list[str] = []
    for command in commands:
        if command.name == "M":
            x, y = command.points[0]
            parts.append(f"M {format_number(x)},{format_number(y)}")
        elif command.name == "L":
            x, y = command.points[0]
            parts.append(f"L {format_number(x)},{format_number(y)}")
        elif command.name == "C":
            coords = " ".join(f"{format_number(x)},{format_number(y)}" for x, y in command.points)
            parts.append(f"C {coords}")
        elif command.name == "Z":
            parts.append("Z")
        else:
            raise ValueError(f"Unsupported command for serialization: {command.name}")
    return " ".join(parts)


def command_points(commands: list[Command]) -> list[tuple[float, float]]:
    return [point for command in commands for point in command.points]


def bbox(points: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    if not points:
        raise ValueError("Cannot calculate an empty bounding box")
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    return min(xs), min(ys), max(xs), max(ys)


def transform_commands(
    commands: list[Command], transform: Callable[[float, float], tuple[float, float]]
) -> list[Command]:
    return [
        Command(command.name, tuple(transform(x, y) for x, y in command.points))
        for command in commands
    ]


def find_paths(root: ET.Element) -> list[ET.Element]:
    return [element for element in root.iter() if element.tag == PATH_TAG]


def path_label(path: ET.Element) -> str:
    return path.get(LABEL_ATTR, "")


def labeled_paths(root: ET.Element, label: str) -> list[ET.Element]:
    return [path for path in find_paths(root) if path_label(path) == label]


def single_labeled_path(root: ET.Element, label: str) -> ET.Element:
    paths = labeled_paths(root, label)
    if len(paths) != 1:
        raise SystemExit(f"Expected exactly one path labeled {label!r}, found {len(paths)}")
    return paths[0]


def path_points(path: ET.Element) -> list[tuple[float, float]]:
    d = path.get("d")
    if not d:
        return []
    return command_points(parse_path(d))


def infer_anchors(root: ET.Element) -> Anchors:
    front_outer_l = path_points(single_labeled_path(root, "front outer L"))
    front_outer_r = path_points(single_labeled_path(root, "front outer R"))
    upper = path_points(single_labeled_path(root, "upper"))
    lower = path_points(single_labeled_path(root, "lower"))
    main_outline = path_points(single_labeled_path(root, "main outline"))

    if not front_outer_l or not front_outer_r or not upper or not lower or not main_outline:
        raise SystemExit("Could not infer anchors from labeled paths")

    front_outer_points = front_outer_l + front_outer_r
    _, min_front_y, _, max_front_y = bbox(front_outer_points)
    _, _, _, upper_max_y = bbox(upper)
    lower_min_x, lower_min_y, lower_max_x, lower_max_y = bbox(lower)
    main_min_x, main_min_y, main_max_x, _ = bbox(main_outline)
    flap_height = max_front_y - min_front_y
    left_fold_x = bbox(front_outer_l)[0]
    right_fold_x = bbox(front_outer_r)[2]
    anchor_tolerance = 0.75

    left_back_outer_candidates = [
        y
        for x, y in main_outline
        if x < left_fold_x - anchor_tolerance and max_front_y < y < upper_max_y - anchor_tolerance
    ]
    right_back_outer_candidates = [
        y
        for x, y in main_outline
        if x > right_fold_x + anchor_tolerance and max_front_y < y < upper_max_y - anchor_tolerance
    ]
    left_back_inner_candidates = [
        y
        for x, y in main_outline
        if abs(x - left_fold_x) <= anchor_tolerance
        and upper_max_y - anchor_tolerance <= y <= upper_max_y + anchor_tolerance
    ]
    right_back_inner_candidates = [
        y
        for x, y in main_outline
        if abs(x - right_fold_x) <= anchor_tolerance
        and upper_max_y - anchor_tolerance <= y <= upper_max_y + anchor_tolerance
    ]

    top_center_points = [
        (x, y)
        for x, y in main_outline
        if left_fold_x + anchor_tolerance < x < right_fold_x - anchor_tolerance
        and main_min_y <= y < max_front_y
    ]
    notch_points = [
        (x, y)
        for x, y in top_center_points
        if y > main_min_y + 0.1
    ]

    if not (
        left_back_outer_candidates
        and right_back_outer_candidates
        and left_back_inner_candidates
        and right_back_inner_candidates
        and notch_points
    ):
        raise SystemExit("Could not infer angled edge or finger cutout geometry")

    return Anchors(
        left_fold_x=left_fold_x,
        right_fold_x=right_fold_x,
        top_fold_y=max_front_y,
        top_outer_y=main_min_y,
        top_back_y=upper_max_y,
        left_back_outer_y=max(left_back_outer_candidates),
        right_back_outer_y=max(right_back_outer_candidates),
        left_back_inner_y=max(left_back_inner_candidates),
        right_back_inner_y=max(right_back_inner_candidates),
        notch_left_x=min(x for x, _ in notch_points),
        notch_right_x=max(x for x, _ in notch_points),
        notch_bottom_y=max(y for _, y in notch_points),
        back_bottom_y=lower_min_y,
        bottom_fold_y=lower_max_y,
        flap_height=flap_height,
    )


def parse_viewbox(root: ET.Element) -> tuple[float, float, float, float]:
    viewbox = root.get("viewBox")
    if not viewbox:
        raise SystemExit("SVG has no viewBox")
    parts = [float(part) for part in re.split(r"[ ,]+", viewbox.strip()) if part]
    if len(parts) != 4:
        raise SystemExit(f"Unsupported viewBox: {viewbox}")
    return parts[0], parts[1], parts[2], parts[3]


def remove_wrapper_paths(root: ET.Element) -> None:
    for parent in root.iter():
        for child in list(parent):
            if child.tag == PATH_TAG and path_label(child) == "wrapper":
                parent.remove(child)


def remove_existing_a4_rect(root: ET.Element) -> None:
    for parent in root.iter():
        for child in list(parent):
            if child.tag == RECT_TAG and child.get("id") == "a4-page":
                parent.remove(child)


def add_a4_rect(root: ET.Element, viewbox: tuple[float, float, float, float]) -> None:
    x, y, width, height = viewbox
    rect = ET.Element(
        RECT_TAG,
        {
            "id": "a4-page",
            "x": format_number(x),
            "y": format_number(y),
            "width": format_number(width),
            "height": format_number(height),
            "fill": "none",
            "stroke": "#888888",
            "stroke-width": "0.05mm",
            LABEL_ATTR: "A4 page",
        },
    )
    root.append(rect)


def set_stroke_widths(root: ET.Element, stroke_width: str = "0.05mm") -> None:
    for element in root.iter():
        if element.tag in {PATH_TAG, RECT_TAG} and (
            element.get("stroke") is not None or element.get("stroke-width") is not None
        ):
            element.set("stroke-width", stroke_width)


def resize_svg(template: Path, output: Path, scale_percent: float, tolerance: float) -> None:
    tree = ET.parse(template)
    root = tree.getroot()
    viewbox = parse_viewbox(root)
    anchors = infer_anchors(root)
    delta = anchors.flap_height * (scale_percent / 100.0 - 1.0)

    if anchors.flap_height + delta <= 0:
        raise SystemExit("Scale would make the flap height zero or negative")

    parsed_paths: dict[ET.Element, list[Command]] = {}
    for path in find_paths(root):
        if path_label(path) == "wrapper":
            continue
        d = path.get("d")
        if d:
            parsed_paths[path] = parse_path(d)

    target_flap_height = anchors.flap_height + delta
    original_notch_depth = anchors.notch_bottom_y - anchors.top_outer_y
    max_notch_depth = max(0.0, target_flap_height - tolerance)
    notch_scale = min(1.0, max_notch_depth / original_notch_depth)

    def resize_point(original_x: float, original_y: float) -> tuple[float, float]:
        x = original_x
        y = original_y

        if original_x < anchors.left_fold_x - tolerance:
            x -= delta
        elif original_x > anchors.right_fold_x + tolerance:
            x += delta

        if original_y < anchors.top_fold_y - tolerance:
            y -= delta
        if original_y >= anchors.back_bottom_y - tolerance:
            y += delta
        if original_y > anchors.bottom_fold_y + tolerance:
            y += delta

        if (
            original_x < anchors.left_fold_x - tolerance
            and abs(original_y - anchors.left_back_outer_y) <= tolerance
        ):
            angled_offset = (anchors.left_back_inner_y - anchors.left_back_outer_y) * (
                target_flap_height / anchors.flap_height
            )
            y = anchors.left_back_inner_y - angled_offset
        elif (
            original_x > anchors.right_fold_x + tolerance
            and abs(original_y - anchors.right_back_outer_y) <= tolerance
        ):
            angled_offset = (anchors.right_back_inner_y - anchors.right_back_outer_y) * (
                target_flap_height / anchors.flap_height
            )
            y = anchors.right_back_inner_y - angled_offset

        if (
            anchors.notch_left_x - tolerance <= original_x <= anchors.notch_right_x + tolerance
            and anchors.top_outer_y <= original_y <= anchors.notch_bottom_y + tolerance
        ):
            y = anchors.top_outer_y - delta + (original_y - anchors.top_outer_y) * notch_scale

        return x, y

    resized_paths = {
        path: transform_commands(commands, resize_point)
        for path, commands in parsed_paths.items()
    }
    resized_points = [point for commands in resized_paths.values() for point in command_points(commands)]
    min_x, min_y, max_x, max_y = bbox(resized_points)
    view_x, view_y, view_width, view_height = viewbox
    translate_x = view_x + (view_width - (max_x - min_x)) / 2.0 - min_x
    translate_y = view_y + (view_height - (max_y - min_y)) / 2.0 - min_y

    def translate_point(x: float, y: float) -> tuple[float, float]:
        return x + translate_x, y + translate_y

    for path, commands in resized_paths.items():
        translated = transform_commands(commands, translate_point)
        path.set("d", serialize_path(translated))

    remove_wrapper_paths(root)
    remove_existing_a4_rect(root)
    set_stroke_widths(root)
    add_a4_rect(root, viewbox)
    root.set(DOCNAME_ATTR, output.name)

    output.parent.mkdir(parents=True, exist_ok=True)
    tree.write(output, encoding="UTF-8", xml_declaration=True)

    target_height = anchors.flap_height + delta
    print(
        f"Wrote {output} "
        f"(scale={scale_percent:g}%, flap={target_height:.2f}pt, delta={delta:.2f}pt)"
    )


def main(argv: list[str] | None = None) -> None:
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("inkscape", INKSCAPE_NS)
    ET.register_namespace("sodipodi", SODIPODI_NS)

    args = parse_args(argv)
    scale_percent = as_float(args.scale)
    output = args.output or default_output(args.scale)

    try:
        resize_svg(args.template, output, scale_percent, args.tolerance)
    except FileNotFoundError as exc:
        raise SystemExit(f"File not found: {exc.filename}") from exc
    except ET.ParseError as exc:
        raise SystemExit(f"Could not parse SVG: {exc}") from exc
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
