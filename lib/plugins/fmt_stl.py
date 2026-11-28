"""Standard Tessellation Language Model (.stl), as noesis_misc.dll reads and writes it.

Reading takes ASCII ("solid" at the start) or binary STL. Every triangle corner becomes its own
vertex (Noesis feeds them through rpgBegin(RPGEO_TRIANGLE)/rpgVertex3f), the file's normals
are ignored and flat normals are generated (rpgSmoothNormals with SMNRMPARM_FLAT). ASCII files
are tokenized like Noesis' Parse_GetNextToken; the mesh takes the name of the last
"solid <name>" (binary files: "stlmesh"), the material is "stlmaterial".

Unlike noesis_misc.dll's loader, the preview angle offset is set to "0 270 0" (setAngOfs): STL is
Z-up, and the preview then shows it upright, front (-Y) facing the camera; lightAxis "2" puts the
preview's two lights on Y, in front of and behind it as for a Y-up model (on the default Z they
would sit above and below it). The data is not changed.

Writing produces binary STL: the header "STL File created by Noesis", every triangle of every
mesh with its normal from Math_PlaneFromPoints (normalized again) and a zero attribute word.
"""
import re
import struct

import numpy as np

import noesis
import rapi

HEADER = b"STL File created by Noesis"
TRI_SIZE = 50
BIN_START = 84


def registerNoesisTypes():
    handle = noesis.register("Standard Tessellation Language Model", ".stl")
    noesis.setHandlerTypeCheck(handle, stlCheckType)
    noesis.setHandlerLoadModel(handle, stlLoadModel)
    noesis.setHandlerWriteModel(handle, stlWriteModel)
    return 1


def isAscii(data):
    return len(data) > 5 and bytes(data[:5]) == b"solid"


def stlCheckType(data):
    if isAscii(data):
        return 1
    if len(data) > BIN_START:
        count = struct.unpack_from("<i", data, 80)[0]
        if count > 0:
            size = (count * TRI_SIZE + BIN_START) & 0xFFFFFFFF  # the check is done in 32-bit ints
            if 0 < size < 0x80000000 and size <= len(data):
                return 1
    return 0


# Parse_GetNextToken with the defaults of Parse_InitParser: tokens are separated by space, tab,
# CR and LF; ';' starts a comment to the end of the line; "..." is one token; a '"' also ends an
# unquoted token (and is consumed); tokens are cut at 1023 characters; a '}' that does not close
# a '{' ends the input, and a '{' after a token opens a nested block (its tokens follow as usual).
_WS = re.compile(rb"[ \t\r\n]*")
_COMMENT = re.compile(rb";[^\r\n]*")
_QUOTED = re.compile(rb'"([^"]{0,1023})"?')
_PLAIN = re.compile(rb'([^ \t\r\n"]{1,1023})"?')


def tokens(text):
    """Yield (token, line) like Parse_GetNextToken; the line is the count of LFs before it."""
    pos, n, depth = 0, len(text), 0
    line, counted = 0, 0
    while True:
        while True:
            pos = _WS.match(text, pos).end()
            if pos < n and text[pos] == 0x3B:  # ';'
                pos = _COMMENT.match(text, pos).end()
                continue
            break
        if pos >= n:
            return
        if text[pos] == 0x7D:  # '}'
            if depth == 0:
                return
            depth -= 1
            pos += 1
            continue
        line += text.count(b"\n", counted, pos)
        counted = pos
        m = (_QUOTED if text[pos] == 0x22 else _PLAIN).match(text, pos)
        pos = m.end()
        token = m.group(1).decode("latin-1")
        after = _WS.match(text, pos).end()
        if after < n and text[after] == 0x7B:  # '{'
            depth += 1
            pos = after + 1
        yield token, line


_FLOAT = re.compile(r"[ \t\n\v\f\r]*([+-]?(?:\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|inf(?:inity)?|nan))",
                    re.IGNORECASE)


def atof(s):
    """C atof: the longest leading number, 0 when there is none."""
    m = _FLOAT.match(s)
    return float(m.group(1)) if m else 0.0


class _Tokens:
    """Parse_GetNextToken as the loader uses it: one token buffer that keeps its last text
    and line when the input runs out."""

    def __init__(self, text):
        self.it = tokens(text)
        self.text, self.line = "", 0

    def next(self):
        tok = next(self.it, None)
        if tok is None:
            return False
        self.text, self.line = tok
        return True


def _parseAscii(data):
    """Corner positions (float32 array) and the mesh name (None if unnamed) of an ASCII STL."""
    text = bytes(data)
    end = text.find(b"\0")  # the loader hands the parser a C string
    if end >= 0:
        text = text[:end]
    verts = []
    name = None
    tok = _Tokens(text)
    again = False
    while again or tok.next():
        again = False
        key = tok.text.lower()
        if key == "solid":
            line = tok.line
            tok.next()
            if tok.line == line:  # also when the input ended: the name is then "solid"
                name = tok.text
            else:
                again = True
        elif key == "facet":
            for _ in range(4):  # "normal" and its three values
                tok.next()
        elif key == "outer":
            tok.next()  # "loop"
        elif key == "vertex":
            for _ in range(3):
                tok.next()
                verts.append(atof(tok.text))
        elif key == "endsolid":
            tok.next()  # the solid's name, or whatever follows
        elif key not in ("endloop", "endfacet"):
            noesis.logOutput("WARNING: Unknown token '%s'!\n" % tok.text)
    return np.array(verts, dtype=np.float32).reshape(-1, 3), name


