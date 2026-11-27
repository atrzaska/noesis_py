// From openoesis (noesis_rs, crates/openoesis-app/src/pbr_env.wgsl, branch main), openoesis-gui's
// preview shaders; lib/NoesisRenderer.py draws with them as render.rs / pbr_env.rs do.
// Keep in step with openoesis rather than changing it here.

// The PBR shader's environment inputs, made once per environment cube map as Noesis' engine
// does it (noesis.dll 1801203b0: an irradiance cube, a prefiltered cube with a mip chain down
// to 1x1, and the BRDF integration map).
//  - prefilter: noegl_opengl.dll's compute shader (cube_texel_to_ray, Hammersley2D,
//    ImportanceSampleGGX, PrefilterEnvMapGGX), one mip level per dispatch, roughness
//    mip / (mips - 1).
//  - irradiance and brdf_lut: Noesis' own code for these was not ported (the irradiance comes
//    from an engine callback, the BRDF map is a precomputed table inside noesis.dll); they are
//    the standard cosine-weighted irradiance convolution and split-sum GGX integration.

struct Params {
    // x: sample count, y: output face size
    info: vec4<u32>,
    // x: 1 / face size, y: roughness
    texel: vec4<f32>,
};

@group(0) @binding(0) var<uniform> p: Params;
@group(0) @binding(1) var cube_in: texture_cube<f32>;
@group(0) @binding(2) var samp: sampler;
@group(0) @binding(3) var cube_out: texture_storage_2d_array<rgba16float, write>;

const G_PI: f32 = 3.1415926535;

fn sat1(v: f32) -> f32 {
    return clamp(v, 0.0, 1.0);
}

fn cube_texel_to_ray(face: i32, x: i32, y: i32, to_uv: f32) -> vec3<f32> {
    let fx = f32(x);
    let fy = f32(y);
    var dir = vec3<f32>(0.0);
    switch (face) {
        case 0: {
            dir = vec3<f32>(1.0, 1.0 - (2.0 * fy + 1.0) * to_uv, 1.0 - (2.0 * fx + 1.0) * to_uv);
        }
        case 1: {
            dir = vec3<f32>(-1.0, 1.0 - (2.0 * fy + 1.0) * to_uv, -1.0 + (2.0 * fx + 1.0) * to_uv);
        }
        case 2: {
            dir = vec3<f32>(-1.0 + (2.0 * fx + 1.0) * to_uv, 1.0, -1.0 + (2.0 * fy + 1.0) * to_uv);
        }
        case 3: {
            dir = vec3<f32>(-1.0 + (2.0 * fx + 1.0) * to_uv, -1.0, 1.0 - (2.0 * fy + 1.0) * to_uv);
        }
        case 4: {
            dir = vec3<f32>(-1.0 + (2.0 * fx + 1.0) * to_uv, 1.0 - (2.0 * fy + 1.0) * to_uv, 1.0);
        }
        case 5: {
            dir = vec3<f32>(1.0 - (2.0 * fx + 1.0) * to_uv, 1.0 - (2.0 * fy + 1.0) * to_uv, -1.0);
        }
        default: {
            dir = vec3<f32>(0.0, 0.0, 1.0);
        }
    }
    return normalize(dir);
}

fn radical_inverse_vdc(b: u32) -> f32 {
    var bits = (b << 16u) | (b >> 16u);
    bits = ((bits & 0x55555555u) << 1u) | ((bits & 0xAAAAAAAAu) >> 1u);
    bits = ((bits & 0x33333333u) << 2u) | ((bits & 0xCCCCCCCCu) >> 2u);
    bits = ((bits & 0x0F0F0F0Fu) << 4u) | ((bits & 0xF0F0F0F0u) >> 4u);
    bits = ((bits & 0x00FF00FFu) << 8u) | ((bits & 0xFF00FF00u) >> 8u);
    return f32(bits) * 2.3283064365386963e-10;
}

fn hammersley_2d(i: u32, count: u32) -> vec2<f32> {
    return vec2<f32>(f32(i) / f32(count), radical_inverse_vdc(i));
}

fn tangent_frame(normal: vec3<f32>) -> mat3x3<f32> {
    var up = vec3<f32>(1.0, 0.0, 0.0);
    if (abs(normal.z) < 0.999) {
        up = vec3<f32>(0.0, 0.0, 1.0);
    }
    let tx = normalize(cross(up, normal));
    let ty = cross(normal, tx);
    return mat3x3<f32>(tx, ty, normal);
}

