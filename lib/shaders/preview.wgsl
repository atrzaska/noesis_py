// From openoesis (noesis_rs, crates/openoesis-app/src/preview.wgsl, branch main), openoesis-gui's
// preview shaders; lib/NoesisRenderer.py draws with them as render.rs / pbr_env.rs do.
// Keep in step with openoesis rather than changing it here.

// Model preview, drawn the way Noesis' GL renderer (noegl_opengl.dll) draws a mesh. Each mesh
// takes one of its paths (chosen on the CPU, render.rs `mesh_shading`):
//  - PATH_FIXED: GL fixed-function lighting, per vertex: the default GL material (ambient 0.2,
//    diffuse 0.8, no specular) under the model's two lights, whose ambient and diffuse colours
//    the renderer multiplies by the material's diffuse colour; times the texture (GL_MODULATE).
//  - PATH_UNLIT: the material's diffuse colour (or the vertex colours) times the texture.
//  - PATH_PPL: the per-pixel lighting shader (the fragment program generated from the
//    renderer's first token table, "#version 120" with mBnrf), ported below as fs_ppl.
//  - PATH_PBR: the PBR shader (the "#version 130" fragment program), ported as fs_pbr.
// Noesis builds its shaders from tokens, each kept or dropped by bits of a 64-bit feature mask;
// the mask is computed the same way here (render.rs) and tested at run time (`on`/`off`).

struct Globals {
    view_proj: mat4x4<f32>,
    // world-space camera position (mViewpos)
    eye: vec4<f32>,
    // x: lighting on, y: textures on, z: normal maps (per-pixel lighting) on, w: exposure (the
    // viewer's brightness multiplier, 1 as in Noesis)
    params: vec4<f32>,
    wire_color: vec4<f32>,
    // camera right/up/forward axes, for mRimViewPos (the view position plus the rim offset in
    // view axes)
    cam_right: vec4<f32>,
    cam_up: vec4<f32>,
    cam_fwd: vec4<f32>,
    // the viewer's switches (not in Noesis; 0 renders as Noesis does): x: material features
    // switched off (OFF_*), y: view mode (VIEW_*)
    view: vec4<u32>,
    // shadows (not in Noesis): the shadow map's light view-projection; shadow x: on, y: normal
    // offset (world units), z: one texel (uv)
    light_view_proj: mat4x4<f32>,
    shadow: vec4<f32>,
};

const OFF_OCCLUSION: u32 = 1u;
const OFF_NORMAL_MAPS: u32 = 2u;
const OFF_SPECULAR: u32 = 4u;
const OFF_VERTEX_COLORS: u32 = 8u;
const OFF_RIM: u32 = 16u;
const OFF_TRANSPARENCY: u32 = 32u;
const OFF_AMBIENT: u32 = 64u;
const OFF_GAMMA: u32 = 128u;
const VIEW_FINAL: u32 = 0u;
const VIEW_NORMALS: u32 = 1u;
// how much of the first light reaches the surface (pddt-web's "shadow mask": lit 0.5, shadowed 0)
const VIEW_SHADOW: u32 = 2u;
const VIEW_LIGHTING: u32 = 3u;
const VIEW_ALBEDO: u32 = 4u;
// pddt-web's "geometry only": no materials, textures or lights, grey clay brighter where the
// surface faces the camera
const VIEW_CLAY: u32 = 5u;

fn off(bit: u32) -> bool {
    return (g.view.x & bit) != 0u;
}

fn shadows_on() -> bool {
    return g.shadow.x > 0.5;
}

// how much of the first light reaches `world` (1 lit, 0 in shadow): 3x3 PCF of the shadow
// map, looked up a little off the surface along its normal against acne
fn shadow_at(world: vec3<f32>, n: vec3<f32>) -> f32 {
    // the normal offset goes towards the light: a normal facing away (double-sided cloth, a
    // back face) would push the lookup behind the surface into its own shadow. The light's depth
    // grows along (m[0].z, m[1].z, m[2].z), away from the light.
    let m = g.light_view_proj;
    var off = safe_normalize(n);
    if (dot(off, vec3<f32>(m[0].z, m[1].z, m[2].z)) > 0.0) {
        off = -off;
    }
    let p = m * vec4<f32>(world + off * g.shadow.y, 1.0);
    let ndc = p.xyz / p.w;
    let uv = vec2<f32>(ndc.x * 0.5 + 0.5, 0.5 - ndc.y * 0.5);
    if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0 || ndc.z > 1.0) {
        return 1.0;
    }
    var lit = 0.0;
    for (var y = -1; y <= 1; y = y + 1) {
        for (var x = -1; x <= 1; x = x + 1) {
            lit = lit + textureSampleCompareLevel(shadow_map, shadow_samp, uv + vec2<f32>(f32(x), f32(y)) * g.shadow.z, ndc.z);
        }
    }
    return lit / 9.0;
}

// the fixed-function and clay colours lit per vertex: darkened in shadow
fn shadowed(c: vec3<f32>, world: vec3<f32>, n: vec3<f32>) -> vec3<f32> {
    return c * mix(0.55, 1.0, shadow_at(world, n));
}

fn normal_color(n: vec3<f32>) -> vec4<f32> {
    return vec4<f32>(safe_normalize(n) * 0.5 + 0.5, 1.0);
}

