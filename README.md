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

Zero usa Ollama por defecto. Descarga los modelos si todavía no están instalados:

```powershell
ollama pull qwen3:1.7b
ollama pull qwen3-vl:2b-instruct
```

Para usar DeepSeek Flash 4.1 como respaldo remoto de texto, configura
`DEEPSEEK_API_KEY` en el archivo local `.env`. Para operar únicamente con
Ollama, deja la clave vacía o configura `FALLBACK_PROVIDER=none`.

---

## 🛫 Levantando el Backend de Zero

## 🧪 Crear y activar el entorno virtual

Antes de instalar dependencias, crea un entorno virtual para aislar el proyecto del resto de Python en tu sistema.

### 1) Crear el entorno virtual

En la carpeta raíz del proyecto:

```bash
python -m venv venv
```

> Si tu `python` viene de la Microsoft Store, Windows identifica el proceso como
> la app Python y muestra su logo en la barra de tareas. Con el Python de
> [python.org](https://www.python.org/downloads/) el overlay usa el logo de Zero.
> Puedes crear un entorno aparte con él y `zero.bat` lo preferirá solo:
>
> ```bat
> py -3.13 -m venv venv313
> venv313\Scripts\python.exe -m pip install -r requirements.txt
> ```

Con tu entorno virtual activo e instalados los requisitos (`pip install -r requirements.txt`), levanta la API local ejecutando:

```bash
python main.py
```

El servidor web correrá en [http://127.0.0.1:8000](http://127.0.0.1:8000).

### Instalación administrada (Windows)

Si no quieres crear el entorno a mano, ejecuta una vez en la carpeta del proyecto:

```powershell
.\install.ps1
```

Comprueba que haya un Python de python.org, crea `venv313`, instala
`requirements.txt`, registra la tarea **Zero** al iniciar sesión y crea los
accesos directos del escritorio y del menú Inicio. Es idempotente: `-Repair`
reinstala dependencias y `-NoShortcuts` omite los accesos directos.

`requirements.txt` fija la versión exacta de cada dependencia directa, así que una
instalación nueva reproduce el entorno que ya funciona en este equipo.

`.\uninstall.ps1` quita la tarea y los accesos directos, y conserva `venv313` y
tus ajustes; añade `-RemoveVenv` o `-RemoveSettings` para borrarlos también.

El mismo inicio automático se controla desde **Configuración → General → Inicio
con Windows**, que además avisa si la tarea apunta a otro Python o carpeta y
permite repararla desmarcando y volviendo a marcar.

### Diagnóstico y fallos

```bat
zero.bat doctor
```

Revisa de una pasada el intérprete, los archivos del proyecto, las dependencias,
la carpeta de ajustes, los registros, la API local, Ollama, el micrófono, la
tarea de inicio y si Zero está abierto, con semáforos `[ OK ]`, `[AVISO]` y
`[FALLA]` (también con `python zero_chat.py --doctor`).

Como Zero se lanza con `pythonw.exe` no tiene consola, así que cualquier fallo
de Python, de un hilo o de un callback de Tk se guarda con su pila en
`logs/zero_crash.log`, junto con las últimas órdenes y acciones del usuario. Los
fallos idénticos repetidos se resumen para no llenar el archivo.

---

## 🖥️ Overlay flotante (chat + control)

```bat
zero.bat
```

Abre una ventana flotante siempre arriba que se comunica con Zero. Si el
servidor no está corriendo, lo arranca solo (no necesitas abrir dos terminales).

- **Enter** envía · **Shift+Enter** salto de línea.
- **Ctrl+Alt+Z** oculta/muestra la ventana.
- En Windows, busca la **Z de Zero** en el área de notificación, dentro de `^`
  si está oculta. Un clic abre el chat. Con el botón derecho puedes abrir la
  configuración, las secuencias TAS, reiniciar Zero o salir. El icono también
  aparece con `zero.bat --background`.
- Cabecera: **pill CHAT/AGENT**, cámara (captura), medio círculo (transparencia),
  ⚙ (configuración), ⋮ (menú) y ✕ (cerrar).
- Arrastra por el encabezado para moverla y por la esquina inferior derecha para redimensionar.
- **Ctrl+rueda** sobre el chat cambia el tamaño del texto (70–160 %) y lo recuerda.
- La flecha del encabezado (o doble clic en la cabecera) **pliega la cabecera** a una
  barra fina para dejar más sitio al chat; se recuerda entre reinicios.
- Las ventanas se ajustan al **área útil** del monitor (sin quedar bajo la barra de
  tareas) y recuerdan tamaño y posición entre reinicios; si un monitor desaparece,
  se devuelven a la pantalla principal.

### Escalado y pantallas pequeñas

La interfaz se declara *per monitor DPI aware*: el texto se ve nítido al 125–150 %
y conserva su tamaño al mover la ventana entre monitores con escalas distintas.
Al cambiar de monitor, Zero reescala ventana, fuentes y estilos en ese momento
(vigila el DPI cada 800 ms) sin reiniciar. El arte de los canvas (cabecera,
banner de bienvenida, iconos) también se dibuja con la escala activa.
En **Configuración → Ventanas → Escala de la interfaz** puedes subir la escala
(100–150 %) sin tocar la resolución de Windows; se aplica al reiniciar.

Las pestañas de Configuración se desplazan con la rueda cuando no caben y las
pestañas **Panel de voz** y **Colores** se construyen solo al abrirlas, así que la
ventana aparece en menos de la mitad de tiempo. Los botones dibujados y los
controles ttk muestran un anillo de foco al navegar con Tab.

### Configuración (⚙)

El engranaje de la cabecera (también en el popup de voz) abre una sola ventana con:

- **Panel de voz**: elige la figura animada (12 estilos), simúlala y edita los
  12 colores del **indicador de voz** (figura, panel, bordes, textos y estados).
  Un selector de estado (Escucha, Pregunta, Éxito, Error) previsualiza cada
  modo con los mismos símbolos del indicador real («?», «✓» y «!»), y
  «Reiniciar color» devuelve el color seleccionado al del perfil. La paleta de
  la interfaz se edita aparte, en la pestaña **Colores**, así que cambiar una
  no altera la otra.
- **Colores**: perfil activo y los 15 colores de la interfaz (fondo, paneles,
  selección, texto, botones, burbujas y avisos) con su previsualización.
  Cada perfil guarda 27 colores: 12 del indicador y 15 de la interfaz. Las dos
  pestañas comparten el mismo perfil, así que «Guardar perfil» y «Aplicar y
  reiniciar» están disponibles en ambas.
- **Ventanas** aplica la misma opacidad al chat, al panel de voz, a los demás
  paneles y a sus desplegables, y ajusta la **escala de la interfaz**.

Al cambiar un color o de perfil, ambas previsualizaciones se actualizan en vivo.

- **Registro**: activa o desactiva el registro de actividad (`logs/zero_ui.log`) y
  el de llamadas al modelo (`logs/zero_system.log`). La traza de voz («Voz [...]»)
  se sigue guardando aunque el registro esté apagado.
- **Ver registros…**: visor con filtro, actualización automática y limpieza de
  cualquier `.log` de `logs/`. Los registros rotan solos (5 MB por archivo y tres
  copias `.1`–`.3`) y el visor lee solo el final del archivo, así que no se
  ralentiza aunque el registro crezca.
- **Frases de voz**: elige un comando (o escribe uno que Zero ya ejecute), edita
  sus frases alternativas y guarda. Se aplican al instante, sin reiniciar.
- **Probar una frase**: muestra qué comando ejecutaría lo que escribas.
- **Manos libres** (pestaña *Calibración de voz*): tras la primera activación Zero
  sigue escuchando sin repetir «Oye Zero»; el cuadro se queda abierto y se cierra
  al quedarse en silencio. Di «cancela» (o cierra el cuadro) para salir del modo.
- **Perfiles por app** (pestaña *Ventanas*): guarda, para la aplicación que tengas
  en primer plano, un volumen del sistema y si Zero debe silenciar sus avisos.
  Se aplica al cambiar de ventana.
- **Datos** reúne lo que Zero guarda en este equipo: la copia de seguridad, las
  conversaciones y la actividad.
  - **Copia de seguridad**: «Exportar ajustes…» guarda en un único `.zip` los
    perfiles de color, los ajustes de voz, las frases, la calibración acústica
    (muestras y perfiles), la vinculación de Discord, las secuencias TAS y los
    perfiles por app. «Importar ajustes…» los restaura en este u otro equipo:
    antes de sobrescribir guarda los actuales en `backups/`, solo copia archivos
    que la copia traiga y luego ofrece reiniciar Zero para aplicarlos. La pestaña
    **Calibración de voz** tiene además «Importar calibración de voz…», que
    restaura únicamente las muestras y los perfiles acústicos.
  - **Conversaciones**: guarda el chat en SQLite para buscarlo después («Ver
    historial…» con buscador y texto completo) y permite borrarlo. El chat se
    abre vacío: la conversación anterior queda solo en el historial.
  - **Actividad**: resumen de los últimos 30 días con órdenes, porcentaje de
    acierto, latencia media y las órdenes que más fallan (también se puede borrar).
- **Actualizaciones** (pestaña *General*): compara la copia local con el
  repositorio, lista los cambios nuevos y ofrece «Actualizar ahora» (solo si no
  hay cambios sin confirmar) y reiniciar Zero después.

La barra tiene ocho pestañas (Comandos de voz, Panel de voz, Colores, General,
Reproductor, Datos, Calibración de voz y Ventanas), abre a 980×860 y los textos
se reajustan al ancho de la ventana; el texto del chat también crece o se reduce
con el tamaño de la ventana.

El estado inferior muestra modelo, tokens y latencia de cada respuesta.

### Pruebas hechas sobre la interfaz

Ejecutadas pulsando/tecleando como un usuario (no por API):

| Prueba | Resultado |
|---|---|
| Píldora CHAT → AGENT | cambia y avisa "Modo agente: puede abrir apps…" |
| `espera a la ventana Opera hasta 3` + Enter | respuesta en la UI · estado `atajo:wait_for_window · 0,0s` |
| `abre https://example.com` + botón **Enviar** | `atajo:open_url_in_window · 1,2s` |
| `busca kesto en youtube` | `atajo`, abre resultados reales |
| `lista mis ventanas` | `deepseek-flash · 8303 tok · 4,1s` |
| `toma una captura` (agente + visión) | `19184 tok · 8,8s`, describió el escritorio |
| Botón cámara | abre ventana "Pantalla" con la captura del escritorio |
| Shift+Enter | inserta salto de línea; el mensaje sale con dos líneas |
| Ctrl+Alt+Z | oculta y vuelve a mostrar el overlay |
| Servidor caído + enviar | punto rojo y `Error: Sin conexión con ZERO (WinError 10061)`, botón vuelve a "Enviar" |

**Bug corregido:** `Ctrl+Alt+Z` no funcionaba porque `RegisterHotKey` se llamaba
en el hilo principal y `WM_HOTKEY` se entrega a la cola de *ese* hilo, que Tk
consume. Ahora el registro ocurre dentro del hilo que escucha.

Ojo: en modo agente, un mensaje ambiguo puede entenderse como una orden. Escribir
"linea uno / linea dos" hizo que el agente tecleara en un Bloc de notas abierto.
Por eso el prompt ahora prohíbe escribir en documentos ambiguos ("Sin título" o
con varias pestañas) y le pide abrir el suyo.

### Modelos locales y verificación

El chat de Zero usa un solo campo para conversar o pedir acciones. Puedes
seguir una conversación, pedir «abre Terraria en Steam» o usar «lee la página»
seguido de una URL. Las tareas activas muestran su progreso y el botón
**Detener**. Las capturas y la última evaluación están en el menú de opciones.

Los perfiles de texto usan Ollama con `qwen3:1.7b` por defecto. **DeepSeek
Flash 4.1** (`deepseek-flash`) es el único respaldo remoto de texto. Las
capturas se procesan en el equipo con `qwen3-vl:2b-instruct` por defecto.
Puedes repetir la comparación visual con `python benchmark_vision.py`.
El respaldo de capturas a la nube requiere `CLOUD_SCREEN_FALLBACK=1`.

Zero prefiere Playwright para la web y Windows UI Automation para los
controles de escritorio que la exponen. Los clics, arrastres y desplazamientos
del agente necesitan una captura reciente de la ventana activa. Después de
actuar, el agente debe citar una observación posterior para dar la tarea por
verificada.

`CONTROL_AUTONOMY=1` habilita las acciones del agente con las listas de
`CONTROL_ALLOWED_*`. Solo una tarea puede operar el escritorio a la vez.
**Ctrl+Shift+F8** cancela la espera del modelo y evita iniciar más acciones.
Una llamada de herramienta ya en curso puede tardar en terminar.
`/tools/execute` y `/control/execute` exigen token. Las peticiones de
agente desde un navegador u otro equipo también lo requieren.

Flujo típico para escritorio: observar → actuar → observar el resultado.


### Base de datos de juego (PvZ2)

El asistente guarda lo aprendido en dos capas consultables:

- `logs/pvz_lore.db` + `logs/pvz_lore.json`: plantas (coste, recarga, vida, daño,
  alcance, habilidad), zombis (vida, velocidad, counters), tiempos y mecánicas.
  Cada fila marca si el dato es `referencia`, `medido` u `observado`.
- `logs/pvz_db.json`: firmas visuales (histogramas HSV) de iconos, celdas vacías y
  sprites, para reconocer qué hay en el césped.

Herramientas para que el agente lo consulte:

- `pvz_lore(topic, query)` con `topic` en `plants|zombies|timings|mechanics|observations`.
- `pvz_knowledge()` para el resumen de plantas y la DB visual.

Los hechos clave también se guardan en la memoria del asistente (`zero_memory.db`).

### Datos del propio juego

Gardendless guarda su estado en
`%LOCALAPPDATA%\com.pvzge.game\EBWebView\Default\Local Storage\leveldb\`.
De ahí se extraen sin adivinar:

- `logs/pvz_catalog.json`: **205 plantas** con su id interno, medalla y progreso.
- `logs/pvz_loadout.json`: las 8 semillas equipadas (`memoryPlantChoose`).

`import_game_data()` en `tools/pvz_lore.py` los vuelca a las tablas
`plant_catalog` y `loadout` y corrige los nombres reales de los 8 huecos.

También se importan del guardado `levels` (**370** niveles con mundo, día y
progreso; 25 de Egipto) y `zombie_catalog` (**174** variantes por mundo), además
de las `observations` con cada resultado real de partida.

Temas de `pvz_lore(topic=...)`: `plants`, `zombies`, `timings`, `mechanics`,
`observations`, `catalog`, `loadout`, `levels`, `zombies_catalog`.

### Reconocimiento visual: que funciona y que no

Medido en local, **identificar especies por visión no es fiable**: 54,9 % de
acierto con línea base 53,5 % (acertar siempre la clase mayoritaria). Los
embeddings de `mobilenetv2-12.onnx` se parecen **0,97-0,99 entre clases
distintas**, así que no separan plantas. Queda descartado como fuente de decisión.

Lo que **sí** funciona es el detector binario vacío/ocupado, entrenado con los
pares `cell-*-before.png` / `cell-*-after.png` que deja cada plantación real
(véase `tools/pvz_cells.py`). Esa es la verdad limpia: el log no registra muertes
ni zombies, y por eso el 72 % de las celdas que marcaba "ocupadas" estaban vacías.

`pvz_teach` (DeepSeek como maestro) se conserva como utilidad, pero **no forma
parte del pipeline de decisión ni del entrenamiento**.

### Separación de zonas: cartas vs campo

`tools/vision_play.py` declara dos zonas disjuntas y valida que lo sean:

| Zona | Rango relativo | Uso |
|---|---|---|
| Cartas | x 0.355-0.700, y 0.010-0.235 | pulsar para elegir semilla |
| Campo | x 0.360-0.895, y 0.245-0.910 | plantar y medir textura de celda |

Entre ambas queda una franja muerta de **0.010** por la que no pasa ningún clic.
`layout_report()` comprueba que las 8 cartas caen en su zona y las 45 celdas en la
suya; `VisionPlayer` aborta al arrancar si la geometría es inválida y registra
cualquier clic bloqueado. Herramienta: `pvz_zonas()`.

### Estado exacto del juego por DevTools (sin visión)

`tools/pvz_devtools.py` lee el estado real del juego: soles, planta de cada celda
y zombies. Sin OCR y sin adivinar.

- El `--remote-debugging-port` pasado al `.exe` **no** se propaga a WebView2; hay
  que usar `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`.
- Motor Tauri + Cocos Creator; escena de partida `inGameScene`.
- Tablero: `Canvas/LawnCommon/squaresLower/Row<R>/Square<RC>`; la planta cuelga de
  `PlantPoint`. Los soles están en el rótulo `SunCount`.

Herramienta: `pvz_devtools(accion="state")`. Si DevTools no está abierto, el bot
sigue funcionando con el mapa de creencias y el detector binario.

### Entrenamiento local (sin API)

`pvz_cells` entrena una **regresión logística en numpy puro** (sin sklearn ni
onnxruntime) con las características textura, bordes, saturación y verde, y se
**reentrena automáticamente al terminar cada partida**. Medición actual: 33 pares,
**95,5 %** dejando un par fuera. Cada sesión añade pares y mejora el modelo.

`pvz_sessions()`/`VisionPlayer` guardan además los cooldowns reales por slot y
cada partida queda registrada en `logs/pvz_episodes.db` (`pvz_episodes()`).

`pvz_autotrain()` sigue disponible para el detector binario desde el log, pero su
reporte incluye ahora la línea base y una advertencia: esas etiquetas **no** sirven
para identificar especies.

| Hueco | id | Nombre | Coste |
|---|---|---|---|
| 1 | sunshroom | Sun-shroom | 25 |
| 2 | imitater | Imitater (copia otra planta) | 25 |
| 3 | cherry_bomb | Cherry Bomb | 150 |
| 4 | icebloom | Ice Bloom | 200 |
| 5 | ghostpepper | Ghost Pepper | 75 |
| 6 | megagatling | Mega Gatling | 450 |
| 7 | cactus | Cactus (todo el carril) | 175 |
| 8 | powerlily | Power Lily | 175 |

## 🛠️ Interacciones de la API y Endpoints Clave

Zero expone endpoints optimizados para conmutación dinámica y salud global:

### Control seguro del PC

Zero incluye una superficie de control separada bajo `/control`. Está protegida
por `Authorization: Bearer <CONTROL_API_TOKEN>` y escucha localmente por defecto.
Para habilitarla de forma remota, configura `HOST` a una interfaz concreta y usa
un token largo; expón el servicio únicamente detrás de HTTPS/VPN o un proxy
autenticado.

Configura `CONTROL_ALLOWED_FOLDERS`, `CONTROL_ALLOWED_APPS`,
`CONTROL_ALLOWED_WINDOWS` y `CONTROL_ALLOWED_DOMAINS` en `.env`.

### Cómo pedirle a Zero que lo haga

**Por API (lo más fiable).** Todos los endpoints requieren el token:

```powershell
$token = (Invoke-RestMethod http://127.0.0.1:8000/control/bootstrap-token).token
$h = @{ Authorization = "Bearer $token" }

function Control($tool, $args) {
  @{ tool_name = $tool; arguments = $args } | ConvertTo-Json -Depth 6 |
    Invoke-RestMethod http://127.0.0.1:8000/control/execute -Method Post `
      -Headers $h -ContentType 'application/json'
}

Control 'capture_screen' @{}
Control 'list_windows' @{}
Control 'open_allowed_app' @{ app = 'notepad.exe' }
Control 'focus_window' @{ title_contains = 'Notepad' }
Control 'move_window' @{ title_contains = 'Notepad'; x = 100; y = 100; width = 900; height = 600 }
Control 'type_text' @{ text = 'hola'; window_title_contains = 'Notepad'; confirmed = $true }
Control 'browser_navigate' @{ url = 'https://example.com' }
Control 'browser_click' @{ text = 'More information'; confirmed = $true }
Control 'browser_read' @{ max_chars = 2000 }
Control 'browser_close' @{}
```

**Por chat en lenguaje natural.** Usa `mode: "agent"` y nombra la herramienta:

```powershell
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" `
  -d '{\"message\":\"Usa capture_screen para ver mi pantalla\",\"mode\":\"agent\"}'
```

Zero reconoce además atajos en español: `captura`/`pantallazo`,
`lista las ventanas`, `abre youtube`, `abre la calculadora`, `abre el explorador`.

### Acciones que exigen `confirmed: true`

`write_allowed_file`, `close_window`, `dismiss_dialog`, `click`, `drag`,
`type_text`, `press_hotkey`, `browser_click` y `browser_type`. Sin ese campo
devuelven error y no ejecutan nada.

### Herramientas de interacción y sus detalles

| Herramienta | Detalle que importa |
|---|---|
| `type_text` | Enfoca la ventana destino por sí misma. `replace_all=true` selecciona todo y pega de forma atómica (evita texto duplicado). Usa el portapapeles para no perder caracteres con Unicode. En apps web hay que pasar `click_x`/`click_y` del campo: activar la ventana no devuelve el cursor al input. |
| `open_url_in_window` | Navega en una pestaña nueva de un navegador ya abierto (conserva la sesión). Verifica que la pestaña existe antes de pegar, así la URL nunca acaba escrita en la página. |
| `read_window_text` | Copia (Ctrl+A/Ctrl+C) el texto de una ventana ya abierta y lo devuelve. Es la vía para leer páginas con la sesión real del usuario. |
| `send_instagram_dm` | Envía un DM: abre el hilo, escribe, **verifica el texto leyendo el campo** y solo entonces pulsa Enter. |
| `send_whatsapp_message` | Igual que el anterior, para WhatsApp Web, abriendo `send?phone=<numero>&text=<texto>`. |
| `open_steam_game` | Lanza un juego instalado con `steam://rungameid/<app_id>`. |
| `wallpaper_engine` | `set` / `status` / `pause` / `play` sobre Wallpaper Engine vía su CLI (`-control`). |
| `drag` | Arrastrar con el botón izquierdo entre dos puntos. |
| `wait` | Pausa de 0.1 a 30 s para dejar asentar la interfaz. |
| `wait_for_window` | Sondea los títulos hasta que aparece el que buscas y **retorna en cuanto ocurre**. Sustituye a los `wait` fijos. |
| `save_anchor` | Guarda un punto de la pantalla con nombre (`whatsapp.composer`). Si indicas `window`, guarda además la posición **relativa** a esa ventana, así sigue siendo válida aunque la muevas o la redimensiones. |
| `click_anchor` | Pulsa un ancla guardada. Enfoca su ventana, **comprueba el título en primer plano** y aborta sin clicar si no coincide. |
| `list_anchors` | Lista las anclas memorizadas (`logs/screen_anchors.json`). |
| `focus_window` | Usa `AttachThreadInput` + truco de `Alt`, así que funciona aunque otra app tenga el foco. |
| `dismiss_dialog` | Cierra el diálogo modal con Escape. Solo se cierran diálogos del proceso destino. |

`type_text` resuelve el destino contra `CONTROL_ALLOWED_WINDOWS`: si el modelo
pasa el título del documento ("Sin título") en vez del nombre de la app, se
traduce a la ventana permitida abierta. Nunca escribe fuera de la allowlist.

### Rendimiento: anclas de coordenadas y esperas por condición

Repetir una tarea no debería costar una captura de pantalla y una vuelta de
razonamiento por paso. Para eso existe el **caché de anclas**:

- `save_anchor(name, x, y, window)` guarda el punto y su posición relativa a la
  ventana (`rx`, `ry`), de modo que si mueves o redimensionas la ventana el clic
  sigue cayendo donde toca.
- `click_anchor(name)` enfoca la ventana, verifica que el título en primer plano
  es el esperado y solo entonces pulsa. Si el foco está en otra ventana, aborta:
  nunca clica a ciegas.
- `send_whatsapp_message` e `send_instagram_dm` guardan su compositor
  automáticamente como `whatsapp.composer` / `instagram.composer`.
- Las esperas fijas se sustituyeron por sondeos: `wait_for_window` y el
  `open_url_in_window` que espera a que la pestaña nueva esté lista en vez de
  dormir 1,2 s + 1,5 s.

Medido en este equipo (misma tarea, antes → después):

| Tarea | Antes | Después |
|---|---|---|
| Abrir una pestaña en Opera (extremo a extremo) | 6,8 s | 5,2 s |
| Tokens de prompt por tarea de 1 paso | 26.972 | 6.513 |
| Guardar + listar anclas (3 pasos) | 7,8 s / 36.600 tok | 5,1 s / 10.603 tok |

El ahorro de tokens viene de que el prompt ya listaba las 69 herramientas en
texto **y además** se enviaban sus 69 esquemas JSON en cada paso. Ahora solo se
envía el listado, que es lo que el bucle sabe interpretar.

### Atajos deterministas: acciones predefinidas en menos de 4 segundos

Los encargos claros no pasan por el modelo: `core/fast_actions.py` los reconoce
y lanza la herramienta directamente. Respuesta medida con el asistente
(`POST /chat`, modo agente) en este equipo:

| Encargo | Tiempo | Vía |
|---|---|---|
| `espera a la ventana Opera hasta 5` | 0,03 s | atajo |
| `abre el bloc de notas` | 0,09 s | atajo |
| `haz clic en el ancla whatsapp.composer` | 0,40 s | atajo |
| `busca anime de romance en crunchyroll` | 1,24 s | atajo |
| `abre https://example.com` | 1,28 s | atajo |
| `lee la ventana de Opera` | 1,52 s | atajo |
| `abre youtube y busca kesto` | 1,56 s | atajo |
| `abre https://example.net y dime el título` | 1,58 s | atajo |
| `abre discord` | 1,70 s | atajo |
| `busca recetas de pasta` | 1,90 s | atajo |
| `manda un mensaje de whatsapp a <num>: <texto>` | 2,19 s | atajo |
| `pon el fondo 1100958524` | 3,08 s | atajo |
| `manda un dm de instagram a <url>: <texto>` | 3,80 s | atajo |
| `recomiendame un anime de romance y dime por qué` | 5,65 s | agente (LLM) |

Atajos disponibles (consulta la lista viva en `GET /control/shortcuts`):

- `abre <url>` · `abre <url> en una ventana nueva` · `abre <url> y dime el título`
  (todas abren en el Opera real del usuario; el título se lee por HTTP, sin captchas)
- `busca <texto>` · `abre <sitio> y busca <texto>` · `busca <texto> en <sitio>`
  (google, wikipedia, youtube, mercadolibre, steam, amazon, netflix, crunchyroll,
  duckduckgo, bing, opera)
- `manda un mensaje de whatsapp a <numero>: <texto>`
- `manda un dm de instagram a <url-del-hilo>: <texto>`
- `lee la ventana de <titulo>` · `espera a la ventana <titulo> hasta <segundos>`
- `haz clic en el ancla <nombre>` · `pon el fondo <id>`
- `abre <aplicacion>` para cualquier programa instalado (menú Inicio, App Paths,
  Microsoft Store o Steam), no solo la allowlist: `abre discord`, `abre steam`
- `abre <favorito>` abre el marcador de tu barra de favoritos en el Opera que ya
  tienes abierto (misma ventana, mismas cookies). Se leen los favoritos de Opera
  GX/Opera, Chrome, Edge y Brave.
- `abre descargas` · `abre la carpeta de documentos` · `abre capturas` abre la
  carpeta en el Explorador (alias: descargas, documentos, escritorio, imágenes,
  música, vídeos, capturas, OneDrive, papelera; y `abre la carpeta <nombre>`
  busca entre las carpetas de tu usuario).

Qué se puede abrir y qué no:

| Categoría | Se abre | No se abre |
|---|---|---|
| Programas | Todo lo que aparezca en Inicio, `Get-StartApps`, App Paths, Steam o Epic, más los `.exe` de `Program Files` y `%LOCALAPPDATA%\Programs` | Apps que no estén instaladas, las que pidan administrador/UAC, o nombres ambiguos (pide el nombre exacto) |
| Juegos | Los instalados en Steam y Epic, por su nombre | Juegos de otras tiendas sin entrada en Inicio |
| Páginas | URLs http(s), sitios conocidos y todos tus favoritos | `chrome://`, `opera://`, `file://` y esquemas internos; contenido tras login sin sesión |
| Carpetas | Alias en español, rutas existentes y `carpeta <nombre>` | Unidades de red caídas o rutas sin permisos |

Si el encargo lleva dos tareas ("y luego", "también", "recomienda", "explica"…)
se envía al agente, que razona por pasos. Un atajo que falla tampoco bloquea:
cae al bucle normal para que lo corrija. Los atajos solo se aplican con
`CONTROL_AUTONOMY=true`; sin autonomía todo pasa por el agente.

### Límites y comportamiento al agotar pasos

`CONTROL_MAX_STEPS` (por defecto 16) y `CONTROL_AUTONOMY_SECONDS` acotan la
ejecución. Al llegar al límite, Zero hace una última llamada sin herramientas
para resumir qué hizo y qué falta, en vez de cortar en seco.

### Captchas y sitios que bloquean

El navegador controlado (`browser_*`) usa ahora un **perfil persistente** en
`logs/.browser-profile`, oculta `navigator.webdriver` y usa una user-agent real,
así que evita la mayoría de detecciones. Aun así, MercadoLibre llegó a pedir
login desde un perfil sin cookies.

Para sitios con sesión o con captcha, la vía fiable es el navegador del usuario:

1. `open_url_in_window(url, "Opera")` — abre la página en una pestaña nueva con
   las cookies reales.
2. `wait` unos segundos.
3. `read_window_text("Opera", max_chars=12000)` — devuelve el texto de la página.

Probado con MercadoLibre: por el navegador controlado salió reCAPTCHA/login; por
Opera, el listado completo con precios.

Resultados medidos con la vía de Opera:

| Sitio | Resultado |
|---|---|
| MercadoLibre (listado) | ✅ sin captcha, 37 000 caracteres de resultados |
| Steam Store (búsqueda) | ✅ precios en COP correctos |
| Amazon (búsqueda) | ✅ 28 444 caracteres, precios en COP, sin captcha |

`read_window_text` tiene `max_chars=12000` por defecto; los listados largos
necesitan 12000-15000 para incluir los primeros productos.

### Problemas conocidos del entorno

- **`localhost` vs `127.0.0.1`:** en Windows `localhost` puede resolver a IPv6 y
  llegar a otra instancia de Ollama sin los modelos. El provider ya fuerza
  `127.0.0.1`, y se recomienda ponerlo así en `OLLAMA_BASE_URL`.
- **Notepad de Windows 11 restaura pestañas** con el contenido de la sesión
  anterior. Si quedan pestañas con texto viejo, el agente puede escribir en la
  equivocada. Cierra esas pestañas antes de automatizar.
- **Apps que roban el foco** (algunas utilidades flotantes, o el propio VS Code)
  hacen fallar los clics de `pygetwindow`. `focus_window`/`force_foreground`
  usan `AttachThreadInput` más el truco de pulsar `Alt`, y `type_text` reintenta.
- **`Ctrl+L` no enfoca la barra de direcciones** de forma fiable por entrada
  sintética, y lo que se pega acaba en la página (una vez se envió una URL como
  mensaje en un chat). Para navegar usa `open_url_in_window`, que abre pestaña
  nueva y verifica antes de pegar.
- Un diálogo modal abierto bloquea el teclado de su app aunque el foco diga otra
  cosa; usa `dismiss_dialog`.
- **Los títulos de las pestañas cambian mientras cargan** (primero la URL, luego
  el título real). Resolver el título y usarlo después falla en esa ventana de
  tiempo; `_prepare_focus` ahora vuelve a resolver si la ventana ya no coincide.
- **Este equipo tiene dos monitores**: principal 1920×1080 en (0,0) y un
  secundario de 1536×864 a la izquierda (coordenadas x negativas). Las capturas
  cubren solo el principal, así que `look_at_screen` no ve las ventanas del
  monitor izquierdo y sus coordenadas no sirven ahí. Las anclas sí funcionan
  (guardan `rx`/`ry` y se recalculan con el rectángulo real de la ventana).

### Navegador controlado

En el menú de Zero o de su icono de bandeja, elige **Abrir navegador de Zero…**
para abrir una ventana WebView2 de una sola página con su propio perfil. Las
canciones elegidas en Zero se reproducen en esa ventana, que se inicia en segundo
plano cuando hace falta. Al abrirla pasa al frente y aparece en la barra de
tareas, así que también puedes volver a ella desde ahí o con Alt+Tab. Por voz,
«Abre reproductor de música» y «Abre música» son la misma orden y la abren
maximizada. «Sube el volumen de la música» y «Baja el volumen de la música»
ajustan el volumen de YouTube Music en pasos de 10 % en segundo plano y sin
quitar el foco. La **X** oculta la ventana —la música sigue sonando y el navegador
no aparece en la barra de tareas— y se vuelve a mostrar con esas órdenes o con
**Abrir navegador de Zero…**. Para cerrarlo de verdad, detener la música y
liberar WebView2, usa **Cerrar navegador de Zero**. Zero no carga el navegador al
iniciar. La barra superior tiene un campo de búsqueda: al pulsarlo se selecciona
la dirección y, si escribes una consulta mientras estás en YouTube Music, busca
directamente en YouTube Music (no en Google). La cabecera nativa de YouTube
Music, con su propio buscador, queda visible debajo de esa barra.

El navegador guarda cookies y sesión en `%LOCALAPPDATA%\Zero\browser-profile`.
Inicia sesión una vez en YouTube Music con tu cuenta de Google y seguirá
abierta entre reinicios (sin anuncios). Si usas el Python de la Microsoft Store,
Windows redirige esa carpeta al contenedor del paquete; la sesión se conserva
igual mientras Zero se inicie con el mismo Python.

### Mini reproductor

En el menú de Zero, **Mini reproductor** deja una barra fija de la misma altura
que la barra de tareas, apoyada en la esquina inferior izquierda y fundida con
ella mediante un degradado hacia el color real de la barra. Título y artista van
centrados; a la derecha están canción anterior, reproducir/pausa, canción
siguiente, aleatorio, «me gusta», **Copiar** el enlace y **⤢** para abrir la
**PiP**. El fondo se pinta con los colores dominantes de la carátula y se mueve
en bucle sin cortes; por defecto usa la **frecuencia del monitor como techo**,
con un tope de **60 fps** a velocidades bajas para que el bucle sea estable, y
en un portátil con batería también baja a 30. Con la **reacción al sonido**
activada, todos los patrones aceleran con el volumen y la tarjeta respira con la
música. Todo se
ajusta en **Configuración → Reproductor** (en dos columnas), activar la barra,
ancho (420–1100 px, 620 por defecto), patrón (**74** entre ellos *Aurora*,
*Estrellas*, *Ondas sonoras*, *Rejilla*, *Plasma*, *Hexágonos*, *Cintas*,
*Espectro*, *Nodos*, *Triángulos*, *Rombos*, *Engranajes*, *Corazones* y *Fijo*) con **vista previa
animada** del efecto elegido y **galería** aparte, animación (**Monitor**,
**60 fps**, **30 fps**), velocidad con deslizador (0,01–0,2 ×) como el ancho y la
transparencia, reacción al sonido, sensibilidad (0,2–1,0) y
transparencia. También puedes mantener la barra visible sobre apps a pantalla
completa. En juegos con **fullscreen exclusivo** (por ejemplo, Resident Evil 6)
Windows no permite superponer ventanas normales: pon el juego en **ventana sin
bordes** o desactiva la opción de pantalla completa del juego. Mientras hay una
app a pantalla completa, el ratón **atraviesa** la barra para que el juego no
pierda el foco; para pulsarla, sal antes de pantalla completa. En ese modo la
barra oculta los controles y se estrecha para dejar solo carátula, texto y
progreso. Los efectos 2D (48 escenas: partículas, estrellas, triángulos, rombos,
engranajes, corazones, pétalos, hexágonos, cubos, plasma, cintas, nodos,
espectro, rayos, rejillas, anillos…)
se dibujan con formas de verdad encima del degradado del
álbum, no solo con cambios de color. También puedes cambiar el patrón y los fps con clic derecho en la

La barra se puede poner en **uno o varios monitores**: en la pestaña hay una
casilla por monitor y, justo debajo, un selector **Editar** para elegir de qué
monitor estás cambiando el **patrón** y el **ancho** (cada monitor puede tener
los suyos). El botón **Aplicar** guarda el patrón al momento y refresca la vista
previa; la barra lo toma en menos de un segundo sin reiniciar nada. También puedes cambiar el patrón y los fps con clic derecho en la
barra, agrupados por Suaves, Brillos, Pulsos, Formas y Quieto. La barra se oculta
sola mientras
otra aplicación está a pantalla completa y vuelve al salir. La PiP es la tarjeta
flotante con los mismos controles más la barra de progreso para buscar dentro de
la pista; un doble clic en la barra también la abre, y su **✕** solo la oculta.
Windows 11 no permite incrustar controles dentro de la barra de tareas, por eso
la barra se apoya encima con transparencia. Los dos extremos no se cortan en
seco: a cada lado hay una ventana **layered** (`UpdateLayeredWindow`) con alfa
por píxel que continúa el color del borde y lo desvanece en 96 px con una curva
suave, así que la tarjeta se disuelve en la barra de tareas sin costura. Esas
franjas dejan pasar los clics, así que los botones de la barra de tareas siguen
funcionando.

La tarjeta no se reafirma a ciegas: cada 16 ms solo comprueba quién está en susitio y **sube cuando la tapa la barra de tareas** (o el menú de inicio), además
de reaccionar al instante cuando Windows cambia de ventana activa, hay un clic
con captura de ratón o se abre un menú. Si tú pones una ventana encima, manda tu
ventana: la tarjeta no se pelea con ella. Los dos fundidos son **una sola
ventana** (degradado + hueco transparente + degradado), así que no pueden
aparecer por separado, y se repintan en cuanto la tarjeta se reafirma. Todos los
fondos (menos **Fijo**) son bucles cerrados: el último fotograma empalma con el
primero sin saltos.

El bucle dibuja **un fotograma por turno** a la frecuencia del monitor y la
velocidad solo cambia **cuánto avanza la fase** en ese turno. La reacción al
sonido se suma aparte, así que a velocidades bajas el fondo sigue respondiendo
al volumen y no se ve a tirones. Sin canción el fondo va a la mitad de la
velocidad configurada y no reacciona al audio de otros programas. La velocidad
máxima efectiva es 1×.

El título y el artista van **alineados a la izquierda**; si no caben en el ancho
disponible, el carrusel se desplaza **píxel a píxel** a unos 60 fps, con el
carácter que entra asomando por la derecha, se detiene un momento al final y
vuelve a empezar. La carátula se recorta en cuadrado desde el centro, así que
nunca sale cortada. La línea de progreso de abajo usa los **colores del álbum**.

## Galería de efectos

Los **74 efectos** (48 escenas de formas y 26 degradados en movimiento) se eligen
desde **Configuración → Reproductor**:

- **Galería…** abre una ventana con una tarjeta por efecto y **vista previa
  real** del patrón, agrupadas por familia (*Partículas*, *Formas*, *Ondas*,
  *Brillos*, *Suaves*, *Pulsos*, *Clásicas*), con **buscador por nombre** y el
  efecto actual marcado en el color de acento. Al pulsar una tarjeta **se
  aplica al momento** al monitor que estés editando y la ventana sigue abierta
  para probar otros.
- El desplegable **Patrón** hace lo mismo sin abrir la galería (y el botón
  **Aplicar** guarda).
- Clic derecho sobre la barra → *Galería de efectos…* sigue disponible como
  atajo, pero el reproductor no lleva botón: los ajustes viven en
  Configuración.

Las miniaturas se dibujan en segundo plano: la ventana abre al instante y las
tarjetas se van rellenando solas.

La barra y la PiP **no aparecen en la barra de tareas ni en Alt+Tab**: son
ventanas de herramienta (`-toolwindow`), así que Zero vive solo en la **bandeja
del sistema** y sus ventanas se sienten parte del escritorio. Lo mismo pasa con
la tarjeta del volumen, la galería de efectos, el cuadro de voz y los selectores
de canción y canales.

La barra también tiene su **botón de altavoz** (icono de Windows que cambia
según el nivel: mudo, bajo, medio, alto): al pulsarlo sale una **tarjeta
redondeada compacta** justo encima, con el altavoz en el color de acento, el
raíl con la parte llena del color del álbum, el pomo claro y el porcentaje; se
cierra al salir del deslizador y mueve el volumen real de YouTube Music, igual
que el de la PiP. El último nivel se guarda y se reaplica al cambiar de pista
o al reabrir el navegador, en vez de volver al 3 % de YouTube.

Todos los símbolos de la barra y de la PiP salen del **mismo juego de iconos**
y hay **tres combos** para elegir en **Configuración → Reproductor → Símbolos**
(o con clic derecho en la barra → *Símbolos*), cambiando al instante:

- **Fluent (Windows)**: los iconos nativos de Windows 11, trazo fino.
- **Cyberpunk**: chevrones y bloques gruesos en **cian de neón**, corazón de
  diamante y el volumen como **medidor de barras** (`▮▮▯`), muy estilo terminal.
- **Clásico**: el juego de símbolos de siempre (triángulos rellenos, corazón,
  altavoz con ondas).

En los tres van: anterior, reproducir/pausar, siguiente, aleatorio, me gusta
(corazón relleno cuando está dado), copiar enlace, volumen, galería de efectos y
abrir la PiP.

La **PiP** toma también los colores del álbum, se pinta sobre una copia
difuminada de lo que hay detrás (**cristal esmerilado**) y tiene su propio
**ajustador de volumen vertical**: se abre al pulsar el altavoz y mueve el
volumen real de YouTube Music. Todo eso se rehace al cambiar de canción.

La sensibilidad del sonido se ajusta en **Configuración → Reproductor**
(0,2–1,0): cuánto aceleran los patrones y cuánto respira la tarjeta con el
volumen.

Consumo medido con Zero completo en un monitor de 100 Hz y 12 núcleos, como
porcentaje de **un** núcleo: el resto de Zero (escucha del micrófono, presencia
de Discord, sondeo del navegador) ya ronda el 8 %, así que **Fijo** se queda en
~8 % y **30 fps** en ~9 %; **60 fps** sube a ~11 %, que es el valor por defecto
en pantallas rápidas. Con **dos** barras (un monitor cada una) animando a 60 fps
el total ronda **~10–11 %** y la RAM ~170 MB. El fondo se genera solo al cambiar
de canción; mientras la barra está oculta (otra app a pantalla completa) la
animación se detiene del todo.

El bucle dibuja **un fotograma por turno**; en monitores rápidos usa **60 fps
estables** (o la frecuencia del monitor si es menor), sin repetir fotogramas; la
velocidad (0,1× por defecto) solo cambia cuánto avanza la animación en cada
turno. También sin música: la fluidez no depende de que haya canción. Si quieres
menos consumo, baja **Animación** a 30 fps en Configuración → Reproductor.

Tres recortes de gasto que se notan con varias barras abiertas: como los bordes
del fotograma son siempre el degradado limpio, **los fundidos laterales se
pintan una sola vez** por canción en vez de en cada fotograma; de cada fotograma
solo se guardan **las dos columnas de los extremos** (lo único que usan los
fundidos), lo que ahorra ~30 MB y bastante CPU por barra; y las barras de los
distintos monitores **comparten una sola consulta** al navegador por ciclo en
lugar de preguntar cada una por su cuenta.

Si la ventana desaparece sola al pedir música, revisa **RTSS / MSI Afterburner**:
su hook `RTSSHooks64.dll` se inyecta en `msedgewebview2.exe` y hace crashear
WebView2 (violación de acceso `0xc0000005`). Agrega `msedgewebview2.exe` a RTSS
con **Application detection level: None** (perfil `EnableHooking = 0`, como los
que RTSS ya trae para Chrome, Edge y Opera). No hace falta tocar Zero.

Las órdenes generales para abrir destinos y buscar usan **tu Opera real**. `open_in_opera`
lanza `opera.exe` con la URL (mismo perfil, mismas cookies, sin captchas) y
`search_in_opera` hace lo mismo con la búsqueda y devuelve además los resultados
encontrados. `open_url` y `open_browser_url` también delegan en Opera.

`browser_*` sigue existiendo, pero es una instancia de Playwright **automatizada
y aislada** con su propio perfil: no comparte sesión con el usuario y Google la
detecta como bot (`/sorry`, que se marca como `search_blocked`). El agente solo
la usa cuando necesita leer o interactuar con la página por sí mismo.

`ZERO_OPERA_PATH` permite indicar una instalación no estándar; si no se define,
se busca el Opera GX (o Opera normal) más reciente en `%LOCALAPPDATA%` y en
`Program Files`.

```bash
pip install playwright
python -m playwright install chromium
```

En el chat, **Calificar tarea** permite guardar o editar el resultado y una
nota. **Recordar corrección** permite reutilizar esa nota en tareas
relacionadas. Las correcciones se guardan localmente en SQLite. Puedes volver
a la última evaluación desde el menú **Opciones**, incluso tras reiniciar Zero.

Las herramientas de teclado y ratón necesitan `pyautogui` y una allowlist en
`CONTROL_ALLOWED_WINDOWS`; sin ella, la entrada queda bloqueada a propósito.

### Verificar que todo funciona

En el chat, prueba «busca tres kits de RAM DDR5 de 32 GB en Amazon y
Mercado Libre, compáralos y abre el más barato». «¿Cuál era el segundo?»
consulta el orden guardado. «Abre el segundo» abre esa ficha en otra
pestaña. Si una tienda queda pendiente, resuelve el bloqueo en Opera GX
y escribe «continúa» para retomar la tarea desde esa conversación.

La comparación admite kits DDR5 con capacidad total explícita. Los resultados
se agrupan por moneda y el criterio de orden se muestra en cada grupo.
Si falta información de envío, Zero compara los precios de los productos.
La latencia se puede consultar en **Detalles** y el resultado se puede
registrar con **Calificar**.

Prueba de aceptación del 12 de noviembre de 2026 en Windows:

| Flujo | Resultado | Tiempo observado |
| --- | --- | ---: |
| Comparación con tiendas reales | Amazon devolvió kits. Mercado Libre quedó pendiente. | 11,8 s |
| Recuperación con tiendas controladas | Cerró la pestaña de Mercado Libre, retomó solo esa tienda y abrió la ficha más barata. | 2,0 s al retomar |
| Referencia al segundo resultado | Recuperó el mismo enlace después de reiniciar el backend. | 0,02 s desde el chat |
| Conversación con seguimiento | Ollama recordó el nombre dado en el turno anterior. | 1,2 s en el seguimiento |
| Lectura de una página | Devolvió el contenido y su fuente desde el chat. | 0,68 s |
| Apertura de Terraria y Calculadora | Confirmó ambas ventanas desde el chat. | 5,89 s y 0,74 s |

La base de uso consultada todavía no tenía calificaciones. La comparación
de fallos recurrentes requiere tareas calificadas.

```bash
python -m unittest test_shopping test_agent_runtime test_fast_actions
python test_control_tools.py
# incluye Playwright (abre una ventana real)
set CONTROL_TEST_BROWSER=1 && python test_control_tools.py
```

La superficie de control no permite comandos de shell arbitrarios. Las acciones
de escritura requieren confirmación explícita y las rutas se validan contra la
allowlist.

En desarrollo local, `GET /control/bootstrap-token` devuelve el token generado
automáticamente. Ese endpoint se rechaza fuera del propio equipo; en cualquier
despliegue remoto configura siempre `CONTROL_API_TOKEN`.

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

Si una petición local falla y se configuró el respaldo, Zero intenta
`deepseek-flash`. La respuesta indica el modelo usado y si se activó el
respaldo. Las capturas permanecen locales con la configuración de ejemplo.

## Estado y hoja de ruta

Zero incluye un backend FastAPI con Ollama y DeepSeek, historial y memoria en
SQLite, herramientas de escritorio y navegador, y un agente que ejecuta tareas
y reporta su resultado. El overlay de Windows permite usar el chat, las órdenes
de voz y las secuencias TAS.

- Validar en Windows los flujos completos de voz, Discord, Opera y secuencias
  TAS, incluidos los cambios de foco y la interrupción con F8.
- Exponer herramientas mediante MCP si se necesitan clientes externos.

### Comandos de voz en Zero Chat

Di la frase de activación que grabaste para «Oye Zero», espera el aviso de escucha y da la orden en los siguientes cinco segundos.
Por ejemplo, «Abre la calculadora», «Abre el bloc de notas», «Abre pintura» o
«Juega a Minecraft». Puedes abrir aplicaciones y juegos compatibles, sitios web,
favoritos de Opera y carpetas conocidas. «Abre YouTube en Opera» elige el navegador.

Moonshine Tiny Streaming reconoce el audio en español, localmente y en CPU.
Para música en Discord, el perfil acústico abre el dictado del título. Zero
transcribe el título y el artista en español con Small Streaming. Puedes fijar
inglés con `ZERO_DISCORD_TITLE_LANGUAGE=en`. Para YouTube Music también consulta
Base y Small.
La activación requiere que coincida el perfil acústico y que la transcripción lea una variante completa
como «oye cero» u «hoy es cero». Las órdenes deben coincidir con una acción
o un destino conocido. Si un nombre falla, prueba un alias como «crome».

En Los Papus, di «Abre Discord y conéctate a la llamada en Juegos» o «Abre Discord
y conéctate a la llamada en Hablar». Si omites el canal, Zero pregunta «¿Juegos o
Hablar?» con un sonido. Responde con el nombre después del tono, sin repetir
«Oye Zero». «Discord» es el atajo corto. También puedes escribir
la orden en el chat.

### Discord en segundo plano

Vincula Zero una sola vez usando una aplicación del [portal de Discord](https://discord.com/developers/applications)
con acceso RPC. Para una aplicación en desarrollo, tu cuenta debe estar en la
lista de testers. En OAuth2, activa **Public Client** y registra como redirect
`http://127.0.0.1:8766/callback`.

Con Discord de escritorio abierto, usa **Configuración → Vincular Discord…**
en la pestaña **General** de Zero, pega el **Application ID** y autoriza en el navegador con la misma
cuenta de Discord. Zero detecta los canales de voz **Juegos** y **Hablar** en
**Los Papus**. El vínculo se guarda cifrado con la cuenta de Windows. Zero
renueva el acceso cada 7 días en segundo plano con el refresh token guardado,
así que normalmente se vincula una sola vez. Si el acceso deja de ser válido
(Discord responde `invalid_client` o `invalid_grant`), repite la vinculación.
Puedes revocarlo desde **Aplicaciones autorizadas** en Discord.

Después, di «Discord» y elige el canal. Zero envía la orden al cliente de
escritorio sin navegar a Discord y verifica el canal conectado. Si ya estás
en otra llamada, sal de ella antes de pedir el otro canal.

**Cualquier servidor.** Abre **Menú → Canales de voz de Discord…** o di «Canales
de Discord» / «Elige un canal de voz». Zero pide a Discord la lista de servidores
y canales de voz de tu cuenta vinculada y muestra un panel numerado, igual que
el de canciones: elige con clic o di «opción uno», «opción dos»…; «Siguiente» pasa
de página y «Cerrar» quita el panel. Al elegir, Zero entra por RPC con el ID del
canal, sin navegar por la interfaz ni depender de puntos TAS. Funciona con
cualquier servidor donde estés, aunque repita nombres como «Juegos»: cada fila
muestra también el servidor.

**Escuchando Zero.** Con el mismo vínculo, activa **Configuración → General →
Mostrar en Discord lo que suena en el navegador de Zero**. Mientras Zero esté
abierto publica una tarjeta de presencia con la canción que reproduce **su propio
navegador**: título, artista, barra de progreso, la carátula y el título como
enlace a la canción. No consulta la sesión multimedia de Windows ni el audio de
Opera, Spotify u otros programas: si el vídeo suena fuera del navegador de Zero,
no se publica. La carátula y el enlace salen del propio reproductor de YouTube
Music; si no, se busca la carátula por artista y título en catálogos abiertos
(iTunes y Deezer), porque Discord solo admite imágenes con URL pública. Si no
aparece, la tarjeta se muestra solo con texto. Desactiva la casilla para quitarla;
al cerrar Zero la tarjeta también desaparece.

Di «Sal de la llamada» para colgar. Zero usa el vínculo RPC y, si la
autorización ya no es válida o no hay vínculo, pulsa **Desconectar** en el
panel de voz de Discord y confirma que el panel desaparece. Si Discord rechaza
la autorización (`invalid_client`), vuelve a vincular: en el portal la
aplicación debe seguir con **Public Client** activo y el mismo Application ID.

La rutina visual funciona también sin vincular Discord. Zero abre Discord de
escritorio si hace falta, trae su ventana al frente y ejecuta el TAS si están
guardados los puntos del servidor y del canal. La búsqueda visual sirve como
respaldo y verifica el canal y el servidor visibles antes de hacer clic.
Los puntos TAS solo son necesarios para Los Papus cuando no hay vínculo RPC; la
lista de canales de cualquier servidor no usa puntos ni clics en la interfaz.
Si Windows mantiene otra ventana en primer plano, Zero avisa y espera hasta
12 segundos. Cambia a Discord con Alt+Tab y Zero continúa la misma orden.

Para adaptar la activación a tu voz, abre **Configuración → Calibración de voz**
o ejecuta `zero.bat --calibrate`. Selecciona **Oye Zero**, pulsa **Grabar muestra**
y di la frase cuando aparezca el aviso. Guarda al menos dos muestras. Zero
conserva las firmas de activación y descarta las grabaciones originales.
La lista de perfiles tiene buscador, filtro **Solo pendientes** y marca cada
orden con «✓» si ya está entrenada o «·» si todavía le faltan muestras; **Intro**
graba sobre la orden seleccionada.

El modo acústico usa las frases que has entrenado. Puedes activar Moonshine como
respaldo desde la misma pestaña. Para contestar por voz a «¿Juegos o Hablar?»,
entrena ambos canales como perfiles; si no lo haces, Zero transcribe la respuesta
y la compara solo con las dos opciones de la pregunta. El aviso de voz deja pasar el ratón; responde con la frase entrenada.

Órdenes predefinidas de voz, después de «Hola Zero» u «Oye Zero»:

- «Únete a la llamada» o «Métete a la llamada». Zero pregunta si quieres Juegos o Hablar.
  Puedes añadir «en Juegos» o «en Hablar» para elegir en la misma orden.
- «Abre una herramienta». Elige Calculadora, Bloc de notas o Paint.
- «Abre un sitio». Elige YouTube, Netflix o Wikipedia.
- «Abre un navegador». Elige Chrome u Opera.
- «¿Qué hora es?» y «¿Qué día es hoy?». Zero muestra la respuesta en el popup.

Las preguntas de elección suenan y esperan una respuesta durante ocho segundos de voz,
sin repetir la frase de activación.

### Secuencias TAS

Abre **Configuración → Comandos de voz → Crear acción TAS**. También puedes usar
**Secuencias TAS…** desde el menú del chat o ejecutar `zero.bat --tas`. Nombra tu
secuencia, captura la ventana de destino y pulsa **Añadir paso**. Puedes indicar
un clic con el cursor, escribir las coordenadas X e Y relativas a la ventana,
pulsar teclas, escribir una línea de texto o añadir una espera. Para escribir en
un campo, añade primero un clic en ese campo si la aplicación lo requiere.
Reordena los pasos y usa **Probar paso** para comprobar uno solo.

Si la aplicación tarda distinto cada vez, añade **Esperar un control** con su
nombre exacto en Windows y un tiempo máximo. Zero sigue cuando encuentra un
único control con ese nombre que esté visible y habilitado. Si la aplicación
no expone el control a Windows, usa **Esperar una imagen** y marca el punto
cuando muestre el estado esperado. Ambos pasos solo observan. Añade un clic
aparte si lo necesitas. Si se agota el tiempo, Zero se detiene e indica el paso.

Pulsa **Entrenar frase de voz** para abrir el perfil acústico de la secuencia
que acabas de guardar. También puedes escribir `ejecuta tas <nombre>` en el chat. Al ejecutar,
Zero intenta traer al frente la ventana guardada. Si Windows impide la activación,
Zero espera hasta 12 segundos a que la actives. Si se pierde el foco o el clic ya
no coincide con el control capturado, la secuencia se detiene.
Las ventanas capturadas pueden cambiar de título mientras siguen abiertas.
Para una secuencia antigua, vuelve a capturar la ventana una vez para habilitarlo.
Pulsa **F8** para interrumpirla.

**Atajo global.** En el campo **Atajo global (opcional)**, escribe una
combinación como `Ctrl+Alt+M` y pulsa **Guardar**. Puedes usar Ctrl o Alt, añadir
Shift y elegir una letra, un número o F1–F11, con F8 reservado para detener.
Elige una combinación que esté libre en Windows y que tus pasos TAS no necesiten
enviar a la aplicación. Suelta las teclas para iniciar la secuencia. El atajo
funciona mientras Zero está abierto, incluso con el overlay oculto. Para quitarlo,
borra el campo y guarda la secuencia.

**TAS de Discord.** El editor específico para Discord sigue disponible desde
**TAS de Discord…** en el menú del chat. Marca el icono de Los Papus y los nombres de Juegos y Hablar con
el cursor. Los puntos guardados se usan al elegir esos canales por voz.
Puedes verificar el punto de cada canal sin hacer clic. Si un canal cambia
de posición y el punto deja de coincidir, vuelve a marcarlo.
