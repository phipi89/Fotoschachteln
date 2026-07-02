#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# ///

from __future__ import annotations

import argparse
import copy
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
    r"[MmLlHhVvCcZz]|[-+]?(?:(?:\d+\.\d*)|(?:\.\d+)|(?:\d+))(?:[eE][-+]?\d+)?"
)

CM_TO_PT = 72.0 / 2.54
TEMPLATE_PHOTO_SHORT_CM = 9.0
TEMPLATE_PHOTO_LONG_CM = 13.0
TEMPLATE_PHOTO_COUNT = 100.0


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


@dataclass(frozen=True)
class PhotoSize:
    short_cm: float
    long_cm: float


@dataclass(frozen=True)
class WrapperAnchors:
    top_y: float
    front_flap_end_y: float
    main_top_end_y: float
    back_flap_end_y: float
    main_bottom_end_y: float
    bottom_y: float


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Resize an annotated cardboard box SVG by photo count and photo size."
    )
    parser.add_argument(
        "photo_count",
        help="Photo count. Example: 90 writes 90.svg by default.",
    )
    parser.add_argument(
        "--size",
        default=f"{format_number(TEMPLATE_PHOTO_SHORT_CM)}x{format_number(TEMPLATE_PHOTO_LONG_CM)}",
        help="Photo size in cm as short x long. Defaults to 9x13.",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=Path("templates/9x13-100.svg"),
        help="Annotated source SVG template. Defaults to templates/9x13-100.svg.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Output SVG path. Defaults to <photo-count>.svg.",
    )
    parser.add_argument(
        "--wrapper-output",
        type=Path,
        help="Wrapper SVG path. Defaults to <output-stem>-wrapper.svg.",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=2.0,
        help="Coordinate tolerance in SVG points for fold/edge classification.",
    )
    return parser.parse_args(argv)


def default_output(photo_count: str, photo_size: PhotoSize) -> Path:
    safe = photo_count.strip().replace("/", "-")
    if photo_size != PhotoSize(TEMPLATE_PHOTO_SHORT_CM, TEMPLATE_PHOTO_LONG_CM):
        size = f"{format_number(photo_size.short_cm)}x{format_number(photo_size.long_cm)}"
        return Path(f"{size}-{safe}.svg")
    return Path(f"{safe}.svg")


def default_wrapper_output(output: Path) -> Path:
    return output.with_name(f"{output.stem}-wrapper{output.suffix or '.svg'}")


def parse_photo_count(photo_count: str) -> float:
    try:
        count = float(photo_count.strip())
    except ValueError as exc:
        raise SystemExit(f"Invalid photo count: {photo_count}") from exc

    if count <= 0:
        raise SystemExit("Photo count must be positive")
    return count


def parse_photo_size(size: str) -> PhotoSize:
    match = re.fullmatch(
        r"\s*([0-9]+(?:\.[0-9]+)?)\s*[xX,]\s*([0-9]+(?:\.[0-9]+)?)\s*",
        size,
    )
    if not match:
        raise SystemExit(f"Invalid photo size {size!r}; use e.g. 10x15")

    first = float(match.group(1))
    second = float(match.group(2))
    short_cm = min(first, second)
    long_cm = max(first, second)
    if short_cm <= 0 or long_cm <= 0:
        raise SystemExit("Photo size must be positive")
    return PhotoSize(short_cm=short_cm, long_cm=long_cm)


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
        elif active in {"H", "h"}:
            while index < len(tokens) and not is_command(tokens[index]):
                x = float(tokens[index])
                index += 1
                if active == "h":
                    x += current[0]
                current = (x, current[1])
                commands.append(Command("L", (current,)))
        elif active in {"V", "v"}:
            while index < len(tokens) and not is_command(tokens[index]):
                y = float(tokens[index])
                index += 1
                if active == "v":
                    y += current[1]
                current = (current[0], y)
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