struct Mesh {
    // mMtlDiffuse; the fixed-function path's material colour
    diffuse: vec4<f32>,
    // mMtlSpec: specular rgb, then the exponent (PPL) or the fresnel scale (PBR)
    spec: vec4<f32>,
    // x/y: feature mask low/high 32 bits, z: path, w: bits (1 skinned, 2 discard alpha 0,
    // 8 vertex colours, 16 lightmap mask, 32 vertex colours times the diffuse; bits 16-17:
    // the path without per-pixel lighting)
    info: vec4<u32>,
    // x: alpha test (discard below; 0 off), y: fixed-function ambient term, z: fixed-function
    // diffuse scale
    params: vec4<f32>,
    l1clrdif: vec4<f32>,
    l2clrdif: vec4<f32>,
    l1clramb: vec4<f32>,
    l2clramb: vec4<f32>,
    l1expon: vec4<f32>,
    l2expon: vec4<f32>,
    // light positions (model space, w 1)
    lposa: vec4<f32>,
    lposb: vec4<f32>,
    envm: vec4<f32>,
    env_info: vec4<f32>,
    rim_clr: vec4<f32>,
    // rim offset in view axes (xyz)
    rim_ofs: vec4<f32>,
    rim_pow_wid: vec4<f32>,
    rough_metal: vec4<f32>,
    brdf_clamp: vec4<f32>,
    aniso: vec4<f32>,
    env_uvw_scale: vec4<f32>,
    occl_scale: vec4<f32>,
    bnrf: vec4<f32>,
    // uv scale (xy) and offset (zw): Noesis' texture matrix
    uv_xform: vec4<f32>,
    swizzle: mat4x4<f32>,
    // NMATFLAG_SPRITE_FACINGXY: centre (w 1 when on) and half width/height
    sprite: vec4<f32>,
    sprite_size: vec4<f32>,
};

@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var shadow_map: texture_depth_2d;
@group(0) @binding(2) var shadow_samp: sampler_comparison;
@group(1) @binding(0) var<uniform> mesh: Mesh;
@group(1) @binding(1) var tex: texture_2d<f32>;
@group(1) @binding(2) var samp: sampler;
@group(1) @binding(3) var nrm_tex: texture_2d<f32>;
@group(1) @binding(4) var spec_tex: texture_2d<f32>;
@group(1) @binding(5) var mask_tex: texture_2d<f32>;
@group(1) @binding(6) var occl_tex: texture_2d<f32>;
@group(1) @binding(7) var env_tex: texture_cube<f32>;
@group(1) @binding(8) var irrad_tex: texture_cube<f32>;
@group(1) @binding(9) var lut_tex: texture_2d<f32>;
@group(1) @binding(10) var clamp_samp: sampler;
// row-vector skinning matrices (v' = v * M) uploaded as is, so each reads as M transposed
@group(2) @binding(0) var<storage, read> bones: array<mat4x4<f32>>;

const PATH_FIXED: u32 = 0u;
const PATH_UNLIT: u32 = 1u;
const PATH_PPL: u32 = 2u;
const PATH_PBR: u32 = 3u;
const PATH_LIGHTMAP: u32 = 4u;
const PATH_BASIC: u32 = 5u;

const G_PI: f32 = 3.1415926535;
const G_VERY_TINY: f32 = 0.00001;

struct VertexIn {
    @location(0) position: vec3<f32>,
    @location(1) normal: vec3<f32>,
    // uv0, uv1
    @location(2) uv: vec4<f32>,
    @location(3) color: vec4<f32>,
    @location(4) joints: vec4<u32>,
    @location(5) weights: vec4<f32>,
    // xyz, bitangent sign
    @location(6) tangent: vec4<f32>,
    // uv2
    @location(7) uv2: vec2<f32>,
    @builtin(vertex_index) index: u32,
};

struct VertexOut {
    @builtin(position) clip: vec4<f32>,
    // VaryingTexCoord2 (normal), VaryingTexCoord0.xy (uv0), VaryingTexCoord6 (uv1, uv2)
    @location(0) normal: vec3<f32>,
    @location(1) uv: vec2<f32>,
    @location(2) nuv: vec4<f32>,
    // VaryingTexCoord5
    @location(3) color: vec4<f32>,
    // VaryingTexCoord3 / 4
    @location(4) tangent: vec3<f32>,
    @location(5) bitangent: vec3<f32>,
    // VaryingTexCoord1
    @location(6) world: vec3<f32>,
    // the fixed-function path's lit (or unlit) vertex colour
    @location(7) lit: vec4<f32>,
};

// a bit of the 64-bit feature mask, given as (low, high) halves
fn on(lo: u32, hi: u32) -> bool {
    return (mesh.info.x & lo) == lo && (mesh.info.y & hi) == hi;
}

fn has(bits: u32, bit: u32) -> bool {
    return (bits & bit) != 0u;
}

// the mesh's path under the view options: lighting off draws unlit, per-pixel lighting off
// (Noesis' "Force disable PPL") falls back to the fixed-function path
fn shading_path() -> u32 {
    var p = mesh.info.z;
    if (p == PATH_LIGHTMAP) {
        return p;
    }
    if ((p == PATH_PPL || p == PATH_PBR || p == PATH_BASIC) && g.params.z < 0.5) {
        p = (mesh.info.w >> 16u) & 3u;
    }
    if (g.params.x < 0.5) {
        p = PATH_UNLIT;
    }
    return p;
}

fn sat1(v: f32) -> f32 {
    return clamp(v, 0.0, 1.0);
}

fn dp_sat3(a: vec3<f32>, b: vec3<f32>) -> f32 {
    return clamp(dot(a, b), 0.0, 1.0);
}

