#version 330

in vec2 local;
flat in float trail, sigma, strength;
flat in vec3 tint;
out vec4 pixel;

void main() {
    float along = local.x;
    float behind = max(0.0, -along);
    vec2 toStreak = vec2(along + clamp(-along, 0.0, trail), local.y);
    float d2 = dot(toStreak, toStreak) / (sigma*sigma);
    float taper = 1.0 - 0.77 * smoothstep(0.0, max(trail, 0.001), behind);
    float head2 = dot(local, local) / (sigma*sigma);
    float energy = (0.75*exp(-0.86*d2) + 0.11*exp(-0.20*d2)) * taper + 0.27*exp(-0.72*head2);
    float intensity = 1.0 - exp(-strength*energy);
    pixel = vec4(tint * intensity, intensity);
}