def infer_wrapper_anchors(root: ET.Element) -> WrapperAnchors:
    wrapper = single_labeled_path(root, "wrapper")
    points = path_points(wrapper)
    if not points:
        raise SystemExit("Could not infer wrapper geometry")

    y_values = cluster_values([y for _, y in points], tolerance=0.2)
    if len(y_values) < 17:
        raise SystemExit("Wrapper path does not have the expected seam structure")

    # The wrapper uses triangular insets around the four internal seams. In the
    # sorted Y coordinates, those seam centers are the middle value of each
    # three-coordinate inset cluster.
    return WrapperAnchors(
        top_y=y_values[0],
        front_flap_end_y=y_values[3],
        main_top_end_y=y_values[6],
        back_flap_end_y=y_values[9],
        main_bottom_end_y=y_values[12],
        bottom_y=y_values[-1],
    )


def cluster_values(values: list[float], tolerance: float) -> list[float]:
    clusters: list[list[float]] = []
    for value in sorted(values):
        if clusters and abs(value - clusters[-1][-1]) <= tolerance:
            clusters[-1].append(value)
        else:
            clusters.append([value])
    return [sum(cluster) / len(cluster) for cluster in clusters]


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


def remove_non_wrapper_paths(root: ET.Element) -> None:
    for parent in root.iter():
        for child in list(parent):
            if child.tag == PATH_TAG and path_label(child) != "wrapper":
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


def transform_and_center_paths(
    root: ET.Element,
    viewbox: tuple[float, float, float, float],
    include_path: Callable[[ET.Element], bool],
    transform: Callable[[float, float], tuple[float, float]],
) -> None:
    resized_paths: dict[ET.Element, list[Command]] = {}

    for path in find_paths(root):
        d = path.get("d")
        if d and include_path(path):
            resized_paths[path] = transform_commands(parse_path(d), transform)

    if not resized_paths:
        raise SystemExit("No paths selected for output")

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


