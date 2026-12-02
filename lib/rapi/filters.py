"""Image filters for rapi.image*: Image_GaussianBlur (noesis.dll 1800277f0) and
Image_NormalMapFromHeightMapEx (18005c2e0) with the clamped Image_InterpolatedSample, and
imagePrefilterRoughness (the NoesisPython.dll wrapper's own filter). Ported
from openoesis-core image_codecs/filters.rs in 32-bit float with the engine's operation order
(per-texel loops become numpy arrays; sums keep their tap order), so the bytes match."""
import math

import numpy as np

F32 = np.float32
I64 = np.int64
U8 = np.uint8


def _f32bits(bits):
    return np.array([bits], dtype=np.uint32).view(F32)[0]


def _truncI64(x):
    """Rust's `as i64` from a float: truncation, saturating, NaN to 0."""
    x = np.trunc(np.asarray(x, dtype=np.float64))
    nan = np.isnan(x)
    big, small = x >= 2.0 ** 63, x < -(2.0 ** 63)
    out = np.where(nan | big | small, 0, x).astype(I64)
    out[big] = 2 ** 63 - 1
    out[small] = -(2 ** 63)
    return out


def _kernel(sigma):
    """The blur's kernel and its running sums (float32)."""
    sigma = F32(sigma)
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        c = F32(-0.5) / (sigma * sigma)
        peak = F32(1.0) / (np.sqrt(F32(2.0 * np.pi)) * sigma)
    radius = int(np.ceil(F32(abs(float(sigma))) * F32(2.5)))
    size = radius * 2 + 1
    kernel = np.zeros(size, dtype=F32)
    cumulative = np.zeros(size, dtype=F32)
    if size == 1:
        kernel[0] = cumulative[0] = 1.0
        return kernel, cumulative
    r = radius
    kernel[r] = peak
    s = peak
    e = _f32bits(0x402df854)
    for i in range(1, r + 1):
        fi = F32(i)
        v = np.power(e, fi * c * fi) * peak
        kernel[r - i] = kernel[r + i] = v
        s = s + v * F32(2.0)
    if sigma < 0:
        s = -s
        kernel[r] = kernel[r] + s * F32(2.0)
    kernel = (kernel / s).astype(F32)
    acc = F32(0)
    for i, k in enumerate(kernel):
        acc = acc + k
        cumulative[i] = acc
    return kernel, cumulative


def _ranges(n, size, cumulative):
    """Per output position p of an axis of length n: kernel range [k0, k1), and the norm."""
    half = size // 2
    p = np.arange(n, dtype=I64)
    k0 = np.maximum(half - p, 0)
    first = k0 - (half - p)
    k1 = np.minimum(size, n - first)
    lo = np.where(k0 == 0, F32(0), cumulative[np.maximum(k0 - 1, 0)])
    norm = (cumulative[k1 - 1] - lo).astype(F32)
    return k0, np.maximum(k1, k0), norm, half


def gaussianBlur(src, width, height, sigma):
    """Separable blur with sigma (negative sharpens), kernel radius ceil(|sigma| * 2.5),
    weights renormalized at the edges. The horizontal pass keeps truncated bytes, the
    vertical one rounds and clamps."""
    kernel, cumulative = _kernel(sigma)
    size = len(kernel)
    img = np.asarray(src[:width * height * 4], dtype=U8).reshape(height, width, 4).astype(F32)
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        k0, k1, norm, half = _ranges(width, size, cumulative)
        s = np.zeros((height, width, 4), dtype=F32)
        xs = np.arange(width, dtype=I64)
        for k in range(size):
            on = (k0 <= k) & (k < k1)
            if not on.any():
                continue
            col = np.clip(xs - half + k, 0, max(width - 1, 0))
            term = img[:, col, :] * kernel[k]
            s = np.where(on[None, :, None], s + term, s)
        rows = (_truncI64(s / norm[None, :, None]) & 0xff).astype(F32)
        k0, k1, norm, half = _ranges(height, size, cumulative)
        s = np.zeros((height, width, 4), dtype=F32)
        ys = np.arange(height, dtype=I64)
        for k in range(size):
            on = (k0 <= k) & (k < k1)
            if not on.any():
                continue
            row = np.clip(ys - half + k, 0, max(height - 1, 0))
            term = kernel[k] * rows[row, :, :]
            s = np.where(on[:, None, None], s + term, s)
        v = s / norm[:, None, None] + F32(0.5)
    out = np.clip(_truncI64(v), 0, 255).astype(U8)
    return bytearray(out.tobytes())


