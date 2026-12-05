#version 330

uniform vec2 size, offset, orbit;
uniform mat2 diskView;
uniform float seconds, ignition, duration, shakeDuration;
uniform sampler3D grain;
uniform sampler2D desktop;
uniform bool hasDesktop;
out vec4 pixel;

float bell(float x) { return exp(-x*x); }
float noise3(vec3 p) {
    vec3 f = fract(p);
    vec3 uv = floor(p) + f*f*(3.0 - 2.0*f);
    return texture(grain, (uv + 0.5) / 64.0).r;
}
float clouds(vec3 p) {
    return 0.53 * noise3(p) + 0.27 * noise3(2.04*p + 11.2)
         + 0.14 * noise3(4.13*p + 3.9) + 0.06 * noise3(8.31*p - 19.0);
}

vec3 galaxy(vec2 p, float height) {
    float tilt = length(diskView[1]);
    float slope = sqrt(1.0 - tilt*tilt);
    float h = height*length(orbit);
    vec2 projected = inverse(diskView)*p;
    float depthScale = (1.0 - 0.78*h/tilt) / (1.0 + 0.78*projected.y*slope);
    vec2 plane = projected*depthScale + vec2(0.0, h*slope/tilt);
    vec2 q = inverse(mat2(orbit.x, orbit.y, -orbit.y, orbit.x)) * plane;
    float r = length(q);
    if (r > 1.65) return vec3(0);
    vec3 material = vec3(q * 5.4, 12.8 + height*6.0);
    float billow = clouds(material);
    float dust = clouds(material * 3.7 + 2.1 * billow);
    float phase = atan(q.y, q.x) - 2.8 * log(1.0 + 3.7*r);
    phase += (billow - 0.5) * 0.48;
    float arm = sin(phase);
    float rim = 1.0 - smoothstep(0.83, 1.42, r);
    float gas = bell(arm / 0.47) * rim * exp(-0.78*r*r);
    float strand = bell((arm - 0.17 + 0.23*(dust - 0.5)) / 0.105);
    float darkLane = 1.0 - 0.85 * bell((arm + 0.17) / 0.105) * smoothstep(0.18, 0.60, billow);
    vec3 blue = mix(vec3(0.065, 0.105, 0.32), vec3(0.36, 0.66, 1.32), smoothstep(0.28, 0.79, dust));
    float knots = smoothstep(0.59, 0.77, billow) * smoothstep(0.43, 0.77, dust);
    vec3 gasLight = gas * darkLane * (blue * (0.3 + 0.85*billow + 0.35*strand)
                                    + vec3(1.90, 0.24, 0.48) * knots);
    vec3 disk = vec3(0.13, 0.10, 0.24) * exp(-3.1*r*r) * rim * (0.45 + billow);
    vec3 bulge = vec3(1.52, 0.59, 0.17) * exp(-6.5*r) + vec3(3.3, 2.9, 2.1) * exp(-22.0*r);
    return (gasLight + disk + bulge) * clamp(1.0 + 0.85*plane.y, 0.50, 1.55);
}

vec3 shock(vec2 p, float age) {
    float r = length(p);
    float spread = 1.0 - exp(-2.55*age);
    float radius = 0.90 * spread + 0.012;
    vec2 q = p / radius;
    float fog = clouds(vec3(q*3.0, 7.0 + 0.21*age));
    float edge = r - radius * (0.96 + 0.12*fog);
    float front = bell(edge / (0.004 + 0.014*spread));
    float wake = bell((edge + 0.08*radius) / (0.012 + 0.12*radius));
    return (vec3(0.22, 0.42, 0.73)*front + vec3(0.46, 0.11, 0.34)*wake*fog)
         * (0.28 + fog) * exp(-3.6*age);
}

void main() {
    vec2 uv = gl_FragCoord.xy / size;
    vec2 p = (gl_FragCoord.xy - 0.5*size) / min(size.x, size.y);
    float r = length(p);
    float age = max(0.0, seconds - ignition);
    float charge = clamp(seconds / ignition, 0.0, 1.0);
    float fade = smoothstep(0.0, 0.24, seconds) * (1.0 - smoothstep(duration-1.45, duration, seconds));
    float blast = smoothstep(0.0, 0.055, age);
    float flash = blast * exp(-5.0*age);
    vec3 light = vec3(0.0);
    if (age < 0.18) {
        light += (0.22*galaxy(p,-0.065) + 0.53*galaxy(p,0.0) + 0.25*galaxy(p,0.065))
               * (1.0 - smoothstep(0.0, 0.18, age));
    }
    if (age > 0.0) {
        light += shock(p, age) * blast;
        light += vec3(3.7, 2.7, 2.0) * flash * exp(-r / (0.07 + 0.12*flash));
    }
    float star = 0.35 * pow(charge, 7.0) * exp(-12.0*age) + flash;
    float rays = exp(-abs(p.y + 0.035*p.x)*440.0 - abs(p.x)*8.5)
               + 0.31 * exp(-abs(p.x - 0.33*p.y)*470.0 - abs(p.y)*19.0);
    light += vec3(1.0, 0.83, 0.72) * star * rays;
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
