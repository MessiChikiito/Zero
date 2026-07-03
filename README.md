# 🧠 Motor de Asistente de IA Híbrido Modular: "ZERO"

¡Bienvenido! Este proyecto es una **arquitectura de software híbrida, modular y de alto rendimiento** escrita en **Python 3.10+**. Está diseñada específicamente para ejecutarse de forma ágil, actuando como el motor y núcleo cognitivo de tu asistente personal inteligente **ZERO** (anteriormente conocido como Jarvis).

**Zero** combina el potencial en la nube de la API oficial de **DeepSeek** con el control, privacidad y gratuidad de los Large Language Models locales a través de la API local de **Ollama**. Todo coordinado por un enrutador inteligente de alta fidelidad con **contingencia y fallback automatizado transparente**.

---

## 📂 Arquitectura del Sistema Modular

La base está dividida de forma quirúrgica para que cada módulo tenga una responsabilidad única y aislada:

```text
zero_base/
│
├── core/
│   ├── model_router.py       <-- Router central. Coordina switches, fallback y métricas.
│   └── providers/
│       ├── __init__.py
│       ├── deepseek_provider.py  <-- Conector a DeepSeek API (comercial, razonamiento, etc.).
│       └── ollama_provider.py    <-- Conector asíncrono a Ollama en localhost:11434.
│
├── memory/
│   ├── __init__.py
│   └── db.py                 <-- Persistencia SQLite. Almacenamiento unificado de la conversación.
│
├── tools/
│   ├── __init__.py
│   └── system.py             <-- Automatizaciones de Windows (subprocess, OS, lectura de archivos).
│
├── logs/
│   └── zero_system.log       <-- Historial rotativo de interacciones, latencias, tokens y fallbacks.
│
├── .env.example              <-- Plantilla de configuración e indicadores de conmutación.
├── config.py                 <-- Lector de entornos con validación estricta y perfiles activos.
├── llm.py                    <-- Wrapper de compatibilidad hacia atrás para importación heredada.
├── main.py                   <-- API Gateway FastAPI (Uvicorn) y endpoints multi-modelo.
├── requirements.txt          <-- Dependencias ligeras oficiales e inyecciones de entonación.
└── README.md                 <-- Esta guía maestra de desarrollo.
```

---

## 🛠️ Requisitos Previos

