"""A small TrueType text renderer for the viewer's overlays: the fonts openoesis-gui draws with
(egui's default fonts, bundled in lib/fonts: Ubuntu-Light for proportional text, Hack for
monospace), rendered as egui does it.

- The font file: cmap (format 4, and 12 when present), hmtx/hhea, loca/glyf with simple and
  composite glyphs. No hinting, no kerning.
- Sizes are egui's: a font of `size` pixels has `size` = ascent - descent (ab_glyph's PxScale,
  hhea metrics), its row is round(ascent) - round(descent) + round(line gap) pixels high.
- Glyphs are rasterized once per size (ab_glyph_rasterizer's exact-area accumulation, the
  quadratic curves flattened as it does) and placed at whole pixels along the pen.
- Alpha is egui's dark-mode coverage curve, 2c - c^2; `bold` widens the coverage by about a
  pixel per 16 pixels of size (an emboldened look like SDL_ttf's, egui has no bold)."""
import math
import os
import struct

import numpy as np

FONTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
PROPORTIONAL = os.path.join(FONTS, "Ubuntu-Light.ttf")
MONOSPACE = os.path.join(FONTS, "Hack-Regular.ttf")


class Font:
    """A TrueType font file's glyphs and metrics, in font units."""

    _cache = {}

    @classmethod
    def load(cls, path):
        if path not in cls._cache:
            with open(path, "rb") as f:
                cls._cache[path] = cls(f.read())
        return cls._cache[path]

    def __init__(self, data):
        self.data = data
        count = struct.unpack_from(">H", data, 4)[0]
        self.tables = {}
        for i in range(count):
            tag, _, offset, length = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            self.tables[tag.decode("latin-1")] = (offset, length)
        head = self.tables["head"][0]
        self.unitsPerEm = struct.unpack_from(">H", data, head + 18)[0]
        self.longLoca = struct.unpack_from(">h", data, head + 50)[0] == 1
        hhea = self.tables["hhea"][0]
        self.ascender, self.descender, self.lineGap = struct.unpack_from(">hhh", data, hhea + 4)
        self.numHMetrics = struct.unpack_from(">H", data, hhea + 34)[0]
        self.numGlyphs = struct.unpack_from(">H", data, self.tables["maxp"][0] + 4)[0]
        self.cmap = self._readCmap()
        self._outlines = {}

    def _readCmap(self):
        data = self.data
        base = self.tables["cmap"][0]
        subtables = []
        for i in range(struct.unpack_from(">H", data, base + 2)[0]):
            platform, encoding, offset = struct.unpack_from(">HHI", data, base + 4 + 8 * i)
            fmt = struct.unpack_from(">H", data, base + offset)[0]
            subtables.append((fmt, platform, encoding, base + offset))
        mapping = {}
        for fmt, platform, encoding, at in sorted(subtables, key=lambda s: s[0]):
            if fmt == 4 and (platform == 0 or (platform == 3 and encoding in (1, 10))):
                segs = struct.unpack_from(">H", data, at + 6)[0] // 2
                ends = struct.unpack_from(">%dH" % segs, data, at + 14)
                starts = struct.unpack_from(">%dH" % segs, data, at + 16 + 2 * segs)
                deltas = struct.unpack_from(">%dh" % segs, data, at + 16 + 4 * segs)
                rangeAt = at + 16 + 6 * segs
                ranges = struct.unpack_from(">%dH" % segs, data, rangeAt)
                for s in range(segs):
                    for c in range(starts[s], ends[s] + 1):
                        if c == 0xFFFF:
                            continue
                        if ranges[s] == 0:
                            g = (c + deltas[s]) & 0xFFFF
                        else:
                            where = rangeAt + 2 * s + ranges[s] + 2 * (c - starts[s])
                            g = struct.unpack_from(">H", data, where)[0]
                            if g:
                                g = (g + deltas[s]) & 0xFFFF
                        if g:
                            mapping.setdefault(c, g)
            elif fmt == 12 and (platform == 0 or (platform == 3 and encoding == 10)):
                groups = struct.unpack_from(">I", data, at + 12)[0]
                for i in range(groups):
                    start, end, glyph = struct.unpack_from(">III", data, at + 16 + 12 * i)
                    for c in range(start, end + 1):
                        mapping.setdefault(c, glyph + c - start)
        return mapping

    def glyphIndex(self, char):
        return self.cmap.get(ord(char), 0)

    def advance(self, glyph):
        hmtx = self.tables["hmtx"][0]
        i = min(glyph, self.numHMetrics - 1)
        return struct.unpack_from(">H", self.data, hmtx + 4 * i)[0]

    def _glyphRange(self, glyph):
        loca = self.tables["loca"][0]
        if self.longLoca:
            start, end = struct.unpack_from(">II", self.data, loca + 4 * glyph)
        else:
            start, end = (2 * v for v in struct.unpack_from(">HH", self.data, loca + 2 * glyph))
        return self.tables["glyf"][0] + start, end - start

    def outline(self, glyph):
        """The glyph's contours: lists of (x, y, on curve) in font units (y up)."""
        if glyph not in self._outlines:
            self._outlines[glyph] = self._outline(glyph, 0) if 0 <= glyph < self.numGlyphs else []
        return self._outlines[glyph]

    def _outline(self, glyph, depth):
        at, length = self._glyphRange(glyph)
        if length <= 0 or depth > 8:
            return []
        data = self.data
        contours = struct.unpack_from(">h", data, at)[0]
        if contours >= 0:
            return self._simple(at, contours)
        result = []
        p = at + 10
        while True:
            flags, component = struct.unpack_from(">HH", data, p)
            p += 4
            if flags & 1:
                dx, dy = struct.unpack_from(">hh", data, p)
                p += 4
            else:
                dx, dy = struct.unpack_from(">bb", data, p)
                p += 2
            a, b, c, d = 1.0, 0.0, 0.0, 1.0
            if flags & 8:
                a = d = struct.unpack_from(">h", data, p)[0] / 16384.0
                p += 2
            elif flags & 0x40:
                a, d = (v / 16384.0 for v in struct.unpack_from(">hh", data, p))
                p += 4
            elif flags & 0x80:
                a, b, c, d = (v / 16384.0 for v in struct.unpack_from(">hhhh", data, p))
                p += 8
            if not flags & 2:
                dx = dy = 0  # point matching: not supported, placed at the origin
            for contour in self._outline(component, depth + 1):
                result.append([(x * a + y * c + dx, x * b + y * d + dy, on) for x, y, on in contour])
            if not flags & 0x20:
                break
        return result

    def _simple(self, at, contours):
        data = self.data
        ends = struct.unpack_from(">%dH" % contours, data, at + 10)
        if not ends:
            return []
        count = ends[-1] + 1
        p = at + 10 + 2 * contours
        p += 2 + struct.unpack_from(">H", data, p)[0]  # instructions
        flags = []
        while len(flags) < count:
            f = data[p]
            p += 1
            flags.append(f)
            if f & 8:
                flags.extend([f] * data[p])
                p += 1
        flags = flags[:count]

        def coords(short, same):
            nonlocal p
            out, v = [], 0
            for f in flags:
                if f & short:
                    delta = data[p]
                    p += 1
                    v += delta if f & same else -delta
                elif not f & same:
                    v += struct.unpack_from(">h", data, p)[0]
                    p += 2
                out.append(v)
            return out

        xs = coords(2, 16)
        ys = coords(4, 32)
        result, start = [], 0
        for end in ends:
            result.append([(xs[i], ys[i], bool(flags[i] & 1)) for i in range(start, end + 1)])
            start = end + 1
        return result