def _clampSample(img, width, height, fx, fy):
    """Image_InterpolatedSample with clamped texels (SampleWrap::Clamp) at arrays fx, fy:
    (n, 4) float32 RGBA in 0..1."""
    fx = np.where(fx <= 0, F32(0), fx).astype(F32)
    fy = np.where(fy <= 0, F32(0), fy).astype(F32)
    fx = np.where(F32(1) <= fx, F32(1), fx)
    fy = np.where(F32(1) <= fy, F32(1), fy)
    px, py = F32(width) * fx, F32(height) * fy
    flx, fly = np.floor(px), np.floor(py)
    tx, ty = px - flx, py - fly
    ix, iy = flx.astype(I64), fly.astype(I64)

    def index(x, y):
        x = np.where(x < width, np.maximum(x, 0), width - 1)
        y = np.where(y < height, np.maximum(y, 0), height - 1)
        return (width * y + x) * 4

    def texel(i):
        return img[i[:, None] + np.arange(4)].astype(F32) / F32(255.0)

    t00 = texel(index(ix, iy))
    t10, t01, t11 = texel(index(ix + 1, iy)), texel(index(ix, iy + 1)), texel(index(ix + 1, iy + 1))
    sx, sy = (F32(1) - tx)[:, None], (F32(1) - ty)[:, None]
    tx, ty = tx[:, None], ty[:, None]
    v = (sx * t00 + t10 * tx) * sy + (sx * t01 + t11 * tx) * ty
    v = np.where(F32(1) <= v, F32(1), v)
    exact = ((px == flx) & (py == fly))[:, None]
    return np.where(exact, t00, v).astype(F32)


def _normalize3(x, y, z):
    """180071cb0 on arrays: the normalized vector and its length."""
    length = np.sqrt(x * x + y * y + z * z)
    with np.errstate(divide='ignore'):
        s = np.where(length != 0, F32(1) / np.where(length != 0, length, F32(1)), F32(1))
    nz = length != 0
    return np.where(nz, x * s, x), np.where(nz, y * s, y), np.where(nz, z * s, z), length


def _planeNormal(p0, a, b):
    """1800752b0: normal of the plane through p0, a, b (normalized)."""
    u = [p0[i] - a[i] for i in range(3)]
    w = [b[i] - a[i] for i in range(3)]
    n = (u[2] * w[1] - u[1] * w[2], u[0] * w[2] - w[0] * u[2], w[0] * u[1] - u[0] * w[1])
    return _normalize3(*n)[:3]


def normalMapFromHeightMap(src, width, height, heightScale, texelScale, flags):
    """RGBA32 normal map from the average of the RGB channels; heightScale < 0 inverts,
    texelScale widens the sample offsets, flags & 0xf sets the number of sample rings
    (default 1, 4 samples each). None for an empty image."""
    if width < 1 or height < 1:
        return None
    img = np.asarray(src, dtype=U8)
    heightScale, texelScale = F32(heightScale), F32(texelScale)
    absScale = F32(abs(float(heightScale)))
    invert = heightScale < 0
    wf, hf = F32(width), F32(height)
    maxDim = hf if wf <= hf else wf
    iw, ih = F32(1) / wf, F32(1) / hf
    maxInv = ih if iw <= ih else iw
    dx = iw * F32(0.5) * texelScale
    dy = ih * F32(0.5) * texelScale
    offsets = [(-dx, -dy), (dx, -dy), (-dx, dy), (dx, dy)]
    weight = F32(0.25)
    samples = (flags & 0xf) * 4 if flags & 0xf else 4

    def sample(x, y):
        s = _clampSample(img, width, height, x, y)
        z = (s[:, 1] + s[:, 0] + s[:, 2]) / F32(3.0)
        z = np.where(F32(1) <= z, F32(1), z)
        if invert:
            z = F32(1) - z
        z = z * maxInv * maxDim
        return np.where(F32(1) <= z, F32(1), z).astype(F32)

    y, x = np.divmod(np.arange(width * height, dtype=I64), width)
    u = x.astype(F32) / wf
    v = y.astype(F32) / hf
    acc = [np.zeros(len(u), dtype=F32) for _ in range(3)]
    two = F32(2.0)
    for i in range(samples):
        e = i & 3
        ex, ey = offsets[e]
        if i < 4:
            z0, z1, z2 = sample(ex + u, ey + v), sample(ex * two + u, ey + v), sample(ex + u, ey * two + v)
        elif i < 8:
            z0, z1, z2 = sample(u, v), sample(ex + u, v), sample(u, ey + v)
        else:
            s = F32(i >> 2) + F32(1.0)
            s1 = s + F32(1.0)
            z0, z1, z2 = sample(ex * s + u, ey * s + v), sample(ex * s1 + u, ey * s + v), sample(ex * s + u, ey * s1 + v)
        p0 = ((ex + u) * wf, (ey + v) * hf, z0)
        p1 = ((ex * two + u) * wf, p0[1], z1)
        p2 = (p0[0], (ey * two + v) * hf, z2)
        n = _planeNormal(p0, p2, p1) if e in (1, 2) else _planeNormal(p0, p1, p2)
        n = _normalize3(*n)[:3]
        acc[0] = acc[0] + n[0] * weight
        acc[1] = acc[1] + n[1] * weight
        acc[2] = acc[2] + n[2] * weight * absScale
    ax, ay, az, length = _normalize3(*acc)
    bad = ~(F32(0) < length)
    ax, ay, az = np.where(bad, F32(0), ax), np.where(bad, F32(0), ay), np.where(bad, F32(1), az)
    out = np.empty((width * height, 4), dtype=U8)
    for c, a in enumerate((ax, ay, az)):
        val = (a + F32(1.0)) * F32(0.5) * F32(255.0)
        val = np.where(val <= F32(255.0), val, F32(255.0))
        out[:, c] = _truncI64(val) & 0xff
    out[:, 3] = 255
    return bytearray(out.tobytes())


