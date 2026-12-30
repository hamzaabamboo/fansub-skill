"""One frame per second (frame n = 30k, exact pts k.0 s) -> OCR rows and review thumbnails.

A frame whose 32x18 luminance blocks all stay within STILL of the last recognised frame reuses its rows.
Rows stream to ocr.jsonl, so a rerun resumes; ocr.json is written when the end is reached.
Requires a 1920×1080, 30fps source and macOS VideoToolbox. Probe the source first; adapt the decoder
for other geometry or frame rates. Outputs are an initial inventory, not frame-exact caption timing.
usage: uv run --no-project --with numpy --with rapidocr --with onnxruntime --with opencv-python-headless python3 scan_rapidocr.py <video> <out_dir> <end>
"""
import json
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from rapidocr import LangRec, RapidOCR

W, H = 1920, 1080
STILL = 1.5
video, out, end = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3])
(out / "thumbs").mkdir(parents=True, exist_ok=True)
stream = out / "ocr.jsonl"
rows = [json.loads(l) for l in stream.read_text(encoding="utf-8").splitlines()] if stream.exists() else []
engine = RapidOCR(params={"Rec.lang_type": LangRec.JAPAN, "Global.log_level": "critical", "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                          "Det.limit_type": "max", "Det.limit_side_len": 960})
start = len(rows)
proc = subprocess.Popen(["ffmpeg", "-v", "error", "-hwaccel", "videotoolbox", "-threads", "2", "-ss", str(start), "-i", video,
                         "-vf", "select=not(mod(n\\,30)),format=bgr24", "-fps_mode", "passthrough", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
last, lines, began = None, [], time.time()
for t in range(start, end):
    raw = proc.stdout.read(W * H * 3)
    if len(raw) < W * H * 3:
        break
    frame = np.frombuffer(raw, np.uint8).reshape(H, W, 3)
    small = cv2.resize(frame, (384, 216), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out / "thumbs" / f"{t:05d}.jpg"), small, [cv2.IMWRITE_JPEG_QUALITY, 85])
    blocks = cv2.resize(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (32, 18), interpolation=cv2.INTER_AREA).astype(float)
    still = last is not None and np.abs(blocks - last).max() < STILL
    if not still:
        res = engine(frame)
        lines = []
        if res.txts is not None:
            for quad, text, conf in zip(res.boxes, res.txts, res.scores):
                x0, y0 = quad.min(axis=0)
                x1, y1 = quad.max(axis=0)
                lines.append({"text": text, "conf": round(float(conf), 2), "box": [round(float(x0)), round(float(y0)), round(float(x1 - x0)), round(float(y1 - y0))]})
        last = blocks
    rows.append({"t": float(t), "still": bool(still), "lines": lines})
    with stream.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rows[-1], ensure_ascii=False) + "\n")
    if t % 120 == 0:
        rate = (t - start + 1) / (time.time() - began)
        print(f"{t}/{end} rate {rate:.1f} f/s eta {(end - t) / rate / 60:.1f} min", flush=True)
proc.stdout.close()
proc.wait()
(out / "ocr.json").write_text(json.dumps({"step": 1.0, "frames": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
print("done", len(rows), "frames")
