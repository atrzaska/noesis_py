"""rapi.mergeKeyFramedFloats (ported from openoesis, after NoesisPython.dll)."""
import sys

from rapi.bones import _f32, _isList, _log, _parseFloat


def _noesis():
    return sys.modules["noesis"]


def mergeKeyFramedFloats(tracks):
    """Lists of NoeKeyFramedValue holding floats, one per component -> tuple of
    NoeKeyFramedValue(time, tuple of all components), as NoesisPython does it (18006ab20).
    Each track's keys are sorted by time (CRT qsort); then, repeatedly, the track whose next
    key is earliest (the first on ties) emits that key: its own value is exact, every other
    track contributes its value at its cursor (the first key later than the last emitted
    time), linearly interpolated from the key before it, its first value before the second
    key and its last value from the second-to-last key on. Times and values are float32."""
    import inc_noesis

    if not _isList(tracks):
        _noesis().doException("Invalid list object")
    count = len(tracks)
    if count < 1:
        return ()
    keys = []
    for track in tracks:
        if not _isList(track):
            _log("WARNING: Non-list object in mergeKeyFramedFloats list.")
            keys.append([])
            continue
        parsed = []
        for key in track:
            time = _parseFloat(getattr(key, "time", None))
            if time is None:
                _log("WARNING: Key value with no time\n")
                continue
            value = _parseFloat(getattr(key, "value", None))
            if value is None:
                _log("WARNING: Key value with no float value\n")
                continue
            parsed.append((time, value))
        keys.append(_crtQSort(parsed, lambda a, b: -1 if a[0] < b[0] else (1 if b[0] < a[0] else 0)))
    if sum(len(k) for k in keys) < 1:
        return ()
    cursor = [0] * count

    def earliest():
        # 18006a9a0
        best, bestTime = -1, 0.0
        for t in range(count):
            c = cursor[t]
            if c < len(keys[t]) and (best == -1 or keys[t][c][0] < bestTime):
                best, bestTime = t, keys[t][c][0]
        return best

    out = []
    t = earliest()
    while t != -1:
        time = keys[t][cursor[t]][0]
        values = [0.0] * count
        values[t] = keys[t][cursor[t]][1]
        for k in range(1, count):
            r = (k + t) % count
            c, n = cursor[r], len(keys[r])
            if n < 1:
                v = 0.0
            elif c < n - 1:
                if c < 1:
                    v = keys[r][0][1]
                else:
                    (t0, a), (t1, b) = keys[r][c - 1], keys[r][c]
                    f = _f32(_f32(time - t0) / _f32(t1 - t0)) if t0 < t1 else 0.0
                    v = _f32(_f32(_f32(1.0 - f) * a) + _f32(b * f))  # Math_LinearLerp
            else:
                v = keys[r][n - 1][1]
            values[r] = v
        out.append(inc_noesis.NoeKeyFramedValue(time, tuple(values)))
        cursor[t] += 1
        for r in range(count):
            while cursor[r] < len(keys[r]) and not time < keys[r][cursor[r]][0]:
                cursor[r] += 1
        t = earliest()
    return tuple(out)


def _crtQSort(items, compare):
    """The MSVC CRT qsort (unstable; ties end up as it leaves them)."""
    a = list(items)
    if len(a) < 2:
        return a

    def shortsort(lo, hi):
        while hi > lo:
            mx = lo
            for p in range(lo + 1, hi + 1):
                if compare(a[p], a[mx]) > 0:
                    mx = p
            a[mx], a[hi] = a[hi], a[mx]
            hi -= 1

    stack = []
    lo, hi = 0, len(a) - 1
    while True:
        size = hi - lo + 1
        if size <= 8:
            shortsort(lo, hi)
        else:
            mid = lo + size // 2
            if compare(a[lo], a[mid]) > 0:
                a[lo], a[mid] = a[mid], a[lo]
            if compare(a[lo], a[hi]) > 0:
                a[lo], a[hi] = a[hi], a[lo]
            if compare(a[mid], a[hi]) > 0:
                a[mid], a[hi] = a[hi], a[mid]
            loguy, higuy = lo, hi
            while True:
                if mid > loguy:
                    loguy += 1
                    while loguy < mid and compare(a[loguy], a[mid]) <= 0:
                        loguy += 1
                if mid <= loguy:
                    loguy += 1
                    while loguy <= hi and compare(a[loguy], a[mid]) <= 0:
                        loguy += 1
                higuy -= 1
                while higuy > mid and compare(a[higuy], a[mid]) > 0:
                    higuy -= 1
                if higuy < loguy:
                    break
                a[loguy], a[higuy] = a[higuy], a[loguy]
                if mid == higuy:
                    mid = loguy
            higuy += 1
            if mid < higuy:
                higuy -= 1
                while higuy > mid and compare(a[higuy], a[mid]) == 0:
                    higuy -= 1
            if mid >= higuy:
                higuy -= 1
                while higuy > lo and compare(a[higuy], a[mid]) == 0:
                    higuy -= 1
            if higuy - lo >= hi - loguy:
                if lo < higuy:
                    stack.append((lo, higuy))
                if loguy < hi:
                    lo = loguy
                    continue
            else:
                if loguy < hi:
                    stack.append((loguy, hi))
                if lo < higuy:
                    hi = higuy
                    continue
        if not stack:
            return a
        lo, hi = stack.pop()

