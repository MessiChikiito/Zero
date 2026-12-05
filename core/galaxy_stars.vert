#version 330

// Una instancia, una estrella. El mismo centro pasa de la espiral a la trayectoria balística.
in vec4 star;       // posición en el disco, altura sobre ese plano, brillo
in vec4 velocity;   // vector de eyección 3D, índice de color
uniform mat2 diskView;
uniform vec2 size, orbit, previousOrbit;
uniform float seconds, ignition, duration, previousAge;
out vec2 local;
flat out float trail, sigma, strength;
flat out vec3 tint;

vec2 positionAt(vec2 rotation, float age) {
    vec2 plane = mat2(rotation.x, rotation.y, -rotation.y, rotation.x) * star.xy;
    float height = length(rotation) * star.z;
    float tilt = length(diskView[1]);
    float slope = sqrt(1.0 - tilt*tilt);
    float z = plane.y*slope + height*tilt;
    vec2 p = (diskView*plane - normalize(diskView[1])*height*slope) / (1.0 - 0.78*z);
    float distance = 0.74 * (1.0 - exp(-2.05*age)) + 0.085*age;
    float perspective = 1.0 / max(0.48, 1.0 - 0.40*distance*velocity.z);
    return p + velocity.xy * (distance * perspective);
}

void main() {
    float age = max(0.0, seconds - ignition);
    float burst = smoothstep(0.0, 0.18, age);
    float span = min(size.x, size.y);
    vec2 head = positionAt(orbit, age) * span;
    vec2 last = positionAt(previousOrbit, previousAge) * span;
    vec2 motion = head - last;
    float speed = length(motion);
    vec2 axis = speed > 0.0001 ? motion / speed : vec2(1, 0);
    vec2 normal = vec2(-axis.y, axis.x);
    float front = orbit.y*star.x + orbit.x*star.y + length(orbit)*star.z;
    float depth = mix(exp(1.6*front), 1.0 + 0.35*velocity.z, burst);
    float flare = 1.0 + burst*(0.50 + 0.74*star.w);
    sigma = max(0.48, span*(0.00040 + 0.00094*star.w)*depth*flare);
    trail = min(speed, span*0.039);
    float extent = 4.3*sigma + 0.5;
    vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    local = vec2(mix(-trail-extent, extent, corner.x), mix(-extent, extent, corner.y));
    gl_Position = vec4(2.0*(head + local.x*axis + local.y*normal)/size, 0, 1);

    float radius = length(star.xy);
    float warm = smoothstep(0.19, 0.32, 0.45 - radius*0.50 + (velocity.w - 0.5)*0.55);
    tint = mix(vec3(0.42, 0.65, 1.0), vec3(1.0, 0.74, 0.46), warm);
    vec3 ejecta = mix(vec3(0.38, 0.64, 1.0), vec3(1.0, 0.53, 0.21), smoothstep(0.46, 0.70, velocity.w));
    tint = mix(tint, ejecta, burst);
    tint = mix(tint, vec3(1.0, 0.97, 0.94), 0.32*star.w);
    float fade = smoothstep(0.0, 0.24, seconds) * (1.0 - smoothstep(duration-1.45, duration, seconds));
    float cooling = exp(-age*(0.20 + 0.25*(1.0-star.w)));
    strength = fade * cooling * (0.18 + 0.78*star.w) * (1.0 + 1.20*burst)
             * mix(exp(2.0*front), 1.0, burst);
}
