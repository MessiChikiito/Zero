# Comandos de voz de Zero

Di la frase grabada para **«Oye Zero»**, espera el aviso y da la orden.
El patrón acústico y la transcripción de la frase se comprueban antes de activar Zero.
El popup muestra **«Pídeme algo»** tras cinco segundos sin una orden. Si pasan
otros cinco segundos sin una orden válida, se cierra. También puedes decir
**«cerrar»** o pulsar la **X**. Una orden válida reinicia la espera.

## Comandos y preguntas

| Di | Qué sucede |
| --- | --- |
| «Abre Discord» | Abre Discord de escritorio. |
| «Discord», «Llamada disco», «Llamada de Discord», «Únete a la llamada» o «Métete a la llamada» | Pregunta «¿Juegos o Hablar?». Responde con el canal. |
| «Llamada de Discord en Juegos» o «Métete a la llamada en Hablar» | Selecciona ese canal de Los Papus. |
| «Abre una herramienta» | Pregunta por Calculadora, Bloc de notas o Paint. |
| «Abre un navegador» | Pregunta por Chrome u Opera. |
| «Abre un sitio» | Pregunta por YouTube, Netflix o Wikipedia. |
| «¿Qué hora es?» o «Dime la hora» | Muestra la hora local. |
| «¿Qué día es hoy?» o «¿Cuál es la fecha?» | Muestra la fecha local. |
| «Explota» | Colapsa un núcleo estelar en el centro del monitor, lanza una onda de plasma y hace temblar brevemente la imagen. |
| «Pon música» | Abre una pestaña nueva de YouTube Music en Opera e intenta reproducir la primera canción disponible en Inicio. |
| «Pon la canción Instant Crush de Daft Punk» | Busca el título y el artista en YouTube Music y lo reproduce en una pestaña de tu ventana de Opera. |
| «Pausa la música» | Pausa la canción que Zero abrió por título en YouTube Music. |
| «Reproduce la música» o «Reanuda la música» | Reanuda la canción desde donde quedó. |
| «Siguiente canción» o «Canción anterior» | Cambia de pista en la cola de YouTube Music. |
| «Abre reproductor de música» | Muestra la pestaña de YouTube Music en tu ventana de Opera para explorar Inicio o la cola a mano. |
| «Abre Netflix» o «Abre Netflix con el perfil Messi» | Abre Netflix en Opera y selecciona el perfil Messi. |
| «Log», «Abre el log» o «Abre los registros» | Abre el visor de registros de Zero con filtro y actualización automática. |
| «Cerrar», «Cierra» o «Cierra el popup» | Cierra el popup de voz. |

Para usar Discord en segundo plano, vincula una aplicación con acceso RPC en **Configuración → General → Vincular Discord…**. Consulta la configuración inicial en el README.

Si Zero muestra «Discord necesita el foco», cambia a Discord con Alt+Tab en un máximo de 12 segundos. Zero continúa con el canal que ya elegiste.

## Multimedia y salida de audio

«¿Qué está sonando?» despliega debajo del panel de voz una tarjeta con el
contenido seleccionado por Windows, sus datos y la portada cuando está
disponible. También indica si está en pausa.

«Cambia el audio al monitor», «pasa el sonido a los audífonos» y «audio a la
PC» seleccionan las salidas que configures en `.env`. Usa sus nombres exactos
en Windows para `ZERO_AUDIO_OUTPUT_MONITOR`, `ZERO_AUDIO_OUTPUT_HEADPHONES`
y `ZERO_AUDIO_OUTPUT_PC`, respectivamente.

## Modo IA bajo demanda

- «Modo IA» permite hacer preguntas de texto por voz o en el chat. Qwen3 4B
  Instruct 2507 va mostrando la respuesta a medida que la genera en Ollama.
- «Explícame esta ventana» analiza de forma local la ventana en primer plano.
- «Sal del modo IA» vuelve al flujo habitual y descarga los modelos que usó el
  modo. Ollama también los descarga tras dos minutos sin consultas.

Si Windows registra un 60 % de carga o más en un mismo motor 3D atribuible a
juegos reconocidos, el modo usa solo DeepSeek Flash para preguntas de texto
con `ZERO_AI_DEEPSEEK_FLASH_KEY`. Las capturas se procesan en el equipo. Se
pueden añadir nombres de ejecutables de juegos con `ZERO_AI_GAME_PROCESSES`.

## Control de YouTube Music