def _asI32(x):
    """Rust's `as i32` from a float: truncation, saturating, NaN to 0."""
    x = float(x)
    if math.isnan(x):
        return 0
    if x >= 2.0 ** 31:
        return 2 ** 31 - 1
    if x < -2.0 ** 31:
        return -2 ** 31
    return int(x)


def _log2d(v):
    """Math_Log2 in double (ln v / ln 2): nan for negatives, -inf for 0."""
    v = float(v)
    if v < 0 or math.isnan(v):
        return math.nan
    if v == 0:
        return -math.inf
    return math.log(v) * (1.0 / math.log(2.0))


def prefilterRoughness(img, width, height, channel, scale, normals, normalsWidth, normalsHeight,
                       kind, flags):
    """rapi.imagePrefilterRoughness (the NoesisPython.dll wrapper 18005ea20): folds the
    variance of the normals under each texel (a float32 xyz normal map larger than the
    roughness map by a power of two) into roughness channel `channel` of the RGBA32 `img`.
    `kind` 1 converts through a Blinn-Phong exponent (Toksvig), otherwise a vMF lobe;
    `flags & 1` treats the channel as smoothness. Images of equal or smaller normal
    resolution come back unchanged. Sums keep the engine's tap order (row by row)."""
    size = max(width, 0) * max(height, 0) * 4
    out = np.zeros(size, dtype=U8)
    head = np.asarray(img[:size], dtype=U8)
    out[:len(head)] = head
    levelsN = _asI32(_log2d(normalsWidth) + 0.5)
    levels = _asI32(_log2d(width) + 0.5)
    if levels >= levelsN or width <= 0 or height <= 0:
        return bytearray(out.tobytes())
    shift = levelsN - levels
    n = 1 << shift
    channelScale = F32(scale) * _f32bits(0x3b808081)  # 1/255
    invCount = F32(1.0) / F32(n * n)
    eps = _f32bits(0x358637bd)
    nrm = np.asarray(normals, dtype=U8)
    usable = len(nrm) // 4 * 4
    flt = nrm[:usable].view("<f4")

    def normal(i, c):
        o = i * 3 + c  # float index; the engine reads 4 bytes at i * 12 + c * 4
        ok = (o >= 0) & ((o + 1) * 4 <= len(nrm))
        return np.where(ok, flt[np.clip(o, 0, max(len(flt) - 1, 0))] if len(flt) else F32(0), F32(0)).astype(F32)

    def clamp(v, top):
        v = np.where(v <= top, v, top)
        return np.where(-1 < v, v, 0)

    ys, xs = np.divmod(np.arange(width * height, dtype=I64), width)
    sx = np.zeros(len(xs), dtype=F32)
    sy = np.zeros(len(xs), dtype=F32)
    sz = np.zeros(len(xs), dtype=F32)
    for row in range(n):
        ny = clamp((ys << shift) + row, normalsHeight - 1)
        base = ny * normalsWidth
        for col in range(n):
            nx = clamp((xs << shift) + col, normalsWidth - 1)
            i = base + nx
            sx += normal(i, 0)
            sy += normal(i, 1)
            sz += normal(i, 2)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        ay = sy * invCount
        az = sz * invCount
        length = np.sqrt(ay * ay + sx * invCount * sx * invCount + az * az)
        o = (ys * width + xs) * 4 + channel
        keep = (o >= 0) & (o < len(out))
        o, length = o[keep], length[keep]
        r = out[o].astype(F32) * channelScale
        if flags & 1:
            r = F32(1.0) - r
        if kind == 1:
            power = F32(2.0) / (r * r) - F32(2.0)
            t = (F32(1.0) - power) * length + power
            t = np.where(eps <= t, t, eps)
            v = F32(2.0) / ((length / t) * power + F32(2.0))
        else:
            d = F32(1.0) - length * length
            d = np.where(eps <= d, d, eps)
            kappa = np.where(length < F32(1.0), (length * F32(3.0) - length * length * length) / d,
                             F32(10000.0)).astype(F32)
            k2 = kappa * F32(2.0)
            v = F32(1.0) / np.where(eps <= k2, k2, eps) + r * r
        res = np.sqrt(v.astype(F32))
        if flags & 1:
            res = F32(1.0) - res
        res = np.where(res <= F32(1.0), np.where(res < F32(0.0), F32(0.0), res), F32(1.0)).astype(F32)
        out[o] = (_truncI64(res * F32(255.0)) & 0xFF).astype(U8)
    return bytearray(out.tobytes())
