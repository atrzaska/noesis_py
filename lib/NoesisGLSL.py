"""The preview's shaders (GLSL 1.20, the GL 2.1 context pygame opens), a port of openoesis-gui's
preview.wgsl, itself ported from Noesis' GL renderer (noegl_opengl.dll). Each mesh takes one of
the paths NoesisShading.meshShading picks:

- PATH_FIXED: GL fixed-function lighting, per vertex: the default GL material (ambient 0.2,
  diffuse 0.8, no specular) under the model's two lights, whose ambient and diffuse colours the
  renderer multiplies by the material's diffuse colour; times the texture (GL_MODULATE).
- PATH_UNLIT: the material's diffuse colour (or the vertex colours) times the texture.
- PATH_PPL: the per-pixel lighting shader (the fragment program generated from the renderer's
  first token table, "#version 120" with mBnrf), ported as fs_ppl.
- PATH_PBR: the PBR shader (the "#version 130" fragment program), ported as fs_pbr.
- PATH_BASIC: NMATFLAG_BASICBLEND's shader, unlit (texture * diffuse * vertex colours).

Noesis builds its shaders from tokens, each kept or dropped by bits of a 64-bit feature mask; here
each (path, mask) is compiled once with the mask as preprocessor constants (`ON(lo, hi)`: the
bits lo of the low and hi of the high 32 bits are set), as Noesis does. The viewer's switches
(material features off, the view mode, shadows; not in Noesis, their defaults render as Noesis
does) are uniforms.
"""
from NoesisShading import PATH_FIXED, PATH_UNLIT, PATH_PPL, PATH_PBR, PATH_BASIC

#: texture units of the samplers
UNITS = {"uTex": 0, "uNrm": 1, "uSpec": 2, "uMask": 3, "uOccl": 4, "uEnv": 5, "uIrrad": 6, "uLut": 7,
         "uShadowMap": 8}
#: the generic vertex attribute of the tangents (xyz, bitangent sign)
TANGENT_ATTRIB = 6

# view modes (the 0 key) and the views' names
VIEW_FINAL, VIEW_NORMALS, VIEW_SHADOW, VIEW_LIGHTING, VIEW_ALBEDO, VIEW_CLAY = range(6)

COMMON = """
#define PATH_FIXED %d
#define PATH_UNLIT %d
#define PATH_PPL %d
#define PATH_PBR %d
#define PATH_BASIC %d
#define ON(lo, hi) (((MASK_LO & (lo)) == (lo)) && ((MASK_HI & (hi)) == (hi)))
#define VIEW_FINAL 0.0
#define VIEW_NORMALS 1.0
#define VIEW_SHADOW 2.0
#define VIEW_LIGHTING 3.0
#define VIEW_ALBEDO 4.0
#define VIEW_CLAY 5.0

varying vec3 vNormal;
varying vec2 vUV;
// uv1 (the lightmap uvs), uv2 (the first uvs; noesis_py has no third set)
varying vec4 vNUV;
varying vec4 vColor;
varying vec3 vTangent;
varying vec3 vBitangent;
varying vec3 vWorld;
// the fixed-function path's lit (or unlit) vertex colour
varying vec4 vLit;

// mMtlDiffuse; the fixed-function path's material colour
uniform vec4 uDiffuse;
// x: alpha test (discard below; 0 off), y: fixed-function ambient term, z: fixed-function
// diffuse scale, w: discard fully transparent fragments (the default blend)
uniform vec4 uParams;
// x: the mesh draws vertex colours, y: vertex colours times the diffuse
// (NMATFLAG2_VCOLORMATDIFFUSE)
uniform vec4 uBits;
// light positions (model space, w 1)
uniform vec4 uLposA;
uniform vec4 uLposB;
// material features switched off (the O and 3-9 keys): occlusion, normal maps, specular,
// vertex colours; rim, transparency, ambient, gamma
uniform vec4 uOffA;
uniform vec4 uOffB;
// x: view mode, y: textures on, z: shadows on, w: shadow normal offset (world units)
uniform vec4 uView;
// world-space camera position (mViewpos) and axes, for mRimViewPos
uniform vec3 uEye;
uniform vec3 uCamRight;
uniform vec3 uCamUp;
uniform vec3 uCamFwd;
// the shadow map's light view-projection and one texel (uv)
uniform mat4 uLightVP;
uniform float uShadowTexel;

bool offOcclusion() { return uOffA.x > 0.5; }
bool offNormalMaps() { return uOffA.y > 0.5; }
bool offSpecular() { return uOffA.z > 0.5; }
bool offVertexColors() { return uOffA.w > 0.5; }
bool offRim() { return uOffB.x > 0.5; }
bool offTransparency() { return uOffB.y > 0.5; }
bool offAmbient() { return uOffB.z > 0.5; }
bool offGamma() { return uOffB.w > 0.5; }

vec3 safeNormalize(vec3 v) {
    float l = length(v);
    return l > 0.0 ? v / l : v;
}
""" % (PATH_FIXED, PATH_UNLIT, PATH_PPL, PATH_PBR, PATH_BASIC)

