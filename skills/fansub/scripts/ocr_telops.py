"""On-screen text, once per second, with the local macOS Vision text recogniser -> build/ocr.json.

The video's own captions are a human transcript of key lines and the source for signs; use them
to correct Whisper mishearings (names, places) and to list every sign to typeset. Runs on-device.
usage: uv run --no-project --with pyobjc-framework-Vision --with pyobjc-framework-Quartz python3 ocr_telops.py <episode_dir> [step_seconds]
"""
import shutil
import subprocess
import sys

import Quartz
import Vision
from Foundation import NSData

from fansub_lib import episode_from_argv

ep = episode_from_argv()
step = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0


def ocr(png):
    src = Quartz.CGImageSourceCreateWithData(NSData.dataWithBytes_length_(png, len(png)), None)
    img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLanguages_(["ja-JP", "en-US"])
    req.setRecognitionLevel_(0)
    ok, err = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, None).performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(str(err))
    out = []
    for r in req.results() or []:
        c = r.topCandidates_(1)[0]
        b = r.boundingBox()
        out.append({"text": c.string(), "conf": round(float(c.confidence()), 2),
                    "box": [round(b.origin.x * 1920), round((1 - b.origin.y - b.size.height) * 1080), round(b.size.width * 1920), round(b.size.height * 1080)]})
    return out


tmp = ep.build / "ocr_frames"
tmp.mkdir(exist_ok=True)
if not any(tmp.glob("*.jpg")):
    subprocess.run(["ffmpeg", "-v", "error", "-threads", "4", "-i", str(ep.video), "-vf", f"fps={1 / step}", "-q:v", "2", str(tmp / "%05d.jpg")], check=True)
res = []
for n, f in enumerate(sorted(tmp.glob("*.jpg"))):
    res.append({"t": round(n * step, 2), "lines": ocr(f.read_bytes())})
shutil.rmtree(tmp)
ep.write("ocr.json", {"step": step, "frames": res})
print(len(res), "frames")