fn dp_max(a: vec3<f32>, b: vec3<f32>) -> f32 {
    return max(0.0, dot(a, b));
}

fn safe_normalize(v: vec3<f32>) -> vec3<f32> {
    let l = length(v);
    return select(v, v / l, l > 0.0);
}

// GL fixed-function lighting of one vertex: two point lights, default material
fn fixed_light(p: vec3<f32>, n: vec3<f32>) -> vec4<f32> {
    let l1 = safe_normalize(mesh.lposa.xyz - p);
    let l2 = safe_normalize(mesh.lposb.xyz - p);
    let d = max(dot(n, l1), 0.0) + max(dot(n, l2), 0.0);
    let c = mesh.diffuse.rgb * (mesh.params.y + mesh.params.z * d);
    // the lit alpha is the GL material's diffuse alpha (1)
    return vec4<f32>(clamp(c, vec3<f32>(0.0), vec3<f32>(1.0)), 1.0);
}

// a sprite's corner (noesis.dll 180105ec0): around the centre, its side axis across the
// direction to the camera in the XY plane, its up axis Z
fn sprite_corner(i: u32) -> vec3<f32> {
    let c = mesh.sprite.xyz;
    var d = g.eye.xy - c.xy;
    let l = length(d);
    if (l != 0.0) {
        d = d / l;
    }
    let side = vec3<f32>(d.y, -d.x, 0.0) * mesh.sprite_size.x;
    let up = vec3<f32>(0.0, 0.0, mesh.sprite_size.y);
    switch (i) {
        case 0u: { return c - side - up; }
        case 1u: { return c - side + up; }
        case 2u: { return c + side + up; }
        default: { return c + side - up; }
    }
}

fn skinned(v: VertexIn) -> VertexOut {
    var p = vec4<f32>(v.position, 1.0);
    if (mesh.sprite.w > 0.5) {
        p = vec4<f32>(sprite_corner(v.index), 1.0);
    }
    var n = vec4<f32>(v.normal, 0.0);
    var t = vec4<f32>(v.tangent.xyz, 0.0);
    if (has(mesh.info.w, 1u)) {
        let s = bones[v.joints.x] * v.weights.x + bones[v.joints.y] * v.weights.y
              + bones[v.joints.z] * v.weights.z + bones[v.joints.w] * v.weights.w;
        p = s * p;
        n = s * n;
        t = s * t;
    }
    var out: VertexOut;
    out.clip = g.view_proj * vec4<f32>(p.xyz, 1.0);
    out.normal = n.xyz;
    // gl_TextureMatrix scale and translation
    out.uv = v.uv.xy * mesh.uv_xform.xy + mesh.uv_xform.zw;
    out.nuv = vec4<f32>(v.uv.zw * mesh.uv_xform.xy + mesh.uv_xform.zw, v.uv2 * mesh.uv_xform.xy + mesh.uv_xform.zw);
    out.color = v.color;
    if (off(OFF_VERTEX_COLORS)) {
        out.color = vec4<f32>(1.0);
    }
    if (has(mesh.info.w, 32u)) {
        out.color = v.color * mesh.diffuse;
    }
    out.tangent = t.xyz;
    // bitangent = cross(normal, tangent) * w
    out.bitangent = cross(n.xyz, t.xyz) * select(1.0, -1.0, v.tangent.w < 0.0);
    out.world = p.xyz;
    let path = shading_path();
    if (path == PATH_FIXED) {
        out.lit = fixed_light(p.xyz, normalize(n.xyz));
    } else if (path == PATH_BASIC) {
        // the basic blend shader: mMtlDiffuse times the vertex colours
        out.lit = mesh.diffuse;
        if (has(mesh.info.w, 8u)) {
            out.lit = mesh.diffuse * v.color;
        }
    } else if (has(mesh.info.w, 8u) && !off(OFF_VERTEX_COLORS)) {
        // vertex colours replace the material colour (glColorPointer)
        out.lit = out.color;
    } else {
        out.lit = mesh.diffuse;
    }
    return out;
}

@vertex
fn vs_main(v: VertexIn) -> VertexOut {
    return skinned(v);
}

// ---- shared helpers of Noesis' GL shaders ----

fn tex_to_linear(c: vec4<f32>) -> vec4<f32> {
    return vec4<f32>(pow(c.rgb, vec3<f32>(2.2)), c.a);
}

fn convert_to_gamma(c: vec4<f32>) -> vec4<f32> {
    let to_gamma = 1.0 / 2.2;
    return vec4<f32>(pow(max(c.rgb, vec3<f32>(0.0)), vec3<f32>(to_gamma)), c.a);
}

fn calculate_attenuation_inversesquare(frag_pos: vec3<f32>, light_pos: vec3<f32>, radius_sq: f32) -> f32 {
    let d = frag_pos - light_pos;
    let dist_sq = dot(d, d);
    let atten = min(max(1.0 - dist_sq / radius_sq, 0.0), 1.0);
    return atten * atten;
}

// a normal map texel to a tangent-space normal (convert_normal / normal_derive_z)
fn convert_normal(clr: vec4<f32>) -> vec3<f32> {
    var nrm = clr.xyz;
    if (on(0x1u, 0u)) {
        nrm = clr.wyz;
    }
    if (on(0x4u, 0u)) {
        return normalize(nrm * 2.0 - 1.0);
    }
    let xy = nrm.xy * 2.0 - 1.0;
    let nrmz = dp_sat3(vec3<f32>(xy, 0.0), vec3<f32>(xy, 0.0)) * -1.0 + 1.0;
    return vec3<f32>(xy, sqrt(nrmz));
}