VERTEX = """
attribute vec4 aTangent;

// GL fixed-function lighting of one vertex: two point lights, default material
vec4 fixedLight(vec3 p, vec3 n) {
    vec3 l1 = safeNormalize(uLposA.xyz - p);
    vec3 l2 = safeNormalize(uLposB.xyz - p);
    float d = max(dot(n, l1), 0.0) + max(dot(n, l2), 0.0);
    vec3 c = uDiffuse.rgb * (uParams.y + uParams.z * d);
    // the lit alpha is the GL material's diffuse alpha (1)
    return vec4(clamp(c, 0.0, 1.0), 1.0);
}

void main() {
    vec4 p = gl_Vertex;
    vec3 n = gl_Normal;
    vec3 t = aTangent.xyz;
    gl_Position = gl_ModelViewProjectionMatrix * vec4(p.xyz, 1.0);
    vNormal = n;
    vUV = gl_MultiTexCoord0.xy;
    vNUV = vec4(gl_MultiTexCoord1.xy, gl_MultiTexCoord2.xy);
    vColor = gl_Color;
    if (offVertexColors()) {
        vColor = vec4(1.0);
    }
    if (uBits.y > 0.5) {
        vColor = gl_Color * uDiffuse;
    }
    vTangent = t;
    // bitangent = cross(normal, tangent) * w
    vBitangent = cross(n, t) * (aTangent.w < 0.0 ? -1.0 : 1.0);
    vWorld = p.xyz;
#if PATH == PATH_FIXED
    vLit = fixedLight(p.xyz, safeNormalize(n));
#elif PATH == PATH_BASIC
    // the basic blend shader: mMtlDiffuse times the vertex colours
    vLit = uDiffuse;
    if (uBits.x > 0.5) {
        vLit = uDiffuse * gl_Color;
    }
#else
    if (uBits.x > 0.5 && !offVertexColors()) {
        // vertex colours replace the material colour (glColorPointer)
        vLit = vColor;
    } else {
        vLit = uDiffuse;
    }
#endif
}
"""

