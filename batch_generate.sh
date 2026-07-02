#!/usr/bin/env bash
set -euo pipefail

mkdir -p svg dxf

for photos in $(seq 40 5 130); do
  svg_file="svg/9x13-${photos}.svg"
  wrapper_svg_file="svg/9x13-${photos}-wrapper.svg"
  dxf_file="dxf/9x13-${photos}.dxf"
  wrapper_dxf_file="dxf/9x13-${photos}-wrapper.dxf"

  ./resize_box.py \
    "${photos}" \
    --size 9x13 \
    --output "${svg_file}" \
    --wrapper-output "${wrapper_svg_file}"
  ./svg_to_dxf.py "${svg_file}" "${dxf_file}"
  ./svg_to_dxf.py "${wrapper_svg_file}" "${wrapper_dxf_file}"
done
