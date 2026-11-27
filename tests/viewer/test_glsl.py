"""The shader sources (lib/NoesisGLSL.py): one per path and feature mask."""
import NoesisGLSL as glsl
import NoesisShading as sh


def test_sources_carry_the_path_and_mask():
    v, f = glsl.sources(sh.PATH_PBR, 0x2000000102)
    for src in (v, f):
        assert src.startswith("#version 120\n#extension GL_ARB_shader_texture_lod")
        assert "#define PATH 3\n" in src and "#define MASK_LO 0x102\n" in src and "#define MASK_HI 0x20\n" in src
    v, f = glsl.sources(sh.PATH_PPL, 0)
    assert "texture_lod" not in f and "#define PATH 2\n" in f


def test_variants():
    # only the shaders depend on the mask
    assert glsl.variantKey(sh.PATH_FIXED, 0x1000000) == (sh.PATH_FIXED, 0)
    assert glsl.variantKey(sh.PATH_PPL, 0x1000000) == (sh.PATH_PPL, 0x1000000)
