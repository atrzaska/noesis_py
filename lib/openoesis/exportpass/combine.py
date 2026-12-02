"""-combinemeshes (18010bea0, 180123aa0 line 1239): openoesis/meshsplit.py."""
from openoesis import meshsplit

OPTIONS = {"-combinemeshes": False}
NOTES = {"-combinemeshes": "on export; merged meshes lose lightmap uvs, extra uv sets and morphs, as in Noesis"}


def apply(ctx):
    for mdl in ctx.models:
        meshsplit.combineModel(mdl, ctx.opts, ctx.log)
