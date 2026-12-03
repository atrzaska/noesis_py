# Noesis-Py

Noesis implementation that works on Linux and MacOS. Goal of this project is to provide a working open source implementation of noesis software which provides ability to load plugins written for original noesis. That said, plugins written once for noesis should work with this project without any changes. API should be consistent with official noesis implementation.

http://richwhitehouse.com/index.php?content=inc_projects.php&showproject=91

Noesis is a tool for previewing and converting between hundreds of model, image, and animation formats. It utilizes a robust plugin system, with support for native extension modules and Python scripts. The plugin/script API features hundreds of functions and interfaces which assist in developing new formats, tools, and visualization aids. Noesis also features processing, conversion, and visualization options for many different types of volume data, including medical imaging formats such as Analyze 7.5, NifTI-1, and DICOM.

![A PMX model dancing to a VMD motion](/screenshots/miku_dance.jpg?raw=true)
A PMX model (Tda式初音ミクV4X) with a VMD dance through the `fmt_MikuMikuDance_pmx.py` plugin,
per-pixel lighting with normal and specular maps, shadows on (key 2); rendered offscreen (the
camera turned a little from the default front view) like:

    noesis model.pmx -pmxvmd dance.vmd --frame 900 --shadows --screenshot shot.png

![CesiumMan, a skinned glTF walk cycle](/screenshots/cesium.jpg?raw=true)
A glTF model (CesiumMan, from Khronos' glTF sample models, by Cesium, CC BY 4.0) mid-walk: the
glTF plugin's skeleton and animation, skinned on the GPU; rendered offscreen (the camera turned
a little from the default front view) like:

    noesis CesiumMan.glb --frame 12 --shadows --background 0.12,0.13,0.15 --screenshot shot.png

# Dependencies

- cpython3
- pip3
- a GPU with Metal, Vulkan or Direct3D 12 for the preview (wgpu)

`bin/setup` installs the Python packages (requirements.txt) into `pip/`: numpy, wgpu,
rendercanvas and glfw (the preview). Image files (PNG, JPEG, BMP, TGA, GIF, DDS) are decoded and
the preview's text is rendered in Python and numpy, with the fonts bundled in `lib/fonts`.

# Installation

    git clone ...
    cd noesis_py
    bin/setup

`bin/noesis` and `bin/test` find `pip/` themselves and run from any directory; add `bin/` to
`PATH` to type just `noesis`, as below.

# Usage

    noesis ~/Desktop/model.fbx
    noesis model1.fbx model2.fbx
    noesis model.pmx -pmxvmd motion.vmd    # plugin options (noesis.addOption)
    noesis model.pmx -o model.mqo          # convert with the writer for the output extension
    noesis --plugins ~/my_plugins model.bin  # extra plugin folder (repeatable), searched first
    noesis --help                          # usage, every Noesis option by topic (unimplemented ones marked) and the plugins' options
    noesis model.pmx -pmxvmd m.vmd --frame 600   # start paused at animation frame 600
    noesis model.stl -smoothnorm 0.1       # Noesis' -smoothnorm: smooth vertex normals (0.1 unit tolerance)
    noesis model.stl -rotate 90 0 0 -o out.stl   # Noesis' export pass: -scale, -rotate, -posoffset, -flipax, -flipuv, -recenter, ...
    test                                   # run the API tests (pytest; bin/test)

List of models loaded depends on available plugins. Plugins are searched in the `--plugins`
folders, then `lib/noesis_plugins/` (your own, gitignored), then the bundled `lib/plugins/`;
an earlier folder's plugin wins when two have the same module name.

# Bundled formats

`lib/plugins/` holds the bundled plugins: model formats (PMX/PMD, Metasequoia, NIF, Quake 2
BSP, ...) and, ported from openoesis:

- **DDS** (`fmt_dds.py`, Noesis' DDS Image): every block-compressed format (BC1-BC7 with BC6H
  and signed BC4/BC5), DX10 uncompressed and float formats, DX9 float FourCCs and masked
  formats, mips and cube maps; writing keeps a texture's own format and HDR data.

