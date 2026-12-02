"""-killdupfaces (1800fb2f0, 180123aa0 line 1358): openoesis/meshclean.py."""
from openoesis import meshclean

OPTIONS = {"-killdupfaces": False}


def apply(ctx):
    meshclean.killDuplicateFaces(ctx.models, ctx.log)