El control por título usa una extensión que se conecta con Zero y reproduce en
una pestaña de **tu propia ventana de Opera**, así que conserva tus sesiones,
historial y listas. Para instalarla una sola vez, abre **Zero → Calibrar voz** y
pulsa **Instalar en Opera**: se abre la carpeta de la extensión. Entra en
`opera://extensions`, activa **Modo de desarrollador**, pulsa **Cargar
descomprimida** y elige esa carpeta. Si Zero actualiza la extensión, pulsa
**Recargar** en su tarjeta.

Las órdenes de pausa, reanudar y cambiar de canción usan la extensión cuando
identifica una sesión activa en la pestaña. En los demás casos, Zero envía a
Windows la tecla multimedia correspondiente para que la reciba la sesión que
Windows tenga seleccionada, incluido el Reproductor lateral de Opera. En esta
ruta, pausa y reanudar comparten la tecla que alterna los dos estados.

Si el título se entiende mal, Zero lo vuelve a reconocer con un segundo modelo
antes de darse por vencido; por eso a veces tarda unos segundos de más.

## Abrir destinos

Usa «Abre» seguido de un nombre. También puedes probar «Lanza», «Inicia» o
«Arranca», y «Juega a» para los juegos. Los programas y juegos deben estar instalados.
También puedes usar los nombres exactos del [inventario local](INVENTARIO_VOZ.md).
Por ejemplo, «Abre Audacity» o «Juega a Brawlhalla en Steam».

- Carpetas de Windows que puedes probar: Descargas, Documentos, Escritorio,
  Imágenes, Música, Vídeos y Capturas. Su disponibilidad depende de tu cuenta.
- Web: di un dominio, por ejemplo «Abre Wikipedia punto org», o un favorito
  guardado en Opera. Puedes añadir «en Opera».

### Aplicaciones

| Nombre | Variantes admitidas |
| --- | --- |
| Epic Games | epik games, epic game |
| Steam | estin, stim |
| Discord | discor, dis cord |
| Spotify | espotifai, spotifai |
| Opera | opera gx |
| Chrome | crome, google chrome |
| Bloc de notas | notepad, bloc |
| Calculadora | calculator |
| Paint | pintura |
| Explorador | explorador de archivos |
| Símbolo del sistema | cmd, simbolo del sistema |
| PowerShell | power shell |
| Terminal | Nombre directo |
| Administrador de tareas | task manager |
| Configuración | configuracion, ajustes, settings |

### Juegos

| Nombre | Variantes admitidas |
| --- | --- |
| Minecraft | main craft, maincraft, main kraft, mai kraft, maicraft, mi craft, imagen kraft, maine craft, minicraft |
| Fortnite | fort night, fort nait, fortnait |
| Roblox | ro blox, roblos |
| Valorant | balorant, valoran |
| League of Legends | league, lol |
| NieR:Automata | nier automata, near automata, nir automata |

### Sitios

| Nombre | Variantes admitidas |
| --- | --- |
| YouTube | you tube, yutub, yu tub |
| Google | gugel |
| Wikipedia | la wikipedia, wiki pedia |
| Netflix | net flix, netflis |
| GitHub | git hub, guithub |
| Amazon | amason |
| Mercado Libre | mercadolibre |
| Crunchyroll | crunchy rol |
| Twitch | tuich |
| Disney+ | disney plus, disney |
| Prime Video | amazon prime |
| Instagram | insta gram |

## Afinar el reconocimiento

En el segundo monitor, abre **Voz y ventana** en el visor. La traza de voz
muestra la transcripción de Moonshine y la decisión.

Si un comando falla, anota la frase que dijiste y lo que transcribió Moonshine.
«Abre blog de notas» y «Llamada de disco» son variantes observadas que ya se
asocian a «Abre Bloc de notas» y «Llamada de Discord», respectivamente.

## Enseñar a Zero órdenes por el audio

En **Configuración → Calibración de voz**, pulsa **Abrir calibración** y
selecciona el perfil que quieres ver. Para crear otro,
pulsa **Añadir orden**, elige una del catálogo o escribe una orden que Zero
entienda. Pulsa **Grabar muestra** tres veces y di la misma frase corta en
cada toma. Por ejemplo, puedes asociar «pon música» a «abre Spotify».
Para «Explota», el perfil ya aparece en **Zero → Explota**.
Para las órdenes de Opera, graba las muestras en **Opera → Pon música** y **Opera → Abrir Netflix · Messi**.
Los controles del reproductor por título se calibran en **Opera → YouTube Music**.