- **STL** (`fmt_stl.py`, Noesis' Standard Tessellation Language Model): ASCII and binary
  reading, binary writing. The preview shows the Z-up model upright (`setAngOfs`).
- **3MF** (`fmt_3mf.py`, 3D Manufacturing Format; not in Noesis): reading and writing, with
  base materials, vertex colours and textures. `-3mfmm` converts to millimetres on reading,
  `-3mfunit <unit>` names the unit written.
- **glTF** (`fmt_gltf.py` + `_gltf_write.py`, Noesis' glTF Model / glTF Binary Model):
  `.gltf` and `.glb` reading (scene nodes as bones, skins, materials and embedded or external
  textures, animations, morph targets with `-gltfmorphs`, sparse accessors) and writing (Noesis'
  `.gltf` layout with `<name>0.bin` and PNG textures; `.glb` with the images embedded, an
  openoesis extension). Materials keep every NoeMaterial attribute in the `OPENOESIS_material`
  extension (`-gltfnoopenoesis`: Noesis' plain output). Options: `-gltfscene`, `-gltfanimrate`,
  `-gltfmeshgroup`, `-gltfkeepbind`, `-gltfnoared`, ... (`noesis --help` lists them).

    noesis model.3mf                       # view
    noesis model.pmx -o model.3mf          # convert
    noesis model.3mf -o model.stl
    noesis model.glb -o model.gltf

Image files without a plugin (PNG, JPEG, BMP, TGA, GIF) are read by `lib/util/imagecodecs`,
ports of openoesis' readers (the same pixels), and written as PNG, TGA or BMP (PNG with the
engine's encoder).

# Plugin API

The whole official API of NoesisPython.dll exists: the 267 `noesis` and 318 `rapi` functions,
the `inc_noesis` classes and the constants, ported from openoesis (which matches the decompiled
engine; results and error messages are the same, see openoesis' `docs/differences.md`). As in
openoesis:

- 11 functions are left out on purpose and raise `RuntimeError("... is not implemented in
  noesis_py (reason)")`: `rapi.imageTileAMDR600`, `imageUntileAMDR600`, `imageTileAMDRDNA`,
  `imageUntileAMDRDNA`, `imageCalculateAMDRDNAMipInfo` (AMD's AddrLib), `imageJaguarDecodeBPEG`,
  `imageJaguarGetBPEGSize` (an embedded Jaguar emulator), `imageEncodeETC`, `imageEncodeASTC`
  (the embedded etcpack / astcenc encoders), `imageTransformTangentSpaceNormals` (a software
  UV-space rasterizer) and `noesis.jaguarM68KDisassemble` (the Musashi disassembler).
  `imageEncodeDXT` encodes BC1-BC5, not BC6H/BC7.
- Hardware: the serial ports (`noesis.com*`) work on macOS and Linux (termios); USB, desktop
  capture, the debugger and the VR menu have no backend and return Noesis' failure values
  (`usbOpenDevice` -1, `desktopCapStart` False, ...).

Everything is Python and numpy (no compiled extension): codecs, decompressors and rpgeo give the
same bytes as openoesis' Rust, more slowly (see Performance).

# Built-in options

Noesis' own command-line options that noesis_py applies, ported from openoesis.
[docs/options.md](docs/options.md) lists all 176 options of Noesis' help, with where Noesis applies
each and whether noesis_py does:

- the export pass (Noesis' model pass, only when converting with `-o`, never for the preview):
  `-scale`, `-rotate`, `-posoffset`, `-flipax`, `-flipuv`, `-flipuvidx`, `-flipuv1m`,
  `-recenter`, `-morphframe`, `-vertclr`, `-smoothnorm` (which also smooths the preview, unlike
  Noesis), `-renamebone`, `-brem`, `-brot`, `-bmoda`, `-bakeposescale`, `-bakeanimscale`,
  `-removeskelscale`, `-noanims`, `-nogeo`, `-noskel`, `-modelindex`, `-loadanim`,
  `-loadanimsingle`, `-loadanimscale`, `-animfilter`, `-maxverts`, `-maxtris`, `-maxbones`,
  `-maxvertweights`, `-combinemeshes`, `-edgewelder`, `-killdupfaces`, and on textures `-imgresz`,
  `-imgcrop`, `-imgcropio`, `-imgcroplr`, `-imgcroprect`, `-imgbicubic`, `-imgmcut`;
- texture export: `-notex`, `-notex_internal`, `-texexidx`, `-texexcnt`, `-texexsel`,
  `-exportprvtex`, `-fulltexpath`, `-forcedeppath`, `-imgoutex`;
- images and writers: `-paltransindex`, `-paltranscolor`, `-pngpal`, `-ddsnohdr`,
  `-ddsati2nonorm`;
- loading: `-rpgswaphand`, `-rpgsanweight`, `-nopreviewtex`;
- session: `-logfile`, `-nopause`.

    noesis model.stl -rotate 90 0 0 -o model.glb       # a Z-up STL as an upright glTF
    noesis model.pmx -maxbones 64 -killdupfaces -o out.glb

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

The viewer draws models the way Noesis' GL renderer does (ported from openoesis-gui, noesis_rs
`crates/openoesis-app`), each mesh by the path Noesis would take:

- **fixed-function lighting**: the engine's two point lights per model (on the Z axis through
  the model's bounds, `lightAxis` moves them) on the default GL material;
- **unlit** where Noesis draws unlit (`disableLighting`, `setBlendMode` materials, meshes
  without normals, vertex colours), and NMATFLAG_BASICBLEND's basic blend shader;
- **per-pixel lighting** (Noesis' PPL shader) for materials with a diffuse and a normal map (or
  NMATFLAG2_PREFERPPL): normal maps (the mesh's tangents, else the engine's tangent generator),
  specular maps and specular colour / power, environment cube maps, rim lighting, occlusion and
  opacity maps, KAJIYAKAY hair, BLENDEDNORMALS, gamma-correct lighting;
- **PBR** (Noesis' PBR shader) for those with NMATFLAG_PBR_* flags: metal / specular workflows,
  roughness from the specular or normal map, anisotropy, specular swizzle, and the environment
  map prefiltered (GGX, with mips), its irradiance and the BRDF integration map, made on the GPU.

Also the renderer's mesh order (blend modes last, `NMATFLAG_SORT01`, decals with polygon
offset), `setNextPass` passes, alpha test and lightmaps. Non-diffuse maps come from the model's
texList and the engine's texture auto-load (`autoLoadNonDiffuse`, on by default as in
openoesis). `rapi.setPreviewOption` options are read as the engine reads them (names
case-insensitive, values as `strtol`, reset before each file): `setAnimSpeed`, `setAngOfs`,
`drawAllModels`, `animateAllModels`, `noTextureLoad`, `setAnimPlay`, `setSkelToShow`,
`swapHandedness`, `lightAxis`, `autoLoadNonDiffuse`.

Not in Noesis (as in openoesis-gui; their defaults render as Noesis does): shadows from the
first light (key 2, off by default: a shadow map fitted to what the camera looks at, meshes
around the whole view cast none), material features switched off one by one, the views
(normals, shadow mask, lighting only, albedo only, clay) and the build-up steps (- / =).

Differences from Noesis:
- no material expressions, sprites (NMATFLAG_SPRITE_FACINGXY) or NMATFLAG_FORCESELFSORT
  sorting, and no "Force disable PBR" / data viewer settings (their
  defaults); the PBR environment prefiltering and BRDF map are openoesis' (Noesis' own were not
  ported);
- several files load into one scene; the camera takes the first file's `setAngOfs` /
  `swapHandedness`;
- morphs (NoeMesh.morphList) are not played.

The preview renders with wgpu (WebGPU: Metal, Vulkan or Direct3D 12) in a rendercanvas (glfw)
window, with openoesis-gui's shaders (`lib/shaders/preview.wgsl`, `pbr_env.wgsl`): 4x
multisampling, meshes skinned in the vertex shader, BC1-3 textures uploaded as they are where
the GPU has them. `--screenshot` renders offscreen without opening a window; its images match
openoesis-gui's `--screenshot` (exposure 1) to within a few pixels.

    noesis --screenshot out.png model.pmx       # render one frame, save it, quit
    noesis --background 0.2,0.2,0.2 model.pmx   # background colour (default black)
    noesis --exposure 1.5 model.pmx             # brightness multiplier (default 1)
    noesis --shadows model.pmx                  # start with shadows on

## Controls

The **?** in the preview's top-right corner lists them while the mouse is over it (as in
openoesis-gui, whose keys these follow where both have the feature).

As in openoesis-gui, a key's effect shows for two seconds in the preview's top-left corner
("exposure 1.00", "skeleton on", "view: normals", "frame 1988 / 11520" after a seek or a frame
step, "animation 2 / 5: name"), and the newest lines plugins and the viewer print
(`noesis.logOutput` / `logError`, "Loading ...", "Texture not found: ...") show in the
bottom-left corner for five seconds after they were written (errors in red; what was printed
while loading shows from the first frame on). Both still go to the console, and neither is in
screenshots. The window title is the file's name.

| Input | Action |
| --- | --- |
| left mouse drag | rotate around the surface in the middle of the view (as openoesis-gui; on background around the pivot) |
| right / middle mouse drag | pan |
| wheel | zoom |
| space | play / pause |
| left / right | seek 5 s back / forward |
| , / . | pause, step one frame back / forward |
| up / down | next / previous animation |
| r | bind pose |
| l | lighting |
| 1 | lighting: off / simple (fixed-function) / per-pixel (the default) |
| 2 | shadows (not in Noesis) |
| o | occlusion maps + lightmaps |
| 3, n | normal maps |
| 4 | specular + reflections |
| 5 | vertex colours |
| 6 | rim light |
| 7 | transparency |
| 8 | ambient light |
| 9 | gamma correction |
| 0 | view: final, normals, shadow mask, lighting only, albedo only, clay |
| - / = | build the shading up step by step (clay, unlit, simple, per-pixel, + normal maps, + specular, + rim, + shadows, + occlusion) |
| t | textures |
| w | wireframe |
| s | skeleton |
| v | face culling (off by default, as in Noesis; two-sided materials are never culled) |
| x | center model (fit the posed model in view at the current angles) |
| z | reset camera |
| ` | log lines on / off |
| f | fullscreen (f or esc to leave) |
| F2 | next model of a file with several |
| F5 | reload the files with the same options (camera and view kept) |
| m | draw all models |
| b | background colour |
| [ / ] / \\ | exposure down / up / reset |
| F12, Cmd/Ctrl+Shift+S | screenshot (`noesis-py-<time>.png` in the working directory, without the help icon and the overlays) |
| esc | leave fullscreen, else quit |

# Not implemented

- morph playback in the preview (meshes have their morph frames, writers export them)
- the tools menu (plugins' tools register, but there is no UI to run them)
- Noesis' other built-in options (decimation, index/strip ordering, toon shells, vertex bones,
  bone maps, ...; see [docs/options.md](docs/options.md)) and its native formats that have no
  Python plugin

# Performance

noesis_py is pure Python and numpy. Vertex data stays in numpy arrays (lists of NoeVec3 etc. are
built only when a plugin reads them), and image codecs work on whole blocks at once, but byte-
by-byte formats are slower than in Noesis or openoesis: the decompressors run at about 1-60 MB/s,
a 4096x4096 PNG decodes in about 1.2 s and a 2048x2048 JPEG in 0.4-1.3 s.

# Licence

`inc_noesis.py` rights belong to Rich Whitehouse.

`lib/plugins` plugin rights belong to original authors.

`lib/fonts` holds the fonts the preview's overlays use (egui's defaults, as openoesis-gui):
Ubuntu-Light (Ubuntu Font Licence 1.0, `lib/fonts/UFL.txt`) and Hack (MIT / Bitstream Vera
licence, `lib/fonts/Hack-Regular.txt`).

Rest of the code is MIT
