"""Decoders for the image types Noesis reads natively (PNG, JPEG, BMP, TGA, GIF), in Python and
numpy. They are ports of openoesis' (crates/openoesis-formats png_image.rs, jpeg_image.rs,
bmp.rs, tga.rs, gif_image.rs, behind its bundled fmt_png/fmt_jpeg/fmt_bmp/fmt_tga/fmt_gif
plugins) and give the same RGBA32 pixels on the same files, the engine's quirks included.

Each module has checkType(data) (the handler's type check) and decode(data, ...) returning
(width, height, RGBA32 bytearray, top row first), raising ValueError on data it can't read
(gif.decode returns every frame)."""
