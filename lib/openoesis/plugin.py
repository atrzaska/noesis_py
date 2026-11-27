"""openoesis' extension API for format plugins (the subset noesis_py has).

A plugin should use the official API wherever it has an equivalent and this module only for
the rest; a plugin importing it does not load in real Noesis. See openoesis'
python/openoesis/plugin.py for the full API.

- Mesh data: meshArrays(mesh), numpy arrays of a NoeMesh's vertex data.
- Keyframes: setKeyArrays(kb, rotation=(times, quats), translation=..., scale=...) and
  keyArrays(kb, "rotation"|"translation"|"scale") -> (times, values) or None.
- Materials: defaultMaterial(name), the NoeMaterial Noesis makes for a default engine material.
- Animation: Skeleton, KeyFramedAnim, FrameMatAnim, which sample a model's animations into
  bone matrices per frame.
- Material sidecar: materialSidecar(matList, texList) -> dict, applyMaterialSidecar(dict,
  matList, texList); MaterialEncoder/MaterialDecoder.
- Export report: reportLosses(mdl, kept), reportUnrepresented(feature, count=1,
  unit="materials"); the export prints one summary line.
- leftHandedPreference(): Noesis_GetLeftHandedPreference (setPreviewOption("swapHandedness")).
Not here (openoesis-only): the native codecs (pngDecode, fbxParse, ...), getTextureBeingWritten,
ddsAti2NoNormalize, pngTransIndex.
"""
from openoesis.anim import FrameMatAnim, KeyFramedAnim, Skeleton
from openoesis.model import engineMaterial as defaultMaterial
from openoesis.model import keyArrays, meshArrays, setKeyArrays
from openoesis.sidecar import MaterialDecoder, MaterialEncoder, applyMaterialSidecar, materialSidecar

__all__ = ["meshArrays", "setKeyArrays", "keyArrays", "defaultMaterial", "Skeleton", "KeyFramedAnim", "FrameMatAnim",
           "MaterialEncoder", "MaterialDecoder", "materialSidecar", "applyMaterialSidecar", "reportUnrepresented",
           "reportLosses", "leftHandedPreference"]


def reportUnrepresented(feature, count=1, unit="materials"):
    """A writer's note that the format can't hold `feature` of the model being exported, for
    `count` `unit` (materials, meshes, ...); the export prints one line summing them up."""
    from openoesis import exportreport

    exportreport.report(feature, count, unit)


def reportLosses(mdl, kept):
    """Reports every feature of `mdl` (materials, meshes, skeleton, animations) the writer
    doesn't keep: `kept` names those it does (openoesis/exportreport.py has the keys)."""
    from openoesis import exportreport

    exportreport.reportLosses(mdl, kept)


def leftHandedPreference():
    """Noesis_GetLeftHandedPreference: setPreviewOption("swapHandedness") (noesis_py has no
    preferences dialog)."""
    import rapi

    for name, value in rapi.this.previewOptions.items():
        if name.lower() == "swaphandedness":
            try:
                return int(str(value).strip() or "0") != 0
            except ValueError:
                return False
    return False
