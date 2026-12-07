#version 330

uniform vec2 size, offset, orbit;
uniform mat2 diskView;
uniform float seconds, ignition, duration, shakeDuration;
uniform sampler2D desktop;
uniform bool hasDesktop;
out vec4 pixel;

vec3 galaxy(vec2 p) {
    float scale = length(orbit);
    GalaxyRay ray = galaxyRay(p, diskView, scale, GALAXY_BOUNDS);
    if (ray.nearSide <= ray.farSide) return vec3(0);
    mat2 unspin = transpose(rotation2(orbit/scale));
    float drift = 0.145 * min(seconds, ignition);
    float stepSize = (ray.nearSide-ray.farSide)/24.0;
    vec3 light = vec3(0);
    float transmittance = 1.0;
    for (int i = 0; i < 24; ++i) {
        vec3 samplePos = ray.origin + ray.direction*(ray.nearSide - (float(i)+0.5)*stepSize);
        vec2 density = galaxyDensity(samplePos, unspin, drift);
        float litRidge = smoothstep(0.12, 0.86, density.x);
        vec3 armLight = mix(1.42*DEEP_BLUE, 3.1*ICE_BLUE, litRidge);
        light += transmittance * stepSize *
                 (density.x*armLight + density.y*2.65*ICE_BLUE);
        transmittance *= exp(-stepSize*opticalDensity(density));
    }
    return light;
}

vec3 shock(vec2 p, float age) {
    float spread = 1.0 - exp(-2.55*age);
    float radius = 0.62 * spread + 0.012;
    vec3 squash = vec3(1.16, 0.95, 0.80);
    GalaxyRay ray = galaxyRay(p, diskView, radius, 1.26*squash);
    float stepSize = (ray.nearSide - ray.farSide)/16.0;
    if (stepSize <= 0.0) return vec3(0);
    vec3 light = vec3(0);
    for (int i = 0; i < 16; ++i) {
        vec3 q = (ray.origin + ray.direction*(ray.nearSide-(float(i)+0.5)*stepSize))/squash;
        float fog = noise3(q*6.0 + vec3(4.1, 7.0 + age, 8.2));
        float edge = length(q) - (0.91 + 0.18*fog);
        float front = bell(edge/0.078);
        float wake = bell((edge+0.14)/0.19);
        light += stepSize * (1.22*ICE_BLUE*front + 1.35*DEEP_BLUE*wake*fog)
                 * smoothstep(0.22,0.72,fog) * (0.70 + 0.30*q.z);
    }
    return light * exp(-2.3*age);
}

void main() {
    vec2 uv = gl_FragCoord.xy / size;
    vec2 p = (gl_FragCoord.xy - 0.5*size) / min(size.x, size.y);
    float r = length(p);
    float age = max(0.0, seconds - ignition);
    float charge = clamp(seconds / ignition, 0.0, 1.0);
    float fade = smoothstep(0.0, 0.65, seconds) * (1.0 - smoothstep(duration-3.2, duration, seconds));
    float blast = smoothstep(0.0, 0.055, age);
    float flash = blast * exp(-5.0*age);
    vec3 light = vec3(0.0);
    if (age < 0.18) {
        light += galaxy(p)
               * (1.0 - smoothstep(0.0, 0.18, age));
    }
    if (age > 0.0) {
        if (age < 2.5) light += shock(p, age) * blast * (1.0-smoothstep(2.0,2.5,age));
        light += 3.8 * ICE_BLUE * flash * exp(-r / (0.07 + 0.12*flash));
    }
    float star = 0.70 * pow(charge, 15.0) * exp(-12.0*age) + flash;
    float rays = exp(-abs(p.y + 0.035*p.x)*440.0 - abs(p.x)*8.5)
               + 0.31 * exp(-abs(p.x - 0.33*p.y)*470.0 - abs(p.y)*19.0);
    light += ICE_BLUE * star * rays;
    vec3 rgb = (1.0 - exp(-1.3*light)) * fade;
    float veil = fade * (0.12 + 0.40*bell(r/0.66));
    float alpha = mix(veil, 1.0, max(rgb.r, max(rgb.g, rgb.b)));
    float shake = smoothstep(0.0, 0.045, age) * (1.0 - smoothstep(0.12, shakeDuration, age));
    if (hasDesktop && shake > 0.0) {
        vec2 src = (vec2(uv.x, 1.0 - uv.y) - 0.5) * (1.0 - 0.044*shake) + 0.5;
        src -= offset * shake / size;
        rgb += (1.0 - alpha) * shake * texture(desktop, clamp(src, 0.0, 1.0)).rgb;
        alpha += (1.0 - alpha) * shake;
    }
    pixel = vec4(rgb, alpha);
}
