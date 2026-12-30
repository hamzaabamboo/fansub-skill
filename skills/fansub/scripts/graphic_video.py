"""Frame-indexed decoding shared by the graphic_* helpers.

Frame n is the picture displayed at n / fps seconds. A constant frame rate is required: the index is derived from
the probed rate, so variable-rate footage must be normalized to constant rate first; remuxing alone is insufficient.
"""
import subprocess
from pathlib import Path

import numpy as np


class Source:
    def __init__(self, path, matrix="bt709", colour_range="tv", threads=2, nice=15):
        self.path = Path(path)
        self.matrix, self.colour_range, self.threads, self.nice = matrix, colour_range, threads, nice
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate,width,height", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True).stdout.strip().split(",")
        self.width, self.height = int(out[0]), int(out[1])
        num, den = out[2].split("/")
        self.fps = int(num) / int(den)

    def at(self, seconds):
        """First frame displayed at or after `seconds` (the ceiling rule used for every span boundary)."""
        import math
        return math.ceil(seconds * self.fps - 1e-6)

    def decode(self, first, count, crop=None):
        """Yield (frame number, HxWx3 uint8 RGB) for `count` frames from `first`, cropped to (x, y, w, h)."""
        x, y, w, h = crop or (0, 0, self.width, self.height)
        seek = ["-ss", f"{(first - 0.5) / self.fps:.6f}"] if first > 0 else []
        command = ["ffmpeg", "-v", "error", "-threads", str(self.threads), *seek, "-i", str(self.path), "-frames:v", str(count),
                   "-vf", f"scale=in_color_matrix={self.matrix}:in_range={self.colour_range},format=rgb24,crop={w}:{h}:{x}:{y}",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-threads", "1", "-"]
        if self.nice:
            command = ["nice", "-n", str(self.nice), *command]
        process = subprocess.Popen(command, stdout=subprocess.PIPE)
        size = w * h * 3
        try:
            for n in range(first, first + count):
                raw = process.stdout.read(size)
                if len(raw) < size:
                    break
                yield n, np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        finally:
            process.stdout.close()
            code = process.wait()
            if code:
                raise subprocess.CalledProcessError(code, command)

    def frame(self, n, crop=None):
        return next(self.decode(n, 1, crop))[1]


def read_inventory(path):
    """Tab-separated inventory with header; `first`/`last` seconds, `box` as x,y,w,h or `-`."""
    import csv
    rows = []
    with open(path, encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE):
            row["first"], row["last"] = float(row["first"]), float(row["last"])
            row["box_list"] = None if row.get("box", "-") in ("", "-") else [int(v) for v in row["box"].split(",")]
            rows.append(row)
    return rows
