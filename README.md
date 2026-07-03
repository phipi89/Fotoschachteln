# Fotoschachteln

Cardboard boxes for storing my photos.
Pre-generated files are in `svg/` and `dxf/`.

![A couple of boxes in use.](docs/use.jpg)

In addition to the main cut outline, each file contains score lines and an
A4-sized outline. Each box also has a matching wrapper in a corresponding file.

To generate other boxes:

```bash
./resize_box.py 90 --size 10x15 --output out.svg
```
