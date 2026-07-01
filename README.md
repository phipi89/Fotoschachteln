Resize the annotated cardboard box template by side/flap height percentage.

```bash
uv run box-resizer 90
```

This reads `templates/template.svg` and writes `90.svg`. The scale is relative to
the current top front flap height, inferred from the `front outer L/R` score-line
labels in the SVG.

Use a custom output path with:

```bash
uv run box-resizer 90 --output output/box-90.svg
```