def quads(contour):
    """A closed contour as (p0, control or None, p1) segments: implied on-curve points
    between consecutive off-curve ones."""
    n = len(contour)
    if n == 0:
        return []
    points = [(x, y) for x, y, _ in contour]
    on = [o for _, _, o in contour]
    # start at an on-curve point (or the midpoint of the first two off-curve ones)
    if on[0]:
        start = points[0]
        order = list(range(1, n)) + [0]
    elif on[-1]:
        start = points[-1]
        order = list(range(n))
    else:
        start = ((points[0][0] + points[-1][0]) / 2.0, (points[0][1] + points[-1][1]) / 2.0)
        order = list(range(n))
    segments = []
    cur, control = start, None
    for i in order:
        p = points[i]
        if on[i]:
            segments.append((cur, control, p))
            cur, control = p, None
        elif control is None:
            control = p
        else:
            mid = ((control[0] + p[0]) / 2.0, (control[1] + p[1]) / 2.0)
            segments.append((cur, control, mid))
            cur, control = mid, p
    segments.append((cur, control, start))
    return segments


class Rasterizer:
    """ab_glyph_rasterizer's accumulation buffer (font-rs' algorithm), in float32."""

    def __init__(self, width, height):
        self.w, self.h = width, height
        self._acc = [0.0] * (width * height + 4)

    def line(self, x0, y0, x1, y1):
        if abs(y0 - y1) <= 1.1920929e-07:
            return
        if y0 < y1:
            direction = 1.0
        else:
            direction = -1.0
            x0, y0, x1, y1 = x1, y1, x0, y0
        a = self._acc
        size = len(a)
        w = self.w
        dxdy = (x1 - x0) / (y1 - y0)
        x = x0
        ystart = int(y0) if y0 > 0 else 0
        if y0 < 0.0:
            x -= y0 * dxdy
        for y in range(ystart, min(self.h, math.ceil(y1))):
            linestart = y * w
            dy = min(y + 1.0, y1) - max(float(y), y0)
            xnext = x + dxdy * dy
            d = dy * direction
            xa, xb = (x, xnext) if x < xnext else (xnext, x)
            xafloor = math.floor(xa)
            xai = int(xafloor)
            xbceil = math.ceil(xb)
            xbi = int(xbceil)
            at = linestart + xai
            if at < 0:
                x = xnext
                continue
            if xbi <= xai + 1:
                xmf = 0.5 * (x + xnext) - xafloor
                if at < size:
                    a[at] += d - d * xmf
                if at + 1 < size:
                    a[at + 1] += d * xmf
            else:
                s = 1.0 / (xb - xa)
                xaf = xa - xafloor
                a0 = 0.5 * s * (1.0 - xaf) * (1.0 - xaf)
                xbf = xb - xbceil + 1.0
                am = 0.5 * s * xbf * xbf
                if at < size:
                    a[at] += d * a0
                if xbi == xai + 2:
                    if at + 1 < size:
                        a[at + 1] += d * (1.0 - a0 - am)
                else:
                    a1 = s * (1.5 - xaf)
                    if at + 1 < size:
                        a[at + 1] += d * (a1 - a0)
                    for xi in range(xai + 2, xbi - 1):
                        if linestart + xi < size:
                            a[linestart + xi] += d * s
                    a2 = a1 + (xbi - xai - 3) * s
                    if linestart + xbi - 1 < size:
                        a[linestart + xbi - 1] += d * (1.0 - a2 - am)
                if linestart + xbi < size:
                    a[linestart + xbi] += d * am
            x = xnext

    def quad(self, p0, p1, p2):
        devx = p0[0] - 2.0 * p1[0] + p2[0]
        devy = p0[1] - 2.0 * p1[1] + p2[1]
        devsq = devx * devx + devy * devy
        if devsq < 0.333:
            self.line(p0[0], p0[1], p2[0], p2[1])
            return
        n = 1 + int(math.floor(math.sqrt(math.sqrt(3.0 * devsq))))
        p = p0
        for i in range(1, n):
            t = i / float(n)
            ax, ay = p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t
            bx, by = p1[0] + (p2[0] - p1[0]) * t, p1[1] + (p2[1] - p1[1]) * t
            pn = (ax + (bx - ax) * t, ay + (by - ay) * t)
            self.line(p[0], p[1], pn[0], pn[1])
            p = pn
        self.line(p[0], p[1], p2[0], p2[1])

    def coverage(self):
        """(h, w) coverage 0..1: the running sum's magnitude."""
        acc = np.cumsum(np.array(self._acc[:self.w * self.h], np.float32))
        return np.minimum(np.abs(acc), 1.0).reshape(self.h, self.w)


