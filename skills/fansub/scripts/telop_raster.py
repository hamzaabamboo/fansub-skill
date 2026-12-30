"""Ink bounds of ASS events, rendered with the system's libass through ctypes. Library of telop_layout.py and gate_layout.py."""
import ctypes as C
from ctypes.util import find_library
from functools import lru_cache

import numpy as np


class Image(C.Structure):
    pass


Image._fields_ = [
    ("w", C.c_int), ("h", C.c_int), ("stride", C.c_int),
    ("bitmap", C.POINTER(C.c_ubyte)), ("colour", C.c_uint32),
    ("x", C.c_int), ("y", C.c_int), ("next", C.POINTER(Image)), ("type", C.c_int),
]


class Raster:
    def __init__(self, fonts, styles):
        api = C.CDLL(find_library("ass") or "/opt/homebrew/lib/libass.dylib")
        ptr, string, integer = C.c_void_p, C.c_char_p, C.c_int
        callback = C.CFUNCTYPE(None, integer, string, ptr, ptr)
        self.log = callback(lambda *_: None)

        def bind(name, result, *args):
            fn = getattr(api, f"ass_{name}")
            fn.restype, fn.argtypes = result, args
            return fn

        self.lib = bind("library_init", ptr)()
        bind("set_message_cb", None, ptr, callback, ptr)(self.lib, self.log, None)
        self.renderer = bind("renderer_init", ptr, ptr)(self.lib)
        bind("set_frame_size", None, ptr, integer, integer)(self.renderer, 1920, 1080)
        add = bind("add_font", None, ptr, string, string, integer)
        for font in sorted(fonts.iterdir()):
            if font.suffix.lower() in (".ttf", ".otf", ".ttc"):
                data = font.read_bytes()
                add(self.lib, font.name.encode(), data, len(data))
        bind("set_fonts", None, ptr, string, string, integer, string, integer)(
            self.renderer, None, b"sans-serif", 1, None, 1)
        self.read = bind("read_memory", ptr, ptr, string, C.c_size_t, string)
        self.render = bind("render_frame", C.POINTER(Image), ptr, ptr, C.c_longlong, C.POINTER(integer))
        self.free = bind("free_track", None, ptr)
        self.close_renderer = bind("renderer_done", None, ptr)
        self.close_library = bind("library_done", None, ptr)
        self.header = "\n".join([
            "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1920", "PlayResY: 1080",
            "ScaledBorderAndShadow: yes", "WrapStyle: 2", "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            *styles, "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ])

    def bounds(self, events):
        lines = tuple((e["layer"], e["style"], e["tags"], e["text"]) for e in events if "text" in e)
        return self._bounds(lines)

    @lru_cache(maxsize=8192)
    def _bounds(self, events):
        boxes = [(int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1)
                 for x, y in self._pixels(events)]
        if not boxes:
            return None
        return tuple(fn(box[i] for box in boxes) for i, fn in enumerate((min, min, max, max)))

    def bottom_edge(self, events):
        lines = tuple((e["layer"], e["style"], e["tags"], e["text"]) for e in events if "text" in e)
        edge = np.full(1920, -1)
        for x, y in self._pixels(lines):
            visible = (x >= 0) & (x < 1920)
            np.maximum.at(edge, x[visible], y[visible] + 1)
        return edge

    def _pixels(self, events):
        script = (self.header + "\n" + "\n".join(
            f"Dialogue: {layer},0:00:00.00,0:00:02.00,{style},,0,0,0,,{{{tags}}}{text}"
            for layer, style, tags, text in events
        ) + "\n").encode()
        track = self.read(self.lib, script, len(script), b"UTF-8")
        if not track:
            raise ValueError("libass rejected the geometry probe")
        try:
            p = self.render(self.renderer, track, 1000, None)
            while p:
                im = p.contents
                if im.w and im.h and im.colour & 255 < 224:
                    data = np.ctypeslib.as_array(im.bitmap, shape=(im.stride * (im.h - 1) + im.w,))
                    rows = np.lib.stride_tricks.as_strided(data, shape=(im.h, im.w), strides=(im.stride, 1))
                    y, x = np.nonzero(rows > 32)
                    if x.size:
                        yield x + im.x, y + im.y
                p = im.next
        finally:
            self.free(track)

    def close(self):
        self._bounds.cache_clear()
        self.close_renderer(self.renderer)
        self.close_library(self.lib)
