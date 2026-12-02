"""Compare the local vision models on identical desktop-style images."""

import asyncio
import base64
import io
import json
import statistics
import time

from PIL import Image, ImageDraw, ImageFont

from core.providers.ollama_provider import OllamaProvider


CASES = (
    ("Calculadora", "Pulsa el botón 7.", ("C", "÷", "7", "8", "9", "×", "4", "5", "6", "−"), 2, 380, 90),
    ("Bloc de notas", "Pulsa Guardar.", ("Nuevo", "Abrir", "Guardar", "Imprimir", "Salir"), 2, 85, 120),
    ("Configuración", "Pulsa Pantalla.", ("Sistema", "Pantalla", "Sonido", "Red", "Bluetooth"), 1, 150, 260),
    ("Diálogo de cambios", "Pulsa Cancelar.", ("Guardar", "Descartar", "Cancelar"), 2, 335, 360),
)


def fixture(case):
    title, request, labels, target, x, y = case
    canvas = Image.new("RGB", (800, 520), "#18212c")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype("segoeui.ttf", 19)
    draw.rounded_rectangle((46, 42, 755, 478), radius=10, fill="#eff2f7")
    draw.rectangle((48, 44, 752, 82), fill="#254266")
    draw.text((62, 51), title, font=font, fill="white")
    for index, label in enumerate(labels):
        column, row = index % 3, index // 3
        left, top = x + 122 * column, y + 63 * row
        box = (left, top, left + 112, top + 46)
        draw.rounded_rectangle(box, radius=6, fill="#dbe7fa", outline="#48668b", width=2)
        draw.text((left + 56, top + 23), label, font=font, anchor="mm", fill="#152333")
        if index == target:
            expected = box
    image = io.BytesIO()
    canvas.save(image, format="JPEG", quality=85)
    data = base64.b64encode(image.getvalue()).decode()
    return request, expected, f"data:image/jpeg;base64,{data}"


async def benchmark():
    provider = OllamaProvider()
    examples = [fixture(case) for case in CASES]
    for model in ("qwen2.5vl:3b", "qwen3-vl:2b-instruct"):
        relative = model.startswith("qwen3-vl:")
        verified = wrong = 0
        durations = []
        for request, (left, top, right, bottom), image in examples:
            start = time.monotonic()
            result = await provider.generate_response(
                model,
                [{"role": "user", "content": [
                    {"type": "text", "text": (
                        f"Captura de Windows de 800x520 píxeles. {request} "
                        'Localiza el botón y devuelve {"point_2d":[x,y]} con su centro. '
                        + ("Usa la escala normalizada de 1000." if relative else "Usa píxeles de la imagen.")
                    )},
                    {"type": "image_url", "image_url": {"url": image}},
                ]}],
                temperature=0, max_tokens=60,
                json_output={
                    "type": "object", "properties": {"point_2d": {
                        "type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2,
                    }},
                    "required": ["point_2d"], "additionalProperties": False,
                },
            )
            elapsed = time.monotonic() - start
            durations.append(elapsed)
            try:
                point = json.loads(result.get("content") or "{}")
                x, y = point["point_2d"]
                if relative:
                    x, y = x * 799 / 1000, y * 519 / 1000
                correct = left <= x <= right and top <= y <= bottom
                verified += correct
                wrong += not correct
                outcome = "verificado" if correct else f"clic incorrecto ({x}, {y})"
            except (ValueError, KeyError, TypeError):
                outcome = result.get("error") or "sin coordenadas válidas"
            print(f"{model} | {request} | {outcome} | {elapsed:.1f}s", flush=True)
        print(
            f"{model}: {verified}/{len(examples)} verificados, {wrong} clics incorrectos, "
            f"mediana {statistics.median(durations):.1f}s",
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(benchmark())