def _addTriangles(positions):
    """The corners as one triangle list. Noesis feeds them one by one between
    rpgBegin(RPGEO_TRIANGLE) and rpgEnd; with whole triangles, a position buffer committed
    without indices gives the same mesh much faster."""
    if len(positions) % 3:
        rapi.immBegin(noesis.RPGEO_TRIANGLE)
        for p in positions.tolist():
            rapi.immVertex3(p)
        rapi.immEnd()
    elif len(positions):
        rapi.rpgBindPositionBuffer(np.ascontiguousarray(positions, dtype="<f4").tobytes(), noesis.RPGEODATA_FLOAT, 12)
        rapi.rpgCommitTriangles(None, noesis.RPGEODATA_INT, len(positions), noesis.RPGEO_TRIANGLE, 1)
        rapi.rpgClearBufferBinds()


def stlLoadModel(data, mdlList):
    rapi.rpgCreateContext()
    if isAscii(data):
        rapi.rpgSetMaterial("stlmaterial")
        positions, name = _parseAscii(data)
        if name is not None:
            rapi.rpgSetName(name)
    else:
        rapi.rpgSetName("stlmesh")
        rapi.rpgSetMaterial("stlmaterial")
        count = max(0, struct.unpack_from("<i", data, 80)[0])
        raw = np.frombuffer(bytes(data[BIN_START:BIN_START + count * TRI_SIZE]), dtype=np.uint8)
        raw = raw[:len(raw) // TRI_SIZE * TRI_SIZE].reshape(-1, TRI_SIZE)
        positions = np.ascontiguousarray(raw[:, 12:48]).view("<f4").reshape(-1, 3)
    _addTriangles(positions)
    noesis.logOutput("Generating final model.\n")
    rapi.rpgFlatNormals()  # rpgSmoothNormals with SMNRMPARM_FLAT
    mdl = rapi.rpgConstructModel()
    if mdl is None:
        return 0
    mdlList.append(mdl)
    # openoesis: STL is Z-up (a printer's build plate), so the preview shows it upright with its
    # front (-Y) towards the camera; Noesis' loader sets no angle offset (its view looks down Z)
    rapi.setPreviewOption("setAngOfs", "0 270 0")
    # the lights in front and behind (Y: (2 + 2) % 3), not above and below (Z)
    rapi.setPreviewOption("lightAxis", "2")
    return 1


def _faceNormals(a, b, c):
    """Math_PlaneFromPoints(a, b, c) normals, normalized again with Math_VecNorm, in float32."""
    one = np.float32(1.0)
    x = (c[:, 1] - b[:, 1]) * (a[:, 2] - b[:, 2]) - (c[:, 2] - b[:, 2]) * (a[:, 1] - b[:, 1])
    y = (c[:, 2] - b[:, 2]) * (a[:, 0] - b[:, 0]) - (c[:, 0] - b[:, 0]) * (a[:, 2] - b[:, 2])
    z = (c[:, 0] - b[:, 0]) * (a[:, 1] - b[:, 1]) - (c[:, 1] - b[:, 1]) * (a[:, 0] - b[:, 0])
    for sumOrder in ((y, x, z), None):
        u, v, w = sumOrder or (x, y, z)
        length = np.sqrt(u * u + v * v + w * w)
        nz = length != 0
        inv = one / np.where(nz, length, one)
        x, y, z = np.where(nz, x * inv, x), np.where(nz, y * inv, y), np.where(nz, z * inv, z)
    return np.stack([x, y, z], axis=1).astype(np.float32)


def stlWriteModel(mdl, bs):
    from openoesis import plugin

    plugin.reportLosses(mdl, set())  # STL holds triangles only

    corners = []
    for mesh in mdl.meshes:
        a = plugin.meshArrays(mesh)
        pos, tri = a["positions"], a["triangles"]
        if pos is None or tri is None or len(tri) < 3:
            continue
        tri = np.asarray(tri, dtype=np.int64)[:len(tri) // 3 * 3]
        corners.append(np.asarray(pos, dtype=np.float32)[tri].reshape(-1, 3, 3))
    if not corners:
        noesis.logOutput("ERROR: No triangles to export!\n")
        return 0
    corners = np.concatenate(corners)
    count = len(corners)
    bs.writeBytes(HEADER.ljust(80, b"\0") + struct.pack("<i", count))
    noesis.logOutput("Exporting %i triangles.\n" % count)
    out = np.zeros(count, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    out["n"] = _faceNormals(corners[:, 0], corners[:, 1], corners[:, 2])
    out["v"] = corners
    bs.writeBytes(out.tobytes())
    return 1
