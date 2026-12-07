uniform sampler3D grain;

const float CAMERA_PERSPECTIVE = 1.10;
const vec3 GALAXY_BOUNDS = vec3(1.48, 1.48, 0.81);
const vec3 DEEP_BLUE = vec3(0.16, 0.43, 1.0);
const vec3 ICE_BLUE = vec3(0.67, 0.87, 1.0);

struct GalaxyRay {
    vec3 origin, direction;
    float farSide, nearSide;
};

float bell(float x) { return exp(-x*x); }
float noise3(vec3 p) {
    vec3 f = fract(p);
    vec3 uv = floor(p) + f*f*(3.0 - 2.0*f);
    return textureLod(grain, (uv + 0.5) / 64.0, 0.0).r;
}

mat2 rotation2(vec2 direction) {
    return mat2(direction.x, direction.y, -direction.y, direction.x);
}

GalaxyRay galaxyRay(vec2 p, mat2 view, float scale, vec3 bounds) {
    float tilt = length(view[1]);
    float slope = sqrt(max(0.0, 1.0 - tilt*tilt));
    vec2 screen = transpose(rotation2(view[0])) * p / scale;
    vec2 perspective = -CAMERA_PERSPECTIVE * scale * screen;
    vec3 origin = vec3(screen.x, tilt*screen.y, -slope*screen.y);
    vec3 direction = vec3(perspective.x, tilt*perspective.y + slope, -slope*perspective.y + tilt);
    vec3 o = origin / bounds;
    vec3 d = direction / bounds;
    float a = dot(d,d);
    float b = dot(o,d);
    float discriminant = b*b - a*(dot(o,o)-1.0);
    float halfSpan = sqrt(max(0.0, discriminant))/a;
    return GalaxyRay(origin, direction, -b/a - halfSpan, -b/a + halfSpan);
}

vec2 galaxyDensity(vec3 pos, mat2 unspin, float drift) {
    vec2 q = unspin * pos.xy;
    float r = length(q);
    float angle = atan(q.y, q.x);
    float armAngle = angle - drift;
    float phase = 3.0*(armAngle-2.5*log(1.0+6.90*r));
    // Las crestas dan vueltas alrededor de cada brazo y separan sus zonas densas.
    float ridge = 0.17*sin(10.0*r-3.0*armAngle) + 0.08*cos(15.0*r+5.0*armAngle);
    float warp = r*(0.16*sin(3.0*angle) + ridge);
    float height = pos.z-warp;
    float gas = noise3(vec3(q*15.0, height*13.0) + 12.8);
    float across = sin(phase + 2.7*height + 0.48*(gas-0.5));
    float arm = bell(across/0.38);
    float thickness = mix(0.32, 0.15 + 0.055*cos(9.0*r-6.0*angle), smoothstep(0.1, 0.95, r));
    float disk = bell(height/thickness) * (1.0-smoothstep(0.72,1.41,r));
    float dust = disk*arm*(0.21+0.98*smoothstep(0.09,0.84,gas));
    float core = bell(length(pos*vec3(1,1,1.35))/0.24);
    return vec2(dust, core);
}

float opticalDensity(vec2 density) {
    return dot(density, vec2(5.5, 0.7));
}
