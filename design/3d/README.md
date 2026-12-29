# 3D illustration

`evidence-layers.py` builds the landing page's "Why trust it" illustration in
Blender: a web page with three report cards floating above it, each tied by a
thread to the element it describes. The cards use the dashboard's provenance
colours (measured teal, AI-judgment violet, withheld slate), converted from the
OKLCH values in `frontend/src/index.css`, so change them there first.

It runs headless with the `bpy` wheel, no Blender install needed (Python 3.11):

```bash
python3.11 -m venv .venv && .venv/bin/pip install bpy pillow
.venv/bin/python evidence-layers.py render.png 2000 1400 128   # Cycles, ~5 min on CPU
.venv/bin/python post.py render.png evidence-layers             # edge fade, crop, WebP/AVIF
cp evidence-layers-{720,1440}.{avif,webp} ../../frontend/src/assets/3d/
```

Preview at `800 560 16` first (about ten seconds). The page ships a still image
rather than a WebGL scene on purpose: the AVIF is 12-26 KB and lazy-loaded,
where a 3D runtime would cost a site-audit tool its own load time.
