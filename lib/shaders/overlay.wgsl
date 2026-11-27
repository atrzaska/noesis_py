// noesis_py's own shaders around the preview (preview.wgsl draws the models):
//  - blit: the rendered preview onto the window's surface;
//  - quad: textured, tinted rectangles in target pixels (the help icon, the key feedback and
//    log overlays: text rendered with pygame fonts, boxes with a white texture);
//  - joint: the skeleton's joints as squares a few pixels wide (lines are preview.wgsl's
//    vs_line / fs_line), drawn on top.

struct Screen {
    // xy: the target's size in pixels; z: half the joint square's side in pixels
    size: vec4<f32>,
    view_proj: mat4x4<f32>,
};

@group(0) @binding(0) var<uniform> screen: Screen;
@group(0) @binding(1) var samp: sampler;
@group(1) @binding(0) var tex: texture_2d<f32>;

struct BlitOut {
    @builtin(position) clip: vec4<f32>,
};

// one triangle covering the target
@vertex
fn vs_blit(@builtin(vertex_index) i: u32) -> BlitOut {
    var out: BlitOut;
    let x = f32((i << 1u) & 2u) * 2.0 - 1.0;
    let y = f32(i & 2u) * 2.0 - 1.0;
    out.clip = vec4<f32>(x, y, 0.0, 1.0);
    return out;
}

@fragment
fn fs_blit(in: BlitOut) -> @location(0) vec4<f32> {
    let c = textureLoad(tex, vec2<i32>(in.clip.xy), 0);
    return vec4<f32>(c.rgb, 1.0);
}

struct QuadIn {
    // x0, y0, x1, y1 in target pixels (y down)
    @location(0) rect: vec4<f32>,
    // u0, v0, u1, v1
    @location(1) uv: vec4<f32>,
    @location(2) color: vec4<f32>,
};

struct QuadOut {
    @builtin(position) clip: vec4<f32>,
    @location(0) uv: vec2<f32>,
    @location(1) color: vec4<f32>,
};

fn corner(i: u32) -> vec2<f32> {
    // two triangles: (0, 0) (1, 0) (1, 1), (0, 0) (1, 1) (0, 1)
    switch (i) {
        case 0u, 3u: { return vec2<f32>(0.0, 0.0); }
        case 1u: { return vec2<f32>(1.0, 0.0); }
        case 2u, 4u: { return vec2<f32>(1.0, 1.0); }
        default: { return vec2<f32>(0.0, 1.0); }
    }
}

@vertex
fn vs_quad(q: QuadIn, @builtin(vertex_index) i: u32) -> QuadOut {
    let c = corner(i);
    let p = mix(q.rect.xy, q.rect.zw, c);
    var out: QuadOut;
    out.clip = vec4<f32>(p.x / screen.size.x * 2.0 - 1.0, 1.0 - p.y / screen.size.y * 2.0, 0.0, 1.0);
    out.uv = mix(q.uv.xy, q.uv.zw, c);
    out.color = q.color;
    return out;
}

@fragment
fn fs_quad(in: QuadOut) -> @location(0) vec4<f32> {
    return textureSample(tex, samp, in.uv) * in.color;
}

struct JointIn {
    @location(0) position: vec3<f32>,
    @location(1) color: vec4<f32>,
};

struct JointOut {
    @builtin(position) clip: vec4<f32>,
    @location(0) color: vec4<f32>,
};

@vertex
fn vs_joint(j: JointIn, @builtin(vertex_index) i: u32) -> JointOut {
    var out: JointOut;
    let p = screen.view_proj * vec4<f32>(j.position, 1.0);
    let c = corner(i) * 2.0 - 1.0;
    // the square's half side in pixels, in clip units at the joint's depth
    out.clip = p + vec4<f32>(c * screen.size.z * 2.0 / screen.size.xy * p.w, 0.0, 0.0);
    out.color = j.color;
    return out;
}

@fragment
fn fs_joint(in: JointOut) -> @location(0) vec4<f32> {
    return in.color;
}
