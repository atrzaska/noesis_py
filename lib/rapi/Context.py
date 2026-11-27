import inc_noesis
import noesis

# NoeMesh attributes filled from the bound buffers. Context.commit keeps the buffers (numpy
# arrays from rapi.unpackBuffer) in ARRAYS and NoeMesh.__getattr__ turns one into the usual
# list of tuples (a tuple for indices) the first time it is read; the viewer reads the arrays
# directly. inc_noesis.py itself is not changed: the hook is installed on the class from here.
ARRAYS = "_rapiArrays"
LAZY = ("indices", "positions", "normals", "uvs", "lmUVs", "weights", "colors", "boneIndexBuffer")


def toPython(name, value):
    if not hasattr(value, "tolist"):
        return value
    if name == "indices":
        return tuple(value.tolist())
    return [tuple(row) for row in value.tolist()]


def _noeMeshGetattr(self, name):
    arrays = self.__dict__.get(ARRAYS)
    if arrays is None or name not in arrays:
        raise AttributeError("'NoeMesh' object has no attribute '%s'" % name)
    value = toPython(name, arrays[name])
    self.__dict__[name] = value
    return value


def installHook():
    # at first commit rather than import time: inc_noesis imports rapi before defining NoeMesh
    if getattr(inc_noesis.NoeMesh, "__getattr__", None) is not _noeMeshGetattr:
        inc_noesis.NoeMesh.__getattr__ = _noeMeshGetattr


def meshArray(mesh, name):
    """A mesh attribute as a numpy array (None when empty), without building Python lists for
    values that are still lazy."""
    import numpy as np
    value = mesh.__dict__[name] if name in mesh.__dict__ else mesh.__dict__.get(ARRAYS, {}).get(name)
    if value is None or not len(value):
        return None
    return np.asarray(value)

STRIP_RESTART = (0xFFFF, 0xFFFFFFFF)


def triangulate(indices, shape):
    """Index buffer -> (n, 3) triangle list. Strips restart on 0xFFFF / 0xFFFFFFFF."""
    import numpy as np
    if shape in (noesis.RPGEO_TRIANGLE_STRIP, noesis.RPGEO_TRIANGLE_STRIP_FLIPPED):
        tris, strip = [], []
        flip = 1 if shape == noesis.RPGEO_TRIANGLE_STRIP_FLIPPED else 0
        for v in list(indices) + [0xFFFF]:
            if v in STRIP_RESTART:
                for i in range(len(strip) - 2):
                    a, b, c = strip[i], strip[i + 1], strip[i + 2]
                    if a == b or b == c or a == c:
                        continue
                    tris.append((a, b, c) if (i + flip) % 2 == 0 else (b, a, c))
                strip = []
            else:
                strip.append(v)
        return np.array(tris, dtype=np.uint32).reshape(-1, 3)
    if shape == noesis.RPGEO_TRIANGLE_FAN:
        idx = list(indices)
        return np.array([(idx[0], idx[i], idx[i + 1]) for i in range(1, len(idx) - 1)],
                        dtype=np.uint32).reshape(-1, 3)
    idx = np.array(indices, dtype=np.uint32)
    return idx[:len(idx) - len(idx) % 3].reshape(-1, 3)


class Context:
    def __init__(self):
        self.meshes = []
        self.material = None
        self.name = None
        self.lightMap = None
        self.boneMap = []
        self.uvScaleBias = None  # stored on the meshes, not applied yet
        self.transform = None  # (3x3 rotation/scale, translation) numpy arrays
        self.transformed = {}  # (buffer id, kind) -> transformed copy, for the current transform
        self.imm = None  # immediate-mode state (rapi/rpgimm.py)
        # the engine's string tables (rpgSetMaterial/rpgSetLightmap share one, rpgSetName has its
        # own; case-insensitive, first spelling kept): rpgOptimize sorts meshes in their order
        self.materialTable = []
        self.nameTable = []
        self.clearBuffers()

    @staticmethod
    def register(table, name):
        if name is not None and not any(t.lower() == name.lower() for t in table):
            table.append(name)

    @staticmethod
    def tableIndex(table, name):
        if name is None:
            return -1
        return next((i for i, t in enumerate(table) if t.lower() == name.lower()), -1)

    def commit(self, faceBuffer, type, numIdx, shape, usePlotMap):
        self.commitArrays({
            "positions": self.vertexBuffer,
            "normals": self.normalBuffer,
            "uvs": self.uvBuffer,
            "lmUVs": self.uv2Buffer,
            "weights": self.boneWeightBuffer,
            "colors": self.colorBuffer,  # raw values, like positions/normals (setColors wants NoeVec4)
            "boneIndexBuffer": self.boneIndexBuffer,
        }, faceBuffer, type, numIdx, shape, usePlotMap)

    def commitArrays(self, buffers, faceBuffer, type, numIdx, shape, usePlotMap):
        """Commit vertex arrays (rpgCommitTriangles' bound buffers, or immediate mode's) with an
        index buffer as one mesh with the context's state."""
        installHook()
        mesh = inc_noesis.NoeMesh([], [])
        for name in LAZY:
            mesh.__dict__.pop(name, None)
        arrays = dict((name, buffers.get(name, [])) for name in LAZY if name != "indices")
        arrays["indices"] = faceBuffer
        arrays["positions"] = self.transformedBuffer(arrays["positions"], "points")
        arrays["normals"] = self.transformedBuffer(arrays["normals"], "normals")
        mesh.__dict__[ARRAYS] = arrays
        mesh.setName(self.name)
        mesh.setMaterial(self.material)
        mesh.setLightmap(self.lightMap)
        mesh.setBoneMap(self.boneMap)
        mesh.uvScaleBias = self.uvScaleBias
        mesh.type = type
        mesh.numIdx = numIdx
        mesh.shape = shape
        mesh.usePlotMap = usePlotMap
        self.meshes.append(mesh)

    def setTransform(self, transform):
        import numpy as np
        self.transformed = {}
        if transform is None:
            self.transform = None
            return
        m = np.array([[float(transform[r][c]) for c in range(3)] for r in range(4)])
        self.transform = (m[:3], m[3])

    def transformedBuffer(self, buffer, kind):
        """A bound position/normal buffer with the current transform applied (row vectors,
        like NoeMat43.transformPoint / transformNormal)."""
        import numpy as np
        if self.transform is None or not hasattr(buffer, "shape") or not len(buffer):
            return buffer
        key = (id(buffer), kind)
        if key not in self.transformed:
            rotation, translation = self.transform
            v = buffer.astype(np.float64) @ rotation
            if kind == "points":
                v += translation
            else:
                length = np.linalg.norm(v, axis=1, keepdims=True)
                v = np.divide(v, length, out=np.zeros_like(v), where=length > 0)
            self.transformed[key] = (buffer, v.astype(buffer.dtype if buffer.dtype.kind == "f" else np.float32))
        return self.transformed[key][1]

    def clearBuffers(self):
        self.vertexBuffer = []
        self.normalBuffer = []
        self.uvBuffer = []
        self.uv2Buffer = []
        self.colorBuffer = []
        self.boneWeightBuffer = []
        self.boneIndexBuffer = []
