# Noesis-Py

Noesis implementation that works on Linux and MacOS. Goal of this project is to provide a working open source implementation of noesis software which provides ability to load plugins written for original noesis. That said, plugins written once for noesis should work with this project without any changes. API should be consistent with official noesis implementation.

http://richwhitehouse.com/index.php?content=inc_projects.php&showproject=91

Noesis is a tool for previewing and converting between hundreds of model, image, and animation formats. It utilizes a robust plugin system, with support for native extension modules and Python scripts. The plugin/script API features hundreds of functions and interfaces which assist in developing new formats, tools, and visualization aids. Noesis also features processing, conversion, and visualization options for many different types of volume data, including medical imaging formats such as Analyze 7.5, NifTI-1, and DICOM.

![Screenshot](/screenshots/screenshot.png?raw=true)
On a screenshot you can see a PMX model loaded with `fmt_MikuMikuDance_pmx.py` noesis plugin.

# Dependencies

- cpython3
- pip3
- direnv

# Installation

    git clone ...
    cd noesis_py
    direnv allow
    setup

# Usage

    noesis ~/Desktop/model.fbx
    noesis model1.fbx model2.fbx
    noesis model.pmx -pmxvmd motion.vmd    # plugin options (noesis.addOption)
    noesis model.pmx -o model.mqo          # convert with the writer for the output extension
    DEBUG=true noesis model.fbx
    test                                   # run the API tests (pytest)

List of models loaded depends on available plugins.

# Bundled formats

`lib/plugins/` holds the bundled plugins: model formats (PMX/PMD, Metasequoia, NIF, Quake 2
BSP, ...) and, ported from openoesis:

- **STL** (`fmt_stl.py`, Noesis' Standard Tessellation Language Model): ASCII and binary
  reading, binary writing. The preview shows the Z-up model upright (`setAngOfs`).
- **3MF** (`fmt_3mf.py`, 3D Manufacturing Format; not in Noesis): reading and writing, with
  base materials, vertex colours and textures. `-3mfmm` converts to millimetres on reading,
  `-3mfunit <unit>` names the unit written.

    noesis model.3mf                       # view
    noesis model.pmx -o model.3mf          # convert
    noesis model.3mf -o model.stl

# Model building (rpgeo)

`rapi.rpg*` / `imm*` build models as Noesis does (ported from openoesis, which matches the
engine): the vertex pool and commit (plot map, strip enders, every primitive type triangulated
as the engine, rpgDataToFloat conversions, weights and bone maps, transforms and scale/bias),
rpgSetOption (big endian, backward winding, swap handedness, fix windings, tangent options,
two-sided preview, relative morphs, no index limit), morph frames, tangents, uv sets, user data,
rpgSmoothNormals/FlatNormals/SmoothTangents/UnifyBinormals/CreatePlaneSpaceUVs/Optimize,
rpgSkinPreconstructedVertsToBones, rpgConstructModel(AndSort) and createTriStrip. Meshes keep
numpy arrays; the NoeVec3/NoeVertWeight/... lists are built when a plugin reads them.

# Preview

The viewer draws models the way Noesis' GL renderer does with its fixed-function path: the
engine's two point lights per model (on the Z axis through the model's bounds, `lightAxis`
moves them), the default GL material, unlit meshes where Noesis draws them unlit
(`disableLighting`, `setBlendMode` materials, meshes without normals, vertex colours), the
renderer's mesh order (blend modes last, `NMATFLAG_SORT01`, decals with polygon offset),
`setNextPass` passes, alpha test and lightmaps. `rapi.setPreviewOption` options are read as the
engine reads them (names case-insensitive, values as `strtol`, reset before each file):
`setAnimSpeed`, `setAngOfs`, `drawAllModels`, `animateAllModels`, `noTextureLoad`,
`setAnimPlay`, `setSkelToShow`, `swapHandedness`, `lightAxis`, `autoLoadNonDiffuse`.

Differences from Noesis:
- no per-pixel lighting / PBR shaders, normal or specular maps, environment maps or material
  expressions (the fixed-function path only); `autoLoadNonDiffuse` is on by default (as in
  openoesis), but non-diffuse maps are not drawn, so only diffuse textures are loaded;
- several files load into one scene; the camera takes the first file's `setAngOfs` /
  `swapHandedness`;
- morphs (NoeMesh.morphList) are not played.

    noesis --screenshot out.png model.pmx       # render one frame, save it, quit
    noesis --background 0.2,0.2,0.2 model.pmx   # background colour (default black)
    noesis --exposure 1.5 model.pmx             # brightness multiplier (default 1)

## Controls

The **?** in the preview's top-right corner lists them while the mouse is over it (as in
openoesis-gui, whose keys these follow where both have the feature).

| Input | Action |
| --- | --- |
| left mouse drag | rotate |
| right / middle mouse drag | pan |
| wheel | zoom |
| space | play / pause |
| left / right | seek 5 s back / forward |
| , / . | pause, step one frame back / forward |
| up / down, n / p | next / previous animation |
| r | bind pose |
| l | lighting |
| t | textures |
| w | wireframe |
| s | skeleton |
| v | face culling (off by default, as in Noesis; two-sided materials are never culled) |
| x | center model (fit the posed model in view at the current angles) |
| z | reset camera |
| F2 | next model of a file with several |
| m | draw all models |
| b | background colour |
| [ / ] / \\ | exposure down / up / reset |
| F12, Cmd/Ctrl+Shift+S | screenshot (`noesis-py-<time>.png` in the working directory, without the help icon) |
| esc | quit |

# Work In Progress

This project is a work in progress. At the moment it only allows basic viewing of noesis supported models.

There are currently many methods that are not implemented yet.

To view a list of not implemented methods please run (`ag` program is required):

    ag logNotImplementedMethod
    ag "\*args"
    

# Not implemented features

- morph playback in the preview (meshes have their morph frames)
- noesis tools menu (tools register, but there is no UI to run them)
- full pvr support


# Configuration

Supported environement variables that can be manipulated

    DEBUG=true # turns on debug logging, default false
    SCALE=2 # scale of the window by 2, default 1

# Problems

This implementation of noesis library is pure python only.
Loading of the models is currently very slow due to fact that each buffer value needs to be unpacked and converted to noesis classes.

# Licence

`inc_noesis.py` rights belong to Rich Whitehouse.

`lib/plugins` plugin rights belong to original authors.

Rest of the code is MIT
