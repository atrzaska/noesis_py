"""-smoothnorm # (180123aa0 line 1329, "Generating smoothed normals."): openoesis/smoothnorm.py."""
from openoesis import smoothnorm

OPTIONS = dict(smoothnorm.OPTIONS)
NOTES = {"-smoothnorm": "on export, and the preview too (noesis_py; Noesis smooths only exports)"}


def apply(ctx):
    smoothnorm.apply(ctx.models, ctx.log)
