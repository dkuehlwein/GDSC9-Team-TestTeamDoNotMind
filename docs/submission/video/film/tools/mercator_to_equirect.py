"""Turn the app's square Web Mercator world capture into an equirectangular globe texture.

    uv run --with numpy==2.1.3 --with pillow==11.0.0 python tools/mercator_to_equirect.py

Reads assets/globe/<name>-mercator.png (4096 x 4096, lng -180..180, lat +-85.05), writes
assets/globe/<name>.jpg (4096 x 2048, lat +-90). Rows past +-85.05 repeat the edge row.
"""

import math
import os

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
GLOBE = os.path.join(HERE, "..", "assets", "globe")
W, H = 4096, 2048

for name in ("world-base", "world-gaps"):
    src = np.asarray(Image.open(os.path.join(GLOBE, f"{name}-mercator.png")).convert("RGB"))
    sh, sw, _ = src.shape
    lat = (0.5 - (np.arange(H) + 0.5) / H) * math.pi  # +pi/2 .. -pi/2
    lim = math.radians(85.0511)
    merc_y = np.log(np.tan(math.pi / 4 + np.clip(lat, -lim, lim) / 2))
    rows = np.clip(((1 - merc_y / math.pi) / 2 * sh).astype(int), 0, sh - 1)
    cols = np.clip(((np.arange(W) + 0.5) / W * sw).astype(int), 0, sw - 1)
    out = src[rows[:, None], cols[None, :]]
    Image.fromarray(out).save(os.path.join(GLOBE, f"{name}.jpg"), quality=92)
    print("wrote", name, out.shape)