FRAGMENT = """
uniform sampler2D uTex;
uniform sampler2D uNrm;
uniform sampler2D uSpec;
uniform sampler2D uMask;
uniform sampler2D uOccl;
uniform samplerCube uEnv;
uniform samplerCube uIrrad;
uniform sampler2D uLut;
uniform sampler2DShadow uShadowMap;

// mMtlSpec: specular rgb, then the exponent (PPL) or the fresnel scale (PBR)
uniform vec4 uSpecColor;
uniform vec4 uL1clrdif;
uniform vec4 uL2clrdif;
uniform vec4 uL1clramb;
uniform vec4 uL2clramb;
uniform vec4 uL1expon;
uniform vec4 uL2expon;
uniform vec4 uEnvm;
// x: mip count of the (prefiltered) environment map
uniform vec4 uEnvInfo;
uniform vec4 uRimClr;
// rim offset in view axes (xyz)
uniform vec4 uRimOfs;
uniform vec4 uRimPowWid;
uniform vec4 uRoughMetal;
uniform vec4 uBrdfClamp;
uniform vec4 uAniso;
uniform vec4 uEnvUVWScale;
uniform vec4 uOcclScale;
uniform vec4 uBnrf;
uniform mat4 uSwizzle;

const float G_PI = 3.1415926535;
const float G_VERY_TINY = 0.00001;

float sat1(float v) { return clamp(v, 0.0, 1.0); }
float dpSat3(vec3 a, vec3 b) { return clamp(dot(a, b), 0.0, 1.0); }
float dpMax(vec3 a, vec3 b) { return max(0.0, dot(a, b)); }

bool shadowsOn() { return uView.z > 0.5; }

// how much of the first light reaches `world` (1 lit, 0 in shadow): 3x3 PCF of the shadow map,
// looked up a little off the surface along its normal against acne. The normal offset goes
// towards the light: a normal facing away (double-sided cloth, a back face) would push the
// lookup behind the surface into its own shadow. The light's depth grows along its view's z.
float shadowAt(vec3 world, vec3 n) {
    vec3 off = safeNormalize(n);
    vec3 zAxis = vec3(uLightVP[0].z, uLightVP[1].z, uLightVP[2].z);
    if (dot(off, zAxis) > 0.0) {
        off = -off;
    }
    vec4 p = uLightVP * vec4(world + off * uView.w, 1.0);
    vec3 ndc = p.xyz / p.w;
    vec2 uv = ndc.xy * 0.5 + 0.5;
    float z = ndc.z * 0.5 + 0.5;
    if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0 || z > 1.0) {
        return 1.0;
    }
    float lit = 0.0;
    for (int y = -1; y <= 1; y++) {
        for (int x = -1; x <= 1; x++) {
            lit += shadow2D(uShadowMap, vec3(uv + vec2(float(x), float(y)) * uShadowTexel, z)).r;
        }
    }
    return lit / 9.0;
}

// the fixed-function and clay colours lit per vertex: darkened in shadow
vec3 shadowed(vec3 c, vec3 world, vec3 n) {
    return c * mix(0.55, 1.0, shadowAt(world, n));
}

vec4 normalColor(vec3 n) {
    return vec4(safeNormalize(n) * 0.5 + 0.5, 1.0);
}

vec4 texToLinear(vec4 c) {
    return vec4(pow(c.rgb, vec3(2.2)), c.a);
}

vec4 convertToGamma(vec4 c) {
    return vec4(pow(max(c.rgb, vec3(0.0)), vec3(1.0 / 2.2)), c.a);
}

float attenuationInverseSquare(vec3 fragPos, vec3 lightPos, float radiusSq) {
    vec3 d = fragPos - lightPos;
    float atten = min(max(1.0 - dot(d, d) / radiusSq, 0.0), 1.0);
    return atten * atten;
}

// a normal map texel to a tangent-space normal (convert_normal / normal_derive_z)
vec3 convertNormal(vec4 clr) {
    vec3 nrm = clr.xyz;
#if ON(0x1, 0)
    nrm = clr.wyz;
#endif
#if ON(0x4, 0)
    return normalize(nrm * 2.0 - 1.0);
#else
    vec2 xy = nrm.xy * 2.0 - 1.0;
    float nrmz = dpSat3(vec3(xy, 0.0), vec3(xy, 0.0)) * -1.0 + 1.0;
    return vec3(xy, sqrt(nrmz));
#endif
}

// x along the tangent, y along the bitangent (negated with NMATFLAG_NORMALMAP_FLIPY)
vec3 transformTangentNormal(vec3 n, vec3 vnormal, vec3 vtan, vec3 vbitan) {
    float y = n.y;
#if ON(0x4000, 0)
    y = -n.y;
#endif
    return normalize(n.z * vnormal + n.x * vtan + y * vbitan);
}

vec3 rimViewPos() {
    return uEye + uCamRight * uRimOfs.x + uCamUp * uRimOfs.y + uCamFwd * uRimOfs.z;
}

vec4 getRimColor(vec3 wnormal, vec3 vertpos) {
    vec3 rimVec = normalize(rimViewPos() - vertpos);
    float rd = 1.0 - sat1(dot(wnormal, rimVec) + uRimPowWid.z);
    rd = sat1(pow(sat1(rd * uRimPowWid.y), uRimPowWid.x));
    return vec4(rd) * uRimClr;
}

void vertexBasis(out vec3 vnormal, out vec3 vtan, out vec3 vbitan) {
    vnormal = safeNormalize(vNormal);
#if ON(0x1000000, 0)
    vtan = vnormal;
    vbitan = vnormal;
#else
    vtan = safeNormalize(vTangent);
    vbitan = safeNormalize(vBitangent);
#endif
}

#if PATH == PATH_PPL
// ---- the per-pixel lighting shader ----

vec4 getEnvColorPPL(vec3 wnormal, vec3 viewVec) {
    vec3 refl = reflect(-viewVec, wnormal);
#if ON(0x8000, 0)
    refl = vec3(refl.x, refl.y, -refl.z);
#endif
    vec4 s = textureCube(uEnv, refl);
#if ON(0x40, 0)
    if (!offGamma()) {
        s = texToLinear(s);
    }
#endif
    vec4 envSample = s * uEnvm;
    float fd = 1.0 - dpSat3(wnormal, viewVec) * uEnvm.a;
    return envSample * vec4(fd);
}

void lightDiffuseSpec(vec3 vpos, vec3 normal, vec3 vnormal, vec3 vtan, vec3 viewVec, vec3 lpos, vec4 lexpon,
                      vec4 specMap, out vec4 diffuse, out vec4 spec) {
    vec3 lightVec = normalize(lpos - vpos);
    vec3 halfAngle = normalize(viewVec + lightVec);
#if ON(0x800, 0)
    // NMATFLAG_BLENDEDNORMALS: blend the vertex normal's lighting in by mBnrf
    float ndl = dpSat3(normal, lightVec);
    float geoNdl = dpSat3(vnormal, lightVec);
    float ndh = pow(dpSat3(normal, halfAngle), lexpon.w);
    float geoNdh = pow(dpSat3(vnormal, halfAngle), lexpon.w);
    diffuse = uBnrf * vec4(geoNdl) + (1.0 - uBnrf) * vec4(ndl);
    spec = uBnrf * vec4(geoNdh) + (1.0 - uBnrf) * vec4(ndh);
#elif ON(0x8, 0)
    // NMATFLAG_KAJIYAKAY: hair, specular along the tangent shifted by the spec map alpha
    float l1 = dot(normal, lightVec);
    l1 = sat1(l1 * 0.9 + 0.1);
    diffuse = vec4(l1);
    vec3 vtnn = normalize(normal * specMap.aaa + vtan);
    float s1 = dot(vtnn, halfAngle);
    s1 = s1 * s1;
    s1 = sqrt(sat1(1.0 - s1));
    s1 = sat1(pow(s1, lexpon.w));
    spec = vec4(s1);
#else
    diffuse = vec4(dpSat3(normal, lightVec));
    spec = vec4(pow(dpSat3(normal, halfAngle), lexpon.w));
#endif
    spec = spec * specMap;
    spec = vec4(spec.rgb * lexpon.xyz, spec.a);
    diffuse = max(diffuse, vec4(0.0));
    spec = max(diffuse * spec, vec4(0.0));
}

vec4 fsPPL(vec4 difTexel, vec4 nrmTexel, vec4 specTexel, vec4 maskTexel, vec4 occlTexel) {
    vec4 dcal = difTexel;
#if ON(0x40, 0)
    if (!offGamma()) {
        dcal = texToLinear(dcal);
    }
#endif
#if ON(0x40000000, 0)
    dcal.a = maskTexel.r;
#endif
    if (uView.x == VIEW_LIGHTING) {
        dcal = vec4(vec3(1.0), dcal.a);
    }
#if ON(0x4000000, 0)
    if (!offOcclusion()) {
        vec4 occlusion = occlTexel;
#if !ON(0x10000000, 0)
        occlusion = occlTexel.rrra;
#endif
        dcal = vec4(dcal.rgb * occlusion.rgb, dcal.a);
    }
#endif
#if ON(0x80, 0)
    // NMATFLAG_VCOLORSUBTRACT: the vertex colours subtracted, unlit
    return vec4(dcal.xyz - vColor.xyz, dcal.a);
#endif
    vec3 vertpos = vWorld;
    vec3 vnormal, vtan, vbitan;
    vertexBasis(vnormal, vtan, vbitan);
    vec3 wnormal = vnormal;
#if !ON(0x1000000, 0)
    if (!offNormalMaps()) {
        wnormal = transformTangentNormal(convertNormal(nrmTexel), vnormal, vtan, vbitan);
    }
#endif
    if (uView.x == VIEW_NORMALS) {
        return normalColor(wnormal);
    }
    if (uView.x == VIEW_ALBEDO) {
        return dcal;
    }
    vec4 spec = specTexel;
#if ON(0x8, 0)
    spec.a = spec.a * 2.0 - 1.0;
#endif
#if ON(0x10, 0)
    dcal = dcal * vColor;
#endif
    vec3 viewVec = normalize(uEye - vertpos);
    vec4 d1, s1, d2, s2;
    lightDiffuseSpec(vertpos, wnormal, vnormal, vtan, viewVec, uLposA.xyz, uL1expon, spec, d1, s1);
    lightDiffuseSpec(vertpos, wnormal, vnormal, vtan, viewVec, uLposB.xyz, uL2expon, spec, d2, s2);
    float ambient = offAmbient() ? 0.0 : 1.0;
    vec4 l1Diffuse = d1 * vec4(uL1clrdif.rgb, 1.0) + uL1clramb * ambient;
    vec4 l2Diffuse = d2 * vec4(uL2clrdif.rgb, 1.0) + uL2clramb * ambient;
    vec4 l1Spec = s1;
    vec4 l2Spec = s2;
    if (offSpecular()) {
        l1Spec = vec4(0.0);
        l2Spec = vec4(0.0);
    }
    if (shadowsOn()) {
        // the first light's diffuse and specular, not its ambient
        float sh = shadowAt(vertpos, vnormal);
        l1Diffuse = d1 * vec4(uL1clrdif.rgb, 1.0) * sh + uL1clramb * ambient;
        l1Spec = l1Spec * sh;
    }
#if ON(0x20000, 0)
    float a1 = attenuationInverseSquare(vertpos, uLposA.xyz, uL1clrdif.a);
    l1Diffuse = vec4(l1Diffuse.rgb * a1, l1Diffuse.a);
    l1Spec = vec4(l1Spec.rgb * a1, l1Spec.a);
    float a2 = attenuationInverseSquare(vertpos, uLposB.xyz, uL2clrdif.a);
    l2Diffuse = vec4(l2Diffuse.rgb * a2, l2Diffuse.a);
    l2Spec = vec4(l2Spec.rgb * a2, l2Spec.a);
#endif
    vec4 lDiffuse = max(l1Diffuse, l2Diffuse) * dcal;
#if !ON(0x2000, 0)
    lDiffuse = clamp(lDiffuse, 0.0, 1.0);
#endif
    vec4 hack = lDiffuse + l1Spec + l2Spec;
#if ON(0x20, 0)
    if (!offRim()) {
        hack = hack + getRimColor(wnormal, vertpos);
    }
#endif
#if ON(0x2, 0)
    if (!offSpecular()) {
        hack = hack + getEnvColorPPL(wnormal, viewVec);
    }
#endif
#if ON(0x2000, 0)
    return vec4(hack.xyz, dcal.a);
#else
    vec4 outc = vec4(hack.xyz, dcal.a);
#if ON(0x40, 0)
    if (!offGamma()) {
        outc = convertToGamma(outc);
    }
#endif
    return outc;
#endif
}
#endif

#if PATH == PATH_PBR
// ---- the PBR shader ----

float distributionGGX(float nh, float roughness) {
    float a = roughness * roughness;
    float a2 = a * a;
    float d = (nh * a2 - nh) * nh + 1.0;
    return a2 / (G_PI * d * d);
}

float visibilitySmithGGX(float nl, float nv, float roughness) {
    float a = roughness * roughness;
    float smithV = nl * (nv * (1.0 - a) + a);
    float smithL = nv * (nl * (1.0 - a) + a);
    return 0.5 * (1.0 / max(smithV + smithL, G_VERY_TINY));
}

float fresnelSchlick(float vh) {
    float fc = pow(1.0 - vh, 5.0);
    return uSpecColor.a * fc + (1.0 - fc);
}

vec3 pbrModel1(vec3 diffColor, vec3 specColor, float roughness, vec3 normal, vec3 viewDir, vec3 lightDir, vec3 halfDir) {
    float nl = dpMax(normal, lightDir);
    float nh = dpMax(normal, halfDir);
    float nv = abs(dot(normal, viewDir)) + 1e-5;
    float vh = min(dpMax(viewDir, halfDir), 1.0);
    float gg = visibilitySmithGGX(nl, nv, roughness);
    float dd = distributionGGX(nh, roughness);
    vec3 f = fresnelSchlick(vh) * specColor;
    vec3 diffuse = diffColor * (1.0 / G_PI);
    vec3 specular = vec3(dd) * vec3(gg) * f;
    return (diffuse + specular) * vec3(nl);
}

vec3 cubeCoordPBR(vec3 c) {
#if ON(0x8000, 0)
    return c * uEnvUVWScale.xyz;
#else
    return c;
#endif
}

vec4 fsPBR(vec4 difTexel, vec4 nrmTexel, vec4 specTexel, vec4 maskTexel, vec4 occlTexel) {
    vec4 albedo = difTexel * uDiffuse;
    if (!offGamma()) {
        albedo = texToLinear(difTexel) * uDiffuse;
    }
    if (uView.x == VIEW_LIGHTING) {
        albedo = vec4(vec3(1.0), albedo.a);
    }
#if ON(0x40000000, 0)
    albedo.a = min(maskTexel.r * uDiffuse.a, 1.0);
#endif
    vec3 vertpos = vWorld;
    vec3 vnormal, vtan, vbitan;
    vertexBasis(vnormal, vtan, vbitan);
    vec4 nrmSample = vec4(0.0, 1.0, 0.0, 0.0);
    vec3 normal = vec3(0.0, 0.0, 1.0);
#if !ON(0x1000000, 0)
    if (!offNormalMaps()) {
        nrmSample = nrmTexel;
        normal = convertNormal(nrmSample);
    }
#endif
    vec4 spec = specTexel;
#if ON(0x2000000, 0)
    spec = texToLinear(spec);
#endif
#if ON(0x400000, 0)
    spec = uSwizzle * spec;
#endif
#if ON(0x10, 0)
    albedo = albedo * vColor;
#endif
    vec4 occlusion = vec4(1.0);
    if (!offOcclusion()) {
#if ON(0x14000000, 0)
        // NMATFLAG2_OCCL_ISLM: the occlusion map is a lightmap, multiplied into the albedo
        albedo = vec4(albedo.rgb * occlTexel.rgb, albedo.a);
#elif ON(0x24000000, 0)
        occlusion = occlTexel.bbba;
#elif ON(0x4000000, 0x40)
        occlusion = occlTexel.ggga;
#elif ON(0x4000000, 0)
        occlusion = occlTexel.rrra;
#endif
    }
    vec3 worldNormal = vnormal;
#if !ON(0x1000000, 0)
    if (!offNormalMaps()) {
        worldNormal = transformTangentNormal(normal, vnormal, vtan, vbitan);
    }
#endif
    if (uView.x == VIEW_NORMALS) {
        return normalColor(worldNormal);
    }
    if (uView.x == VIEW_ALBEDO) {
        return offGamma() ? albedo : convertToGamma(albedo);
    }
    vec3 viewDir = normalize(uEye - vertpos);
#if ON(0x200, 0)
    // anisotropy: rotate the tangent frame about the map normal
    float cs = uAniso.x;
    float sn = uAniso.y;
    mat3 tm = mat3(normal, vtan, vbitan);
    mat3 rot = mat3(vec3(1.0, 0.0, 0.0), vec3(0.0, cs, sn), vec3(0.0, -sn, cs));
    tm = tm * rot;
    vtan = tm[1];
    vbitan = tm[2];
#endif
    float roughnessSource = spec.a;
#if ON(0, 0x20)
    roughnessSource = nrmSample.b;
#elif ON(0x800001, 0)
    roughnessSource = nrmSample.r;
#elif ON(0x800000, 0)
    roughnessSource = nrmSample.a;
#elif ON(0x400, 0)
    roughnessSource = spec.g;
#endif
    float roughness = uRoughMetal.y + uRoughMetal.x * roughnessSource;
    roughness = max(roughness, 0.015);
    vec3 diffColor;
    vec3 specColor;
#if ON(0x100, 0)
    float metalnessSource = spec.g;
#if ON(0x500, 0)
    metalnessSource = spec.r;
#endif
    float metalness = uRoughMetal.w + uRoughMetal.z * metalnessSource;
    diffColor = albedo.rgb - albedo.rgb * vec3(metalness);
    specColor = mix(vec3(0.08), albedo.rgb, vec3(metalness));
    specColor = specColor * uSpecColor.rgb;
#if ON(0x1100, 0)
    specColor = specColor * spec.bbb;
#endif
#else
    vec3 specScaled = spec.rgb * uSpecColor.rgb;
#if ON(0x400, 0)
    vec4 specAndRefl = specScaled.rrrr;
#else
    vec4 specAndRefl = vec4(specScaled, max(max(specScaled.r, specScaled.g), specScaled.b));
#endif
    specColor = specAndRefl.rgb;
#if ON(0x8, 0)
    diffColor = albedo.rgb * (1.0 - specAndRefl.aaa);
#else
    diffColor = albedo.rgb;
#endif
#endif
#if ON(0, 0x4)
    // NMATFLAG2_CAVITY_PBR_BLUE
    specColor = specColor * spec.bbb;
#endif
    if (offSpecular()) {
        specColor = vec3(0.0);
    }
    vec3 lightDir1 = normalize(uLposA.xyz - vertpos);
    vec3 lightDir2 = normalize(uLposB.xyz - vertpos);
    vec3 halfDir1 = normalize(lightDir1 + viewDir);
    vec3 halfDir2 = normalize(lightDir2 + viewDir);
#if ON(0x200, 0)
    float hb1 = dot(halfDir1, vbitan);
    halfDir1 = normalize(halfDir1 - vbitan * vec3(hb1) * uAniso.zzz);
    float hb2 = dot(halfDir2, vbitan);
    halfDir2 = normalize(halfDir2 - vbitan * vec3(hb2) * uAniso.zzz);
#endif
    vec3 l1 = pbrModel1(diffColor, specColor * uL1expon.rgb, roughness, worldNormal, viewDir, lightDir1, halfDir1) * uL1clrdif.rgb;
    vec3 l2 = pbrModel1(diffColor, specColor * uL2expon.rgb, roughness, worldNormal, viewDir, lightDir2, halfDir2) * uL2clrdif.rgb;
#if ON(0x20000, 0)
    l1 = l1 * attenuationInverseSquare(vertpos, uLposA.xyz, uL1clrdif.a);
    l2 = l2 * attenuationInverseSquare(vertpos, uLposB.xyz, uL2clrdif.a);
#endif
    if (shadowsOn()) {
        l1 = l1 * shadowAt(vertpos, vnormal);
    }
    vec3 finalColor = l1 + l2;
#if ON(0x2, 0)
    vec3 irrad = textureCubeLod(uIrrad, cubeCoordPBR(worldNormal), 0.0).rgb;
#if ON(0x4000000, 0)
    irrad = mix(irrad, irrad * occlusion.rgb, uOcclScale.rgb);
#endif
    if (!offAmbient()) {
        finalColor = finalColor + diffColor * uEnvm.rgb * irrad;
    }
    vec3 worldRefl = reflect(-viewDir, worldNormal);
#if ON(0x200, 0)
    float rb = dot(worldRefl, vbitan);
    worldRefl = normalize(worldRefl - vbitan * vec3(rb) * uAniso.zzz);
#endif
    float level = 3.0 - 1.15 * log2(roughness);
    float targetLevel = max(uEnvInfo.x - 1.0 - level, 0.0);
    float nv = dpMax(worldNormal, viewDir);
    vec3 envSample = textureCubeLod(uEnv, cubeCoordPBR(worldRefl), targetLevel).rgb;
#if ON(0x10000, 0)
    envSample = pow(envSample, uEnvm.aaa);
#endif
    vec4 lut = texture2D(uLut, vec2(nv, roughness));
    if (!offSpecular()) {
        finalColor = finalColor + envSample * uEnvm.rgb * (specColor * lut.xxx + lut.yyy * uSpecColor.aaa);
    }
#else
    vec3 envColor = uEnvm.rgb;
#if ON(0x4000000, 0)
    envColor = mix(envColor, envColor * occlusion.rgb, uOcclScale.rgb);
#endif
    if (!offAmbient()) {
        finalColor = finalColor + diffColor * envColor;
    }
#endif
#if ON(0x20, 0)
    if (!offRim()) {
        finalColor = finalColor + getRimColor(worldNormal, vertpos).rgb;
    }
#endif
#if ON(0x2000, 0)
    return vec4(min(max(finalColor, vec3(0.0)), uBrdfClamp.xxx), albedo.a);
#else
    vec4 pbrOut = clamp(vec4(finalColor, albedo.a), 0.0, 1.0);
    return offGamma() ? pbrOut : convertToGamma(pbrOut);
#endif
}
#endif

// the uv sets the textures are looked up with (the first, or uv1 by NMATFLAG_*_UV1)
#if ON(0x80000, 0)
#define DIFFUSE_UV vNUV.xy
#else
#define DIFFUSE_UV vUV
#endif
#if ON(0x100000, 0)
#define NORMAL_UV vNUV.xy
#else
#define NORMAL_UV vUV
#endif
#if ON(0x200000, 0)
#define SPECULAR_UV vNUV.xy
#else
#define SPECULAR_UV vUV
#endif
#if ON(0xc000000, 0)
#define OCCLUSION_UV vNUV.xy
#else
#define OCCLUSION_UV vUV
#endif

void main() {
    if (uView.x == VIEW_SHADOW) {
        float lit = 1.0;
        if (shadowsOn()) {
            lit = shadowAt(vWorld, vNormal);
        }
        gl_FragColor = vec4(vec3(0.5 * lit), 1.0);
        return;
    }
    if (uView.x == VIEW_CLAY) {
        // either side of the surface: some meshes' normals point against their winding (a
        // dress's inner lining), which would go dark
        float ne = min(abs(dot(safeNormalize(vNormal), normalize(uEye - vWorld))), 1.0);
        vec3 clay = vec3(0.12 + 0.6 * ne);
        if (shadowsOn()) {
            clay = shadowed(clay, vWorld, vNormal);
        }
        gl_FragColor = vec4(clay, 1.0);
        return;
    }
    vec4 difTexel = texture2D(uTex, DIFFUSE_UV);
    if (uView.y < 0.5) {
        difTexel = vec4(1.0);
    }
    vec4 c;
#if PATH == PATH_PPL || PATH == PATH_PBR
    vec4 nrmTexel = texture2D(uNrm, NORMAL_UV);
    vec4 specTexel = texture2D(uSpec, SPECULAR_UV);
    vec2 opacUV = vUV;
#if PATH == PATH_PBR && ON(0x40000000, 0x8)
    opacUV = vNUV.xy;
#elif PATH == PATH_PBR && ON(0x40000000, 0x10)
    opacUV = vNUV.zw;
#elif PATH == PATH_PPL
    opacUV = DIFFUSE_UV;
#endif
    vec4 maskTexel = texture2D(uMask, opacUV);
    vec4 occlTexel = texture2D(uOccl, OCCLUSION_UV);
#if PATH == PATH_PBR
    c = fsPBR(difTexel, nrmTexel, specTexel, maskTexel, occlTexel);
#else
    c = fsPPL(difTexel, nrmTexel, specTexel, maskTexel, occlTexel);
#endif
#else
    if (uView.x == VIEW_NORMALS) {
        c = normalColor(vNormal);
    } else if (uView.x == VIEW_LIGHTING) {
        c = vec4(vLit.rgb, vLit.a * difTexel.a);
    } else if (uView.x == VIEW_ALBEDO) {
        c = difTexel;
    } else {
        c = vLit * difTexel;
    }
#if PATH == PATH_FIXED
    if (shadowsOn() && (uView.x == VIEW_FINAL || uView.x == VIEW_LIGHTING)) {
        c = vec4(shadowed(c.rgb, vWorld, vNormal), c.a);
    }
#endif
#endif
    if (offTransparency()) {
        gl_FragColor = vec4(c.rgb, 1.0);
        return;
    }
    if (c.a < uParams.x || (uParams.w > 0.5 && c.a <= 0.0)) {
        discard;
    }
    gl_FragColor = c;
}
"""