// x along the tangent, y along the bitangent (negated with NMATFLAG_NORMALMAP_FLIPY)
fn transform_tangent_normal(n: vec3<f32>, vnormal: vec3<f32>, vtan: vec3<f32>, vbitan: vec3<f32>) -> vec3<f32> {
    var y = n.y;
    if (on(0x4000u, 0u)) {
        y = -n.y;
    }
    return normalize(n.z * vnormal + n.x * vtan + y * vbitan);
}

fn rim_view_pos() -> vec3<f32> {
    return g.eye.xyz + g.cam_right.xyz * mesh.rim_ofs.x + g.cam_up.xyz * mesh.rim_ofs.y + g.cam_fwd.xyz * mesh.rim_ofs.z;
}

fn get_rim_color(wnormal: vec3<f32>, vertpos: vec3<f32>) -> vec4<f32> {
    let rim_vec = normalize(rim_view_pos() - vertpos);
    var rd = 1.0 - sat1(dot(wnormal, rim_vec) + mesh.rim_pow_wid.z);
    rd = sat1(pow(sat1(rd * mesh.rim_pow_wid.y), mesh.rim_pow_wid.x));
    return vec4<f32>(rd) * mesh.rim_clr;
}

fn uv0(in: VertexOut, uv1_bit: u32) -> vec2<f32> {
    if (on(uv1_bit, 0u)) {
        return in.nuv.xy;
    }
    return in.uv;
}

struct Basis {
    vnormal: vec3<f32>,
    vtan: vec3<f32>,
    vbitan: vec3<f32>,
};

fn vertex_basis(in: VertexOut) -> Basis {
    var b: Basis;
    b.vnormal = safe_normalize(in.normal);
    if (on(0x1000000u, 0u)) {
        b.vtan = b.vnormal;
        b.vbitan = b.vnormal;
    } else {
        b.vtan = safe_normalize(in.tangent);
        b.vbitan = safe_normalize(in.bitangent);
    }
    return b;
}

// ---- the per-pixel lighting shader ----

fn get_env_color_ppl(wnormal: vec3<f32>, view_vec: vec3<f32>) -> vec4<f32> {
    var refl = reflect(-view_vec, wnormal);
    if (on(0x8000u, 0u)) {
        refl = vec3<f32>(refl.x, refl.y, -refl.z);
    }
    var s = textureSampleLevel(env_tex, clamp_samp, refl, 0.0);
    if (on(0x40u, 0u) && !off(OFF_GAMMA)) {
        s = tex_to_linear(s);
    }
    let env_sample = s * mesh.envm;
    let fd = 1.0 - dp_sat3(wnormal, view_vec) * mesh.envm.a;
    return env_sample * vec4<f32>(fd);
}

struct DiffSpec {
    diffuse: vec4<f32>,
    spec: vec4<f32>,
};

fn calculate_light_diffuse_spec(vpos: vec3<f32>, normal: vec3<f32>, vnormal: vec3<f32>, vtan: vec3<f32>, view_vec: vec3<f32>, lpos: vec3<f32>, lexpon: vec4<f32>, spec_map: vec4<f32>) -> DiffSpec {
    let light_vec = normalize(lpos - vpos);
    let half_angle = normalize(view_vec + light_vec);
    var out: DiffSpec;
    if (on(0x800u, 0u)) {
        // NMATFLAG_BLENDEDNORMALS: blend the vertex normal's lighting in by mBnrf
        let ndl = dp_sat3(normal, light_vec);
        let geo_ndl = dp_sat3(vnormal, light_vec);
        let ndh = pow(dp_sat3(normal, half_angle), lexpon.w);
        let geo_ndh = pow(dp_sat3(vnormal, half_angle), lexpon.w);
        out.diffuse = mesh.bnrf * vec4<f32>(geo_ndl) + (1.0 - mesh.bnrf) * vec4<f32>(ndl);
        out.spec = mesh.bnrf * vec4<f32>(geo_ndh) + (1.0 - mesh.bnrf) * vec4<f32>(ndh);
    } else if (on(0x8u, 0u)) {
        // NMATFLAG_KAJIYAKAY: hair, specular along the tangent shifted by the spec map alpha
        var l1 = dot(normal, light_vec);
        l1 = sat1(l1 * 0.9 + 0.1);
        out.diffuse = vec4<f32>(l1);
        let vtnn = normalize(normal * spec_map.aaa + vtan);
        var s1 = dot(vtnn, half_angle);
        s1 = s1 * s1;
        s1 = sqrt(sat1(1.0 - s1));
        s1 = sat1(pow(s1, lexpon.w));
        out.spec = vec4<f32>(s1);
    } else {
        let l1 = dp_sat3(normal, light_vec);
        out.diffuse = vec4<f32>(l1);
        out.spec = vec4<f32>(pow(dp_sat3(normal, half_angle), lexpon.w));
    }
    out.spec = out.spec * spec_map;
    out.spec = vec4<f32>(out.spec.rgb * lexpon.xyz, out.spec.a);
    out.diffuse = max(out.diffuse, vec4<f32>(0.0));
    out.spec = max(out.diffuse * out.spec, vec4<f32>(0.0));
    return out;
}