def resize_svg(
    template: Path,
    output: Path,
    wrapper_output: Path,
    photo_count: float,
    photo_size: PhotoSize,
    tolerance: float,
) -> None:
    template_tree = ET.parse(template)
    template_root = template_tree.getroot()
    viewbox = parse_viewbox(template_root)
    anchors = infer_anchors(template_root)
    wrapper_anchors = infer_wrapper_anchors(template_root)
    height_delta = anchors.flap_height * (photo_count / TEMPLATE_PHOTO_COUNT - 1.0)
    long_delta = (photo_size.long_cm - TEMPLATE_PHOTO_LONG_CM) * CM_TO_PT
    short_delta = (photo_size.short_cm - TEMPLATE_PHOTO_SHORT_CM) * CM_TO_PT
    half_long_delta = long_delta / 2.0
    center_x = (anchors.left_fold_x + anchors.right_fold_x) / 2.0

    if anchors.flap_height + height_delta <= 0:
        raise SystemExit("Photo count would make the flap height zero or negative")

    target_flap_height = anchors.flap_height + height_delta
    original_notch_depth = anchors.notch_bottom_y - anchors.top_outer_y
    max_notch_depth = max(0.0, target_flap_height - tolerance)
    notch_scale = min(1.0, max_notch_depth / original_notch_depth)

    def resize_point(original_x: float, original_y: float) -> tuple[float, float]:
        x = original_x
        y = original_y

        is_notch_point = (
            anchors.notch_left_x - tolerance <= original_x <= anchors.notch_right_x + tolerance
            and anchors.top_outer_y <= original_y <= anchors.notch_bottom_y + tolerance
        )

        if not is_notch_point:
            if original_x < center_x - tolerance:
                x -= half_long_delta
            elif original_x > center_x + tolerance:
                x += half_long_delta

        if original_x < anchors.left_fold_x - tolerance:
            x -= height_delta
        elif original_x > anchors.right_fold_x + tolerance:
            x += height_delta

        if original_y < anchors.top_back_y - tolerance:
            y -= short_delta
        elif original_y > anchors.back_bottom_y + tolerance:
            y += short_delta

        if original_y < anchors.top_fold_y - tolerance:
            y -= height_delta
        if original_y >= anchors.back_bottom_y - tolerance:
            y += height_delta
        if original_y > anchors.bottom_fold_y + tolerance:
            y += height_delta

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

        if is_notch_point:
            y = (
                anchors.top_outer_y
                - short_delta
                - height_delta
                + (original_y - anchors.top_outer_y) * notch_scale
            )

        return x, y

    def wrapper_offset(original_y: float) -> float:
        seam_inset_tolerance = 8.0
        seams = [
            (wrapper_anchors.front_flap_end_y, height_delta),
            (wrapper_anchors.main_top_end_y, height_delta + short_delta),
            (wrapper_anchors.back_flap_end_y, 2.0 * height_delta + short_delta),
            (wrapper_anchors.main_bottom_end_y, 2.0 * height_delta + 2.0 * short_delta),
            (wrapper_anchors.bottom_y, 3.0 * height_delta + 2.0 * short_delta),
        ]
        for seam_y, offset in seams:
            if abs(original_y - seam_y) <= seam_inset_tolerance:
                return offset

        if original_y < wrapper_anchors.front_flap_end_y:
            return 0.0
        if original_y < wrapper_anchors.main_top_end_y:
            return height_delta
        if original_y < wrapper_anchors.back_flap_end_y:
            return height_delta + short_delta
        if original_y < wrapper_anchors.main_bottom_end_y:
            return 2.0 * height_delta + short_delta
        if original_y < wrapper_anchors.bottom_y:
            return 2.0 * height_delta + 2.0 * short_delta
        return 3.0 * height_delta + 2.0 * short_delta

    def resize_wrapper_point(original_x: float, original_y: float) -> tuple[float, float]:
        return original_x, original_y + wrapper_offset(original_y)

    root = copy.deepcopy(template_root)
    transform_and_center_paths(
        root,
        viewbox,
        lambda path: path_label(path) != "wrapper",
        resize_point,
    )
    remove_wrapper_paths(root)
    remove_existing_a4_rect(root)
    set_stroke_widths(root)
    add_a4_rect(root, viewbox)
    root.set(DOCNAME_ATTR, output.name)

    wrapper_root = copy.deepcopy(template_root)
    transform_and_center_paths(
        wrapper_root,
        viewbox,
        lambda path: path_label(path) == "wrapper",
        resize_wrapper_point,
    )
    remove_non_wrapper_paths(wrapper_root)
    remove_existing_a4_rect(wrapper_root)
    set_stroke_widths(wrapper_root)
    add_a4_rect(wrapper_root, viewbox)
    wrapper_root.set(DOCNAME_ATTR, wrapper_output.name)

    output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(output, encoding="UTF-8", xml_declaration=True)
    wrapper_output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(wrapper_root).write(wrapper_output, encoding="UTF-8", xml_declaration=True)

    target_height = anchors.flap_height + height_delta
    print(
        f"Wrote {output} "
        f"(photos={photo_count:g}, size={photo_size.short_cm:g}x{photo_size.long_cm:g}cm, "
        f"flap={target_height:.2f}pt, height_delta={height_delta:.2f}pt)"
    )
    print(f"Wrote {wrapper_output}")


def main(argv: list[str] | None = None) -> None:
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("inkscape", INKSCAPE_NS)
    ET.register_namespace("sodipodi", SODIPODI_NS)

    args = parse_args(argv)
    photo_count = parse_photo_count(args.photo_count)
    photo_size = parse_photo_size(args.size)
    output = args.output or default_output(args.photo_count, photo_size)
    wrapper_output = args.wrapper_output or default_wrapper_output(output)

    try:
        resize_svg(args.template, output, wrapper_output, photo_count, photo_size, args.tolerance)
    except FileNotFoundError as exc:
        raise SystemExit(f"File not found: {exc.filename}") from exc
    except ET.ParseError as exc:
        raise SystemExit(f"Could not parse SVG: {exc}") from exc
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