class Face:
    """A font at a pixel size: metrics, glyph bitmaps (cached) and text rendering."""

    def __init__(self, path, size):
        self.font = Font.load(path)
        f = self.font
        self.size = size
        self.scale = size / float(f.ascender - f.descender)
        self.ascent = int(round(f.ascender * self.scale))
        self.descent = int(round(f.descender * self.scale))
        self.lineGap = int(round(f.lineGap * self.scale))
        self.lineHeight = self.ascent - self.descent + self.lineGap
        self._glyphs = {}

    def glyph(self, char):
        """(advance in pixels, coverage (h, w) float32 or None, left, top relative to the pen
        on the baseline)."""
        if char not in self._glyphs:
            f = self.font
            g = f.glyphIndex(char)
            advance = f.advance(g) * self.scale
            contours = f.outline(g)
            points = [(x, y) for c in contours for x, y, _ in c]
            if not points:
                self._glyphs[char] = (advance, None, 0, 0)
            else:
                s = self.scale
                minx = math.floor(min(x for x, _ in points) * s)
                maxx = math.ceil(max(x for x, _ in points) * s)
                miny = math.floor(max(y for _, y in points) * -s)
                maxy = math.ceil(min(y for _, y in points) * -s)
                w, h = int(maxx - minx), int(maxy - miny)
                if w <= 0 or h <= 0:
                    self._glyphs[char] = (advance, None, 0, 0)
                else:
                    r = Rasterizer(w, h)

                    def px(p):
                        return (p[0] * s - minx, p[1] * -s - miny)

                    for contour in contours:
                        for p0, control, p1 in quads(contour):
                            if control is None:
                                a, b = px(p0), px(p1)
                                r.line(a[0], a[1], b[0], b[1])
                            else:
                                r.quad(px(p0), px(control), px(p1))
                    self._glyphs[char] = (advance, r.coverage(), minx, miny)
        return self._glyphs[char]

    def boldExtra(self):
        """The pixels emboldening widens a glyph by (and adds to its advance)."""
        return max(1, int(round(self.size / 16.0)))

    def width(self, text, bold=False):
        """The pen advance of `text` in pixels."""
        return sum(self.glyph(c)[0] for c in text) + (self.boldExtra() * len(text) if bold else 0)

    def textSize(self, text, bold=False):
        return int(math.ceil(self.width(text, bold))), self.lineHeight

    def coverage(self, text, bold=False):
        """(lineHeight, width) coverage of `text` on one row. Bold glyphs are their coverage
        spread `boldExtra()` pixels to the right, their advance that much wider."""
        extra = self.boldExtra() if bold else 0
        width = int(math.ceil(self.width(text, bold))) + 2
        out = np.zeros((self.lineHeight, max(width, 1)), np.float32)
        pen = 0.0
        for c in text:
            advance, cov, left, top = self.glyph(c)
            if cov is not None:
                if extra:
                    wide = np.zeros((cov.shape[0], cov.shape[1] + extra), np.float32)
                    for k in range(extra + 1):
                        np.maximum(wide[:, k:k + cov.shape[1]], cov, out=wide[:, k:k + cov.shape[1]])
                    cov = wide
                x, y = int(round(pen)) + left, self.ascent + top
                h, w = cov.shape
                x0, y0 = max(x, 0), max(y, 0)
                x1, y1 = min(x + w, out.shape[1]), min(y + h, out.shape[0])
                if x1 > x0 and y1 > y0:
                    region = out[y0:y1, x0:x1]
                    np.minimum(region + cov[y0 - y:y1 - y, x0 - x:x1 - x], 1.0, out=region)
            pen += advance + extra
        used = np.nonzero(out.max(axis=0) > 0)[0]
        right = max(int(math.ceil(pen)), int(used[-1]) + 1 if used.size else 0)
        return out[:, :right]

    def render(self, text, colour, bold=False):
        """(width, height, RGBA bytes) of `text` in `colour` (r, g, b 0..255)."""
        cov = self.coverage(text, bold)
        h, w = cov.shape
        rgba = np.empty((h, w, 4), np.uint8)
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = colour[0], colour[1], colour[2]
        alpha = 2.0 * cov - cov * cov
        rgba[..., 3] = np.clip(alpha * 255.0 + 0.5, 0, 255).astype(np.uint8)
        return w, h, rgba.tobytes()
