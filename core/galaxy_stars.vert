#version 330

// Una instancia, una estrella. El mismo centro pasa de la espiral a la trayectoria balística.
in vec4 star;       // posición en el disco, altura sobre ese plano, brillo
in vec4 velocity;   // vector de eyección 3D, índice de color
in vec2 model;      // velocidad orbital y tono del modelo del juego
uniform mat2 diskView, previousView;
uniform vec2 size, orbit, previousOrbit;
uniform float seconds, ignition, duration, previousAge, previousSeconds;
out vec2 local;
flat out float trail, sigma, strength;
flat out vec3 tint;

vec3 positionAt(vec2 rotation, float age, float clock, mat2 view) {
    float drift = model.x * min(clock, ignition);
    vec2 plane = rotation2(rotation) * rotation2(vec2(cos(drift),sin(drift))) * star.xy;
    float warp = 0.16 * length(star.xy) * sin(3.0*(atan(star.y, star.x) + drift));
    float height = length(rotation) * (star.z + warp);
    float distance = 0.78 * (1.0 - exp(-1.48*age)) + 0.042*age;
    plane += velocity.xy * distance;
    height += velocity.z * distance;
    float tilt = length(view[1]);
    float slope = sqrt(1.0 - tilt*tilt);
    return vec3(view*plane - normalize(view[1])*height*slope, plane.y*slope + height*tilt);
}

float perspectiveScale(float z) {
    return 1.0 / max(0.54, 1.0 - CAMERA_PERSPECTIVE*z);
}

// La misma densidad que emite luz en el fondo absorbe la luz de cada estrella.
float starTransmittance(vec2 projected, float z) {
    float scale = length(orbit);
    GalaxyRay ray = galaxyRay(projected, diskView, scale, GALAXY_BOUNDS);
    float lengthInDust = max(0.0, ray.nearSide - max(z/scale, ray.farSide));
    float stepSize = lengthInDust/8.0;
    if (stepSize == 0.0) return 1.0;
    mat2 unspin = transpose(rotation2(orbit/scale));
    float drift = 0.145 * min(seconds, ignition);
    float opacity = 0.0;
    for (int i = 0; i < 8; ++i) {
        vec3 samplePos = ray.origin + ray.direction*(ray.nearSide-(float(i)+0.5)*stepSize);
        opacity += stepSize * opticalDensity(galaxyDensity(samplePos, unspin, drift));
    }
    return exp(-opacity);
}

void main() {
    float age = max(0.0, seconds - ignition);
    float burst = smoothstep(0.0, 0.18, age);
    float span = min(size.x, size.y);
    vec3 current = positionAt(orbit, age, seconds, diskView);
    vec3 previous = positionAt(previousOrbit, previousAge, previousSeconds, previousView);
    float depth = perspectiveScale(current.z);
    vec2 projected = current.xy * depth;
    vec2 head = projected * span;
    vec2 last = previous.xy * (perspectiveScale(previous.z) * span);
    vec2 motion = head - last;
    float speed = length(motion);
    vec2 axis = speed > 0.0001 ? motion / speed : vec2(1, 0);
    vec2 normal = vec2(-axis.y, axis.x);
    float flare = 1.0 + burst*(0.50 + 0.74*star.w);
    sigma = max(0.48, span*(0.00040 + 0.00094*star.w)*depth*flare);
    trail = min(speed, span*0.039);
    float extent = 4.3*sigma + 0.5;
    vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    local = vec2(mix(-trail-extent, extent, corner.x), mix(-extent, extent, corner.y));
    gl_Position = vec4(2.0*(head + local.x*axis + local.y*normal)/size, 0, 1);

    float ice = 0.24 + 0.58*model.y + 0.18*velocity.w;
    tint = mix(DEEP_BLUE, ICE_BLUE, ice);
    tint = mix(tint, vec3(0.90, 0.96, 1.0), 0.30*star.w*exp(-2.5*age));
    float fade = smoothstep(0.0, 0.65, seconds) * (1.0 - smoothstep(duration-3.2, duration, seconds));
    float cooling = exp(-age*(0.10 + 0.12*(1.0-star.w)));
    float visibility = age < 0.18 ? mix(starTransmittance(projected,current.z),1.0,burst) : 1.0;
    strength = fade * cooling * (0.18 + 0.78*star.w) * (1.0 + 1.20*burst)
             * depth * visibility;
}