fn fs_ppl(in: VertexOut, dif_texel: vec4<f32>, nrm_texel: vec4<f32>, spec_texel: vec4<f32>, mask_texel: vec4<f32>, occl_texel: vec4<f32>) -> vec4<f32> {
    var dcal = dif_texel;
    if (on(0x40u, 0u) && !off(OFF_GAMMA)) {
        dcal = tex_to_linear(dcal);
    }
    if (on(0x40000000u, 0u)) {
        dcal.a = mask_texel.r;
    }
    if (g.view.y == VIEW_LIGHTING) {
        dcal = vec4<f32>(vec3<f32>(1.0), dcal.a);
    }
    if (on(0x4000000u, 0u) && !off(OFF_OCCLUSION)) {
        var occlusion = occl_texel;
        if (!on(0x10000000u, 0u)) {
            occlusion = occl_texel.rrra;
        }
        dcal = vec4<f32>(dcal.rgb * occlusion.rgb, dcal.a);
    }
    if (on(0x80u, 0u)) {
        // NMATFLAG_VCOLORSUBTRACT: the vertex colours subtracted, unlit
        return vec4<f32>(dcal.xyz - in.color.xyz, dcal.a);
    }
    let vertpos = in.world;
    let b = vertex_basis(in);
    var wnormal = b.vnormal;
    if (!on(0x1000000u, 0u) && !off(OFF_NORMAL_MAPS)) {
        wnormal = transform_tangent_normal(convert_normal(nrm_texel), b.vnormal, b.vtan, b.vbitan);
    }
    if (g.view.y == VIEW_NORMALS) {
        return normal_color(wnormal);
    }
    if (g.view.y == VIEW_ALBEDO) {
        return dcal;
    }
    var spec = spec_texel;
    if (on(0x8u, 0u)) {
        spec.a = spec.a * 2.0 - 1.0;
    }
    if (on(0x10u, 0u)) {
        dcal = dcal * in.color;
    }
    let view_vec = normalize(g.eye.xyz - vertpos);
    let ls1 = calculate_light_diffuse_spec(vertpos, wnormal, b.vnormal, b.vtan, view_vec, mesh.lposa.xyz, mesh.l1expon, spec);
    let ls2 = calculate_light_diffuse_spec(vertpos, wnormal, b.vnormal, b.vtan, view_vec, mesh.lposb.xyz, mesh.l2expon, spec);
    let ambient = select(1.0, 0.0, off(OFF_AMBIENT));
    var l1_diffuse = ls1.diffuse * vec4<f32>(mesh.l1clrdif.rgb, 1.0) + mesh.l1clramb * ambient;
    var l2_diffuse = ls2.diffuse * vec4<f32>(mesh.l2clrdif.rgb, 1.0) + mesh.l2clramb * ambient;
    var l1_spec = ls1.spec;
    var l2_spec = ls2.spec;
    if (off(OFF_SPECULAR)) {
        l1_spec = vec4<f32>(0.0);
        l2_spec = vec4<f32>(0.0);
    }
    if (shadows_on()) {
        // the first light's diffuse and specular, not its ambient
        let sh = shadow_at(vertpos, b.vnormal);
        l1_diffuse = ls1.diffuse * vec4<f32>(mesh.l1clrdif.rgb, 1.0) * sh + mesh.l1clramb * ambient;
        l1_spec = l1_spec * sh;
    }
    if (on(0x20000u, 0u)) {
        let a1 = calculate_attenuation_inversesquare(vertpos, mesh.lposa.xyz, mesh.l1clrdif.a);
        l1_diffuse = vec4<f32>(l1_diffuse.rgb * a1, l1_diffuse.a);
        l1_spec = vec4<f32>(l1_spec.rgb * a1, l1_spec.a);
        let a2 = calculate_attenuation_inversesquare(vertpos, mesh.lposb.xyz, mesh.l2clrdif.a);
        l2_diffuse = vec4<f32>(l2_diffuse.rgb * a2, l2_diffuse.a);
        l2_spec = vec4<f32>(l2_spec.rgb * a2, l2_spec.a);
    }
    var l_diffuse = max(l1_diffuse, l2_diffuse) * dcal;
    if (!on(0x2000u, 0u)) {
        l_diffuse = clamp(l_diffuse, vec4<f32>(0.0), vec4<f32>(1.0));
    }
    var hack = l_diffuse + l1_spec + l2_spec;
    if (on(0x20u, 0u) && !off(OFF_RIM)) {
        hack = hack + get_rim_color(wnormal, vertpos);
    }
    if (on(0x2u, 0u) && !off(OFF_SPECULAR)) {
        hack = hack + get_env_color_ppl(wnormal, view_vec);
    }
    if (on(0x2000u, 0u)) {
        return vec4<f32>(hack.xyz, dcal.a);
    }
    var out = vec4<f32>(hack.xyz, dcal.a);
    if (on(0x40u, 0u) && !off(OFF_GAMMA)) {
        out = convert_to_gamma(out);
    }
    return out;
}

// ---- the PBR shader ----

fn distribution_ggx(nh: f32, roughness: f32) -> f32 {
    let a = roughness * roughness;
    let a2 = a * a;
    let d = (nh * a2 - nh) * nh + 1.0;
    return a2 / (G_PI * d * d);
}

fn visibility_smith_ggx(nl: f32, nv: f32, roughness: f32) -> f32 {
    let a = roughness * roughness;
    let smith_v = nl * (nv * (1.0 - a) + a);
    let smith_l = nv * (nl * (1.0 - a) + a);
    return 0.5 * (1.0 / max(smith_v + smith_l, G_VERY_TINY));
}