Asegúrate de contar con lo siguiente en tu sistema Windows/macOS/Linux:
1. **Python 3.10 o superior** (asegúrate de marcar la casilla "Add Python to PATH" en la instalación).
2. **Ollama instalado localmente** para habilitar los modelos locales gratuitos. Descárgalo desde [ollama.com](https://ollama.com/).
3. Una **clave de API de DeepSeek** (opcional para el modo híbrido en la nube). Consíguela en [DeepSeek Platform](https://platform.deepseek.com/).

---

## 🚀 Guía de Instalación de Ollama y Descarga de Modelos

Para dotar a **Zero** de cerebro local offline:

1. Descarga e instala el ejecutable de Ollama para tu sistema operativo.
2. Inicia la aplicación de Ollama. Sabrás que está activa porque aparecerá su icono (una llama) en la bandeja del sistema.
3. Abre una consola de terminal/comandos (CMD o PowerShell) y descarga/ejecuta los modelos que planeas usar con Zero:

   ```bash
   # Descargar e iniciar Qwen3 (u otros modelos ligeros recomendados como llama3 u qwen2.5)
  ollama pull qwen3:4b
   
   # O una versión más grande si tu tarjeta de video tiene suficiente VRAM (ej. 12GB+):
   ollama pull qwen3:8B
   ```

4. Asegúrate de que el servidor por defecto de Ollama responda correctamente visitando en la web de tu navegador: [http://localhost:11434](http://localhost:11434). Debería responder: `Ollama is running`.

---

## 🔧 Configuración Híbrida del `.env`

Crea o edita tu archivo `.env` utilizando la plantilla `.env.example`:

```bash
# Copia la plantilla
copy .env.example .env
```

Configura tus preferencias de modelo:

```env
# Define el proveedor activo por defecto ('ollama' o 'deepseek')
MODEL_PROVIDER=ollama
MODEL_NAME=qwen3:8b

# CONFIGURACIÓN DEL SISTEMA DE FALLBACK AUTOMÁTICO
# Si el canal principal (ej: deepseek) experimenta timeout o errores, el router
# conmuta inmediatamente al respaldo de Ollama local de forma invisible para el usuario.
PRIMARY_PROVIDER=deepseek
PRIMARY_MODEL=deepseek-chat

FALLBACK_PROVIDER=ollama
FALLBACK_MODEL=qwen3:8b

# API y Endpoints
DEEPSEEK_API_KEY=tu_verdadera_api_key_de_deepseek_aqui
OLLAMA_BASE_URL=http://localhost:11434
```

---

## 🛫 Levantando el Backend de Zero

## 🧪 Crear y activar el entorno virtual

Antes de instalar dependencias, crea un entorno virtual para aislar el proyecto del resto de Python en tu sistema.

### 1) Crear el entorno virtual

En la carpeta raíz del proyecto:

```bash
python -m venv venv

Con tu entorno virtual activo e instalados los requisitos (`pip install -r requirements.txt`), levanta la API local ejecutando:

```bash
python main.py
```

El servidor web correrá en [http://127.0.0.1:8000](http://127.0.0.1:8000).

---

## 🛠️ Interacciones de la API y Endpoints Clave

Zero expone endpoints optimizados para conmutación dinámica y salud global:

### 1. Obtener Estado de Red y Disponibilidad (`GET /health`)
Determina la salud física de la red, veracidad de tu API Key remota y el estado del demonio local de Ollama:

```bash
curl http://127.0.0.1:8000/health
```
*Respuesta:*
```json
{
  "asistente": "ZERO",
  "health": {
    "sqlite": "OK",
    "deepseek_api": "OK (Key Detectada)",
    "ollama_local": "OK (Servidor activo)"
  }
}
```

### 2. Listar Configuración del Ruteador (`GET /models`)
Obtén el modelo que está resolviendo en este momento y los modelos que tienes descargados listos para usar en Ollama local:

```bash
curl http://127.0.0.1:8000/models
```

### 3. Conmutador Dinámico en Tiempo Caliente (`POST /switch-model`)
Cambia el proveedor y cerebro del asistente en tiempo de ejecución de manera inmediata sin apagar o reiniciar los sockets de FastAPI:

```bash
curl -X POST http://127.0.0.1:8000/switch-model \
  -H "Content-Type: application/json" \
  -d '{"provider": "ollama", "model": "qwen3:14b"}'
```

---

## 🗄️ Compartición Única de Memoria

La base de datos SQLite persistente bajo `zero_memory.db` es **100% compartida**. 
No importa si conmutas en medio de una charla de **DeepSeek para razonar código** a **Qwen3 local para responder comandos confidenciales**. Zero mantendrá el hilo continuo de la interacción almacenando todo bajo la misma sesión en SQLite, garantizando una memoria a prueba de pérdidas de contexto.

---

## 🪵 Registro Diagnóstico de Operaciones y Fallback (`logs/`)

Todo suceso de latencia de red, volumen de tokens e incidencias de conmutación de fallback se registra detalladamente bajo la carpeta `logs/zero_system.log`.

**Ejemplo de flujo de fallback automático transparente:**
1. Un cliente envía un chat a Zero configurado en DeepSeek.
2. La API en la nube de DeepSeek devuelve un error `429 (Límite excedido)` o `401 (Saldo agotado)`.
3. El `ModelRouter` atrapa la excepción, escribe el suceso de error en los logs y delega de manera inmediata e imperceptible el prompt a Ollama local con `qwen3:8b`.
4. El usuario obtiene una respuesta en tiempo récord bajo contingencia sin experimentar caídas.

# 🚧 Hoja de Ruta Recomendada para ZERO

Una vez que el servidor esté funcionando correctamente y los modelos respondan, se recomienda avanzar en el siguiente orden.

## Fase 1: Validación de la Base

Objetivo: asegurar que la arquitectura funciona correctamente.

Checklist:

* [ ] El endpoint `/health` responde correctamente.
* [ ] El endpoint `/models` muestra los modelos disponibles.
* [ ] El endpoint `/chat` responde usando el modelo configurado.
* [ ] SQLite crea y guarda conversaciones.
* [ ] Los logs se generan correctamente.

Cuando estos cinco puntos funcionen, la base del sistema puede considerarse estable.

---

## Fase 2: Herramientas del Sistema

Objetivo: permitir que Zero interactúe con el ordenador.

Primeras herramientas recomendadas:

### Lectura de archivos

Permitir:

* Leer archivos de texto.
* Leer archivos JSON.
* Leer archivos Markdown.

### Exploración de carpetas

Permitir:

* Listar directorios.
* Buscar archivos.
* Obtener información básica de archivos.

### Apertura de aplicaciones

Permitir:

* Abrir calculadora.
* Abrir navegador.
* Abrir programas conocidos.

Estas herramientas deben registrarse dentro de `tools/system.py`.

---

## Fase 3: Tool Calling

Objetivo: permitir que el modelo decida cuándo usar herramientas.

Flujo esperado:

Usuario
↓
Modelo
↓
Solicitud de herramienta
↓
Ejecución local
↓
Resultado
↓
Modelo
↓
Respuesta final

En esta etapa Zero deja de ser únicamente un chatbot y comienza a actuar como un asistente.

---

## Fase 4: Memoria Avanzada

Objetivo: mejorar la capacidad de recordar información.

Posibles mejoras:

* Resúmenes automáticos de conversaciones largas.
* Memoria persistente por usuario.
* Memoria semántica.
* Búsqueda contextual.

Todavía no es necesario implementar bases vectoriales.

SQLite es suficiente para esta fase.

---

## Fase 5: Agentes

Objetivo: coordinar múltiples acciones automáticamente.

Ejemplos:

* Buscar archivos y analizarlos.
* Leer carpetas completas.
* Ejecutar secuencias de herramientas.
* Automatizar tareas repetitivas.

No implementar agentes antes de completar las fases anteriores.

---

## Fase 6: MCP

Objetivo: exponer herramientas mediante Model Context Protocol.

Ventajas:

* Compatibilidad con otros asistentes.
* Arquitectura modular.
* Integración futura con clientes externos.

Implementar únicamente cuando la capa de herramientas esté consolidada.

---

## Estado Actual del Proyecto

Si ya funcionan:

* FastAPI
* SQLite
* Ollama
* DeepSeek
* Router de modelos

Entonces ZERO se encuentra aproximadamente en un 35–40% de la arquitectura prevista.

La siguiente gran meta es implementar herramientas y tool calling.