**Probar reconocimiento** comprueba el audio del perfil seleccionado sin
ejecutar la orden. En **Muestras guardadas** puedes elegir una toma o el
promedio. Para quitar una toma, selecciónala y pulsa **Eliminar toma**. Para
quitar todas las de una orden, usa **Más → Borrar muestras**. Zero conserva
localmente las características acústicas de las muestras.

Para usar una frase entrenada, di «Oye Zero», espera la ventana de escucha
y luego di la frase. En modo acústico, una frase sin coincidencia clara no
ejecuta ninguna orden. Para habilitar la transcripción como respaldo,
desactiva **Usar solo reconocimiento acústico** en Configuración.

Para **«llamada disco»**, entrena también **Juegos** y **Hablar** como acciones hijas si quieres contestar por voz. En **Añadir orden → Acción padre**, selecciona **Llamada disco** para ver sus opciones.

## Variantes de la prueba del catálogo

Zero usa estas transcripciones completas cuando el destino sigue disponible.

| Transcripción de Moonshine | Destino |
| --- | --- |
| juega a walpa pérez jenn en steam | «Juega a Wallpaper Engine en Steam» |
| Juega a Ultra Kill en Steam. | «Juega a ULTRAKILL en Steam» |
| Ahora es administrador de HyperVie. | «Abre administrador de hyper v» |
| Abre al MinistratifTools | «Abre administrative tools» |
| Abre Armory Create. | «Abre armoury crate» |
| Abre chat gpt. | «Abre chatgpt» |
| Abre Crom. | «Abre chrome» |
| Abre Cloud. | «Abre claude» |
| Abre cepe u zeta. | «Abre cpu z» |
| Abre Curse Force. | «Abre curseforge» |
| Abre teams. | «Abre microsoft teams» |
| abre edge | «Abre microsoft edge» |
| Abre, Mod, Rind, Av. | «Abre modrinth app» |
| Aure Nieto tomat. | «Abre nierautomata» |
| Abre Obedes Studio | «Abre obs studio» |
| abre Ortluck | «Abre outlook» |
| Juega a Blasfemus en Steam. | «Juega a Blasphemous en Steam» |
| Juega a Brauhal en Steam. | «Juega a Brawlhalla en Steam» |
| Juega a Bouchut-Rulette en Steam. | «Juega a Buckshot Roulette en Steam» |
| Juega a Dead Ast Disco Ensting. | «Juega a Dead as Disco en Steam» |
| abre task en steam | «Juega a DUSK en Steam» |
| g. Aurex Otta y Miami, en Steam. | «Juega a Hotline Miami en Steam» |
| Juega a Halo de Master East Collection en el St. | «Juega a Halo: The Master Chief Collection en Steam» |
| Juega a Left Ford Dead Dunst en Steam. | «Juega a Left 4 Dead 2 en Steam» |
| juega arris con frain dos en steam | «Juega a Risk of Rain 2 en Steam» |
| Juega a Super Hot Ennisting. | «Juega a SUPERHOT en Steam» |

## Frases propias

Pulsa el botón de ajustes (el engranaje) de la cabecera o del popup para abrir
**Configuración → Comandos de voz**. Busca una acción o selecciona una secuencia
**TAS**, escribe una frase por línea y pulsa **Guardar frases**. **Probar frase**
muestra qué acción activaría el texto y reconoce las frases del borrador sin
ejecutarlas. Si una frase ya está asignada, el editor identifica la acción
existente. El registro y la traza se gestionan en la pestaña **General**.

## Animación de voz

En **Configuración → Animación de voz**, elige el estilo del indicador.
**Simular voz** permite comparar las animaciones. El panel de voz usa la
intensidad del micrófono y guarda el estilo elegido para la próxima sesión.

## Si algo no funciona

La **traza de voz** viene activada: en `logs/zero_ui.log` verás cada intento con
la transcripción y la decisión, por ejemplo:

    Voz [orden] Moonshine="Abre Bloomstreet." | aceptada: abre blood strike
    Voz [orden] Moonshine="" | sin transcripción

Zero tolera nombres de apps mal pronunciados o pegados («bloomstreet»,
«abre bloodstrike», «abre halo»): los compara con las apps instaladas por
sonido y por prefijo. Si una frase no aparece como «aceptada», añádela en
**Configuración → Comandos de voz** o apaga la traza en **General**.
