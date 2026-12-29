"""Fade the render's alpha toward the frame edges, so the soft ground shadow never
meets the image border as a straight line, then save PNG/WebP/AVIF."""
import sys
from PIL import Image, ImageChops, ImageDraw, ImageFilter

src, base = sys.argv[1], sys.argv[2]
im = Image.open(src).convert("RGBA")
w, h = im.size
mask = Image.new("L", (w, h), 0)
ImageDraw.Draw(mask).ellipse((int(w * 0.04), int(h * 0.02), int(w * 0.96), int(h * 0.98)), fill=255)
mask = mask.filter(ImageFilter.GaussianBlur(radius=w * 0.05))
r, g, b, a = im.split()
im = Image.merge("RGBA", (r, g, b, ImageChops.multiply(a, mask)))
bbox = im.getchannel("A").point(lambda v: 255 if v > 6 else 0).getbbox()
pad = int(w * 0.015)
im = im.crop((max(0, bbox[0] - pad), max(0, bbox[1] - pad), min(w, bbox[2] + pad), min(h, bbox[3] + pad)))
im.save(base + ".png", optimize=True)
for width in (720, 1440):
    scaled = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    scaled.save(f"{base}-{width}.webp", quality=82, method=6)
    try:
        scaled.save(f"{base}-{width}.avif", quality=60)
    except Exception as exc:  # Pillow without AVIF
        print("no avif:", exc)
print(im.size)