fn importance_sample_ggx(e: vec2<f32>, normal: vec3<f32>, roughness: f32) -> vec3<f32> {
    let mx = roughness * roughness;
    let mx2 = mx * mx;
    let phi = 2.0 * G_PI * e.x;
    let cos_theta = sqrt((1.0 - e.y) / (1.0 + (mx2 - 1.0) * e.y));
    let sin_theta = sqrt(1.0 - cos_theta * cos_theta);
    let h = vec3<f32>(sin_theta * cos(phi), sin_theta * sin(phi), cos_theta);
    return tangent_frame(normal) * h;
}

fn prefilter_env_map_ggx(dir: vec3<f32>) -> vec4<f32> {
    let roughness = p.texel.y;
    if (roughness == 0.0) {
        return vec4<f32>(textureSampleLevel(cube_in, samp, dir, 0.0).rgb, 1.0);
    }
    var color = vec3<f32>(0.0);
    var weight = 0.0;
    let count = p.info.x;
    for (var i = 0u; i < count; i = i + 1u) {
        let e = hammersley_2d(i, count);
        let half_dir = importance_sample_ggx(e, dir, roughness);
        let r = half_dir * 2.0 * dot(dir, half_dir) - dir;
        let nl = sat1(dot(dir, half_dir));
        if (nl > 0.0) {
            color = color + textureSampleLevel(cube_in, samp, r, 0.0).rgb * nl;
            weight = weight + nl;
        }
    }
    if (weight > 0.0) {
        color = color * (1.0 / weight);
    }
    return vec4<f32>(color, 1.0);
}

@compute @workgroup_size(8, 8, 1)
fn prefilter(@builtin(global_invocation_id) gid: vec3<u32>) {
    if (gid.x >= p.info.y || gid.y >= p.info.y) {
        return;
    }
    let dir = cube_texel_to_ray(i32(gid.z), i32(gid.x), i32(gid.y), p.texel.x);
    textureStore(cube_out, vec2<i32>(gid.xy), i32(gid.z), prefilter_env_map_ggx(dir));
}

// the mean radiance over the hemisphere around the direction, cosine weighted
@compute @workgroup_size(8, 8, 1)
fn irradiance(@builtin(global_invocation_id) gid: vec3<u32>) {
    if (gid.x >= p.info.y || gid.y >= p.info.y) {
        return;
    }
    let n = cube_texel_to_ray(i32(gid.z), i32(gid.x), i32(gid.y), p.texel.x);
    let frame = tangent_frame(n);
    let count = p.info.x;
    var sum = vec3<f32>(0.0);
    for (var i = 0u; i < count; i = i + 1u) {
        let e = hammersley_2d(i, count);
        let phi = 2.0 * G_PI * e.x;
        let cos_theta = sqrt(1.0 - e.y);
        let sin_theta = sqrt(e.y);
        let l = frame * vec3<f32>(sin_theta * cos(phi), sin_theta * sin(phi), cos_theta);
        sum = sum + textureSampleLevel(cube_in, samp, l, 0.0).rgb;
    }
    textureStore(cube_out, vec2<i32>(gid.xy), i32(gid.z), vec4<f32>(sum / f32(count), 1.0));
}

// split-sum BRDF integration: u = n . v, v = roughness; x scales the specular colour, y is
// added (times the fresnel scale)
@compute @workgroup_size(8, 8, 1)
fn brdf_lut(@builtin(global_invocation_id) gid: vec3<u32>) {
    let size = p.info.y;
    if (gid.x >= size || gid.y >= size) {
        return;
    }
    let nv = (f32(gid.x) + 0.5) / f32(size);
    let roughness = (f32(gid.y) + 0.5) / f32(size);
    let v = vec3<f32>(sqrt(1.0 - nv * nv), 0.0, nv);
    let a = roughness * roughness;
    let k = a / 2.0;
    var sa = 0.0;
    var sb = 0.0;
    let count = p.info.x;
    for (var i = 0u; i < count; i = i + 1u) {
        let h = importance_sample_ggx(hammersley_2d(i, count), vec3<f32>(0.0, 0.0, 1.0), roughness);
        let l = 2.0 * dot(v, h) * h - v;
        let nl = sat1(l.z);
        let nh = sat1(h.z);
        let vh = sat1(dot(v, h));
        if (nl > 0.0) {
            let gv = nv / (nv * (1.0 - k) + k);
            let gl = nl / (nl * (1.0 - k) + k);
            let g_vis = gv * gl * vh / max(nh * nv, 1e-6);
            let fc = pow(1.0 - vh, 5.0);
            sa = sa + (1.0 - fc) * g_vis;
            sb = sb + fc * g_vis;
        }
    }
    textureStore(cube_out, vec2<i32>(gid.xy), 0, vec4<f32>(sa / f32(count), sb / f32(count), 0.0, 1.0));
}
