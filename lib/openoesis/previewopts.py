"""Noesis' built-in command-line options the preview reads (as openoesis'
python/openoesis/previewopts.py OPTIONS; the setPreviewOption state itself is
lib/NoesisPreviewOptions.py, noesis_py's port of the rest of that module).

-nopreviewtex ("disabled preview texture loading", 0xe80): the preview's texture set-up
(noesis.dll 1801217a0) ORs it with setPreviewOption("noTextureLoad") for 1801203b0's "don't
load" argument, so the viewer reads no textures from disk (NoesisPreviewOptions.noPreviewTex,
PreviewOptions.noTextureLoad; NoesisLoader.autoLoad). A model's own texList textures still show.
"""
from NoesisPreviewOptions import strtol  # noqa: F401  (the engine's strtol, for the option modules)

OPTIONS = {"-nopreviewtex": False}
NOTES = {"-nopreviewtex": "preview: no textures loaded from disk"}
