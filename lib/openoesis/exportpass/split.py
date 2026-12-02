"""-maxvertweights # (18010bc00), -maxbones # (180111740), -maxverts # / -maxtris # (180111530):
180123aa0 lines 1236-1238, in that order; openoesis/meshsplit.py."""
from openoesis import meshsplit

OPTIONS = {"-maxbones": True, "-maxvertweights": True, "-maxverts": True, "-maxtris": True}
NOTES = {
    "-maxbones": "on export; also merges the model's meshes up to the limit, as Noesis does",
    "-maxverts": "on export; indices are not 16-bit as in the engine (no 65536 limit)",
}


def apply(ctx):
    for mdl in ctx.models:
        meshsplit.splitModel(mdl, ctx.opts, ctx.log)