fn fresnel_schlick(vh: f32) -> f32 {
    let fc = pow(1.0 - vh, 5.0);
    return mesh.spec.a * fc + (1.0 - fc);
}

fn pbr_model1(diff_color: vec3<f32>, spec_color: vec3<f32>, roughness: f32, normal: vec3<f32>, view_dir: vec3<f32>, light_dir: vec3<f32>, half_dir: vec3<f32>) -> vec3<f32> {
    let nl = dp_max(normal, light_dir);
    let nh = dp_max(normal, half_dir);
    let nv = abs(dot(normal, view_dir)) + 1e-5;
    let vh = min(dp_max(view_dir, half_dir), 1.0);
    let gg = visibility_smith_ggx(nl, nv, roughness);
    let dd = distribution_ggx(nh, roughness);
    let f = fresnel_schlick(vh) * spec_color;
    let diffuse = diff_color * (1.0 / G_PI);
    let specular = vec3<f32>(dd) * vec3<f32>(gg) * f;
    return (diffuse + specular) * vec3<f32>(nl);
}

fn cube_coord_pbr(c: vec3<f32>) -> vec3<f32> {
    if (on(0x8000u, 0u)) {
        return c * mesh.env_uvw_scale.xyz;
    }
    return c;
}

fn fs_pbr(in: VertexOut, dif_texel: vec4<f32>, nrm_texel: vec4<f32>, spec_texel: vec4<f32>, mask_texel: vec4<f32>, occl_texel: vec4<f32>) -> vec4<f32> {
    var albedo = dif_texel * mesh.diffuse;
    if (!off(OFF_GAMMA)) {
        albedo = tex_to_linear(dif_texel) * mesh.diffuse;
    }
    if (g.view.y == VIEW_LIGHTING) {
        albedo = vec4<f32>(vec3<f32>(1.0), albedo.a);
    }
    if (on(0x40000000u, 0u)) {
        albedo.a = min(mask_texel.r * mesh.diffuse.a, 1.0);
    }
    let vertpos = in.world;
    let b = vertex_basis(in);
    var vtan = b.vtan;
    var vbitan = b.vbitan;
    var nrm_sample = vec4<f32>(0.0, 1.0, 0.0, 0.0);
    var normal = vec3<f32>(0.0, 0.0, 1.0);
    if (!on(0x1000000u, 0u) && !off(OFF_NORMAL_MAPS)) {
        nrm_sample = nrm_texel;
        normal = convert_normal(nrm_sample);
    }
    var spec = spec_texel;
    if (on(0x2000000u, 0u)) {
        spec = tex_to_linear(spec);
    }
    if (on(0x400000u, 0u)) {
        spec = mesh.swizzle * spec;
    }
    if (on(0x10u, 0u)) {
        albedo = albedo * in.color;
    }
    var occlusion = vec4<f32>(1.0);
    if (off(OFF_OCCLUSION)) {
        // no occlusion map
    } else if (on(0x14000000u, 0u)) {
        // NMATFLAG2_OCCL_ISLM: the occlusion map is a lightmap, multiplied into the albedo
        albedo = vec4<f32>(albedo.rgb * occl_texel.rgb, albedo.a);
    } else if (on(0x24000000u, 0u)) {
        occlusion = occl_texel.bbba;
    } else if (on(0x4000000u, 0x40u)) {
        occlusion = occl_texel.ggga;
    } else if (on(0x4000000u, 0u)) {
        occlusion = occl_texel.rrra;
    }
    var world_normal = b.vnormal;
    if (!on(0x1000000u, 0u) && !off(OFF_NORMAL_MAPS)) {
        world_normal = transform_tangent_normal(normal, b.vnormal, vtan, vbitan);
    }
    if (g.view.y == VIEW_NORMALS) {
        return normal_color(world_normal);
    }
    if (g.view.y == VIEW_ALBEDO) {
        if (off(OFF_GAMMA)) {
            return albedo;
        }
        return convert_to_gamma(albedo);
    }
    let view_dir = normalize(g.eye.xyz - vertpos);
    if (on(0x200u, 0u)) {
        // anisotropy: rotate the tangent frame about the map normal
        let cs = mesh.aniso.x;
        let sn = mesh.aniso.y;
        var tm = mat3x3<f32>(normal, vtan, vbitan);
        let rot = mat3x3<f32>(vec3<f32>(1.0, 0.0, 0.0), vec3<f32>(0.0, cs, sn), vec3<f32>(0.0, -sn, cs));
        tm = tm * rot;
        vtan = tm[1];
        vbitan = tm[2];
    }
    var roughness_source = spec.a;
    if (on(0u, 0x20u)) {
        roughness_source = nrm_sample.b;
    } else if (on(0x800001u, 0u)) {
        roughness_source = nrm_sample.r;
    } else if (on(0x800000u, 0u)) {
        roughness_source = nrm_sample.a;
    } else if (on(0x400u, 0u)) {
        roughness_source = spec.g;
    }
    var roughness = mesh.rough_metal.y + mesh.rough_metal.x * roughness_source;
    roughness = max(roughness, 0.015);
    var diff_color: vec3<f32>;
    var spec_color: vec3<f32>;
    if (on(0x100u, 0u)) {
        var metalness_source = spec.g;
        if (on(0x500u, 0u)) {
            metalness_source = spec.r;
        }
        let metalness = mesh.rough_metal.w + mesh.rough_metal.z * metalness_source;
        diff_color = albedo.rgb - albedo.rgb * vec3<f32>(metalness);
        spec_color = mix(vec3<f32>(0.08), albedo.rgb, vec3<f32>(metalness));
        spec_color = spec_color * mesh.spec.rgb;
        if (on(0x1100u, 0u)) {
            spec_color = spec_color * spec.bbb;
        }
    } else {
        let spec_scaled = spec.rgb * mesh.spec.rgb;
        var spec_and_refl: vec4<f32>;
        if (on(0x400u, 0u)) {
            spec_and_refl = spec_scaled.rrrr;
        } else {
            spec_and_refl = vec4<f32>(spec_scaled, max(max(spec_scaled.r, spec_scaled.g), spec_scaled.b));
        }
        spec_color = spec_and_refl.rgb;
        if (on(0x8u, 0u)) {
            diff_color = albedo.rgb * (1.0 - spec_and_refl.aaa);
        } else {
            diff_color = albedo.rgb;
        }
    }
    if (on(0u, 0x4u)) {
        // NMATFLAG2_CAVITY_PBR_BLUE
        spec_color = spec_color * spec.bbb;
    }
    if (off(OFF_SPECULAR)) {
        spec_color = vec3<f32>(0.0);
    }
    let light_dir1 = normalize(mesh.lposa.xyz - vertpos);
    let light_dir2 = normalize(mesh.lposb.xyz - vertpos);
    var half_dir1 = normalize(light_dir1 + view_dir);
    var half_dir2 = normalize(light_dir2 + view_dir);
    if (on(0x200u, 0u)) {
        let hb1 = dot(half_dir1, vbitan);
        half_dir1 = normalize(half_dir1 - vbitan * vec3<f32>(hb1) * mesh.aniso.zzz);
        let hb2 = dot(half_dir2, vbitan);
        half_dir2 = normalize(half_dir2 - vbitan * vec3<f32>(hb2) * mesh.aniso.zzz);
    }
    var l1 = pbr_model1(diff_color, spec_color * mesh.l1expon.rgb, roughness, world_normal, view_dir, light_dir1, half_dir1) * mesh.l1clrdif.rgb;
    var l2 = pbr_model1(diff_color, spec_color * mesh.l2expon.rgb, roughness, world_normal, view_dir, light_dir2, half_dir2) * mesh.l2clrdif.rgb;
    if (on(0x20000u, 0u)) {
        l1 = l1 * calculate_attenuation_inversesquare(vertpos, mesh.lposa.xyz, mesh.l1clrdif.a);
        l2 = l2 * calculate_attenuation_inversesquare(vertpos, mesh.lposb.xyz, mesh.l2clrdif.a);
    }
    if (shadows_on()) {
        l1 = l1 * shadow_at(vertpos, b.vnormal);
    }
    var final_color = l1 + l2;
    if (on(0x2u, 0u)) {
        var irrad = textureSampleLevel(irrad_tex, clamp_samp, cube_coord_pbr(world_normal), 0.0).rgb;
        if (on(0x4000000u, 0u)) {
            irrad = mix(irrad, irrad * occlusion.rgb, mesh.occl_scale.rgb);
        }
        if (!off(OFF_AMBIENT)) {
            final_color = final_color + diff_color * mesh.envm.rgb * irrad;
        }
        var world_refl = reflect(-view_dir, world_normal);
        if (on(0x200u, 0u)) {
            let rb = dot(world_refl, vbitan);
            world_refl = normalize(world_refl - vbitan * vec3<f32>(rb) * mesh.aniso.zzz);
        }
        let level = 3.0 - 1.15 * log2(roughness);
        let target_level = max(mesh.env_info.x - 1.0 - level, 0.0);
        let nv = dp_max(world_normal, view_dir);
        var env_sample = textureSampleLevel(env_tex, clamp_samp, cube_coord_pbr(world_refl), target_level).rgb;
        if (on(0x10000u, 0u)) {
            env_sample = pow(env_sample, mesh.envm.aaa);
        }
        let lut = textureSampleLevel(lut_tex, clamp_samp, vec2<f32>(nv, roughness), 0.0);
        if (!off(OFF_SPECULAR)) {
            final_color = final_color + env_sample * mesh.envm.rgb * (spec_color * lut.xxx + lut.yyy * mesh.spec.aaa);
        }
    } else {
        var env_color = mesh.envm.rgb;
        if (on(0x4000000u, 0u)) {
            env_color = mix(env_color, env_color * occlusion.rgb, mesh.occl_scale.rgb);
        }
        if (!off(OFF_AMBIENT)) {
            final_color = final_color + diff_color * env_color;
        }
    }
    if (on(0x20u, 0u) && !off(OFF_RIM)) {
        final_color = final_color + get_rim_color(world_normal, vertpos).rgb;
    }
    if (on(0x2000u, 0u)) {
        return vec4<f32>(min(max(final_color, vec3<f32>(0.0)), mesh.brdf_clamp.xxx), albedo.a);
    }
    let pbr_out = clamp(vec4<f32>(final_color, albedo.a), vec4<f32>(0.0), vec4<f32>(1.0));
    if (off(OFF_GAMMA)) {
        return pbr_out;
    }
    return convert_to_gamma(pbr_out);
}

