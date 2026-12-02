"""-edgewelder # (1801092c0, 180123aa0 line 1307): openoesis/meshclean.py."""
from openoesis import meshclean, smoothnorm

OPTIONS = {"-edgewelder": True}


def apply(ctx):
    meshclean.weld(ctx.models, smoothnorm.atof(ctx.opts.get("-edgewelder")), ctx.log)