#: the shadow map pass: depth only; meshes whose texture alpha is drawn cut holes (hair cards,
#: lace) where it is below max(alpha test, 0.5)
SHADOW_VERTEX = """
#version 120
varying vec2 vUV;
uniform mat4 uLightVP;
void main() {
    gl_Position = uLightVP * vec4(gl_Vertex.xyz, 1.0);
    vUV = gl_MultiTexCoord0.xy;
}
"""

SHADOW_FRAGMENT = """
#version 120
varying vec2 vUV;
uniform sampler2D uTex;
uniform vec4 uDiffuse;
// x: alpha test, y: cut by the texture's alpha
uniform vec4 uParams;
void main() {
    if (uParams.y > 0.5) {
        float a = texture2D(uTex, vUV).a * uDiffuse.a;
        if (a < max(uParams.x, 0.5)) {
            discard;
        }
    }
    gl_FragColor = vec4(1.0);
}
"""


def sources(path, mask):
    """(vertex, fragment) GLSL of the mesh shader for a path and a feature mask."""
    header = "#version 120\n"
    if path == PATH_PBR:
        header += "#extension GL_ARB_shader_texture_lod : require\n"
    header += "#define PATH %d\n#define MASK_LO 0x%x\n#define MASK_HI 0x%x\n" % (
        path, mask & 0x7fffffff, (mask >> 32) & 0x7fffffff)
    return header + COMMON + VERTEX, header + COMMON + FRAGMENT


def variantKey(path, mask):
    """The shader a mesh needs: only the PPL and PBR paths depend on the mask (and the unlit
    paths and the fixed one share their code but not their vertex colour)."""
    return (path, mask if path in (PATH_PPL, PATH_PBR) else 0)