@fragment
fn fs_main(in: VertexOut) -> @location(0) vec4<f32> {
    if (g.view.y == VIEW_SHADOW) {
        if (shading_path() == PATH_LIGHTMAP) {
            discard;
        }
        var lit = 1.0;
        if (shadows_on()) {
            lit = shadow_at(in.world, in.normal);
        }
        return vec4<f32>(vec3<f32>(0.5 * lit), 1.0);
    }
    if (g.view.y == VIEW_CLAY) {
        if (shading_path() == PATH_LIGHTMAP) {
            discard;
        }
        // either side of the surface: some meshes' normals point against their winding (a
        // dress's inner lining), which would go dark
        let ne = min(abs(dot(safe_normalize(in.normal), normalize(g.eye.xyz - in.world))), 1.0);
        var clay = vec3<f32>(0.12 + 0.6 * ne);
        if (shadows_on()) {
            clay = shadowed(clay, in.world, in.normal);
        }
        return vec4<f32>(clay * g.params.w, 1.0);
    }
    let path = shading_path();
    let textures = g.params.y > 0.5;
    // every texture is sampled up front (uniform control flow); unused ones are 1x1 defaults
    var dif_texel = textureSample(tex, samp, uv0(in, 0x80000u));
    if (!textures) {
        dif_texel = vec4<f32>(1.0);
    }
    let nrm_texel = textureSample(nrm_tex, samp, uv0(in, 0x100000u));
    let spec_texel = textureSample(spec_tex, samp, uv0(in, 0x200000u));
    var opac_uv = in.uv;
    if (path == PATH_PBR && on(0x40000000u, 0x8u)) {
        opac_uv = in.nuv.xy;
    } else if (path == PATH_PBR && on(0x40000000u, 0x10u)) {
        opac_uv = in.nuv.zw;
    } else if (path == PATH_PPL) {
        opac_uv = uv0(in, 0x80000u);
    }
    let mask_texel = textureSample(mask_tex, samp, opac_uv);
    var occl_uv = in.uv;
    if (on(0xc000000u, 0u)) {
        occl_uv = in.nuv.xy;
    }
    let occl_texel = textureSample(occl_tex, samp, occl_uv);
    var c: vec4<f32>;
    if (path == PATH_LIGHTMAP) {
        // noegl_opengl.dll's lightmap pass: the lightmap (bound as the diffuse texture) at the
        // lightmap uvs; NMATFLAG2_LMMASK drops it where the mesh's diffuse alpha is < 0.5
        // (its mask shader; the mesh's texture is bound as the opacity texture)
        c = textureSample(tex, samp, in.nuv.xy);
        if (has(mesh.info.w, 16u) && textureSample(mask_tex, samp, in.uv).a < 0.5) {
            discard;
        }
        // lightmaps are baked lighting and shadows: off with occlusion, and only in the final view
        if (off(OFF_OCCLUSION) || g.view.y != VIEW_FINAL) {
            discard;
        }
        return c;
    }
    if (path == PATH_PBR) {
        c = fs_pbr(in, dif_texel, nrm_texel, spec_texel, mask_texel, occl_texel);
    } else if (path == PATH_PPL) {
        c = fs_ppl(in, dif_texel, nrm_texel, spec_texel, mask_texel, occl_texel);
    } else if (g.view.y == VIEW_NORMALS) {
        c = normal_color(in.normal);
    } else if (g.view.y == VIEW_LIGHTING) {
        c = vec4<f32>(in.lit.rgb, in.lit.a * dif_texel.a);
    } else if (g.view.y == VIEW_ALBEDO) {
        c = dif_texel;
    } else {
        c = in.lit * dif_texel;
    }
    if (shadows_on() && path == PATH_FIXED && (g.view.y == VIEW_FINAL || g.view.y == VIEW_LIGHTING)) {
        c = vec4<f32>(shadowed(c.rgb, in.world, in.normal), c.a);
    }
    if (off(OFF_TRANSPARENCY)) {
        return vec4<f32>(c.rgb * g.params.w, 1.0);
    }
    if (c.a < mesh.params.x || (has(mesh.info.w, 2u) && c.a <= 0.0)) {
        discard;
    }
    return vec4<f32>(c.rgb * g.params.w, c.a);
}

// the shadow map pass: the meshes seen from the first light (depth only)
@vertex
fn vs_shadow(v: VertexIn) -> VertexOut {
    var out = skinned(v);
    out.clip = g.light_view_proj * vec4<f32>(out.world, 1.0);
    return out;
}

// meshes whose texture alpha is drawn: no shadow where it is cut away (hair cards, lace)
@fragment
fn fs_shadow(in: VertexOut) {
    let a = textureSample(tex, samp, uv0(in, 0x80000u)).a * mesh.diffuse.a;
    if (a < max(mesh.params.x, 0.5)) {
        discard;
    }
}

// wireframe overlay: same vertices, pulled slightly towards the camera (reversed-Z: +z)
@vertex
fn vs_wire(v: VertexIn) -> VertexOut {
    var out = skinned(v);
    out.clip.z = out.clip.z + 0.0005 * out.clip.w;  // reversed-Z: nearer is greater
    return out;
}

@fragment
fn fs_wire(in: VertexOut) -> @location(0) vec4<f32> {
    return g.wire_color;
}

// skeleton lines: world positions with a colour, drawn on top
struct LineIn {
    @location(0) position: vec3<f32>,
    @location(1) color: vec4<f32>,
};

struct LineOut {
    @builtin(position) clip: vec4<f32>,
    @location(0) color: vec4<f32>,
};

@vertex
fn vs_line(v: LineIn) -> LineOut {
    var out: LineOut;
    out.clip = g.view_proj * vec4<f32>(v.position, 1.0);
    out.color = v.color;
    return out;
}

@fragment
fn fs_line(in: LineOut) -> @location(0) vec4<f32> {
    return in.color;
}
