# Comandos de voz de Zero

Di la frase grabada para **«Oye Zero»**, espera el aviso y da la orden.
El patrón acústico y la transcripción de la frase se comprueban antes de activar Zero.
El popup muestra **«Pídeme algo»** tras cinco segundos sin una orden. Si pasan
otros cinco segundos sin una orden válida, se cierra. También puedes decir
**«cerrar»** o pulsar la **X**. Una orden válida reinicia la espera.

## Manos libres

En **Configuración → Calibración de voz** hay una casilla para escuchar sin
repetir **«Oye Zero»** en cada orden. Al activarla, Zero empieza a escuchar de
inmediato y mantiene la sesión abierta tras cada orden: puedes encadenar varias
sin volver a llamarlo. El cuadro indica *Manos libres* y se cierra cuando no hay
voz; di **«cancela»** o pulsa la **X** para salir del modo. Se guarda entre
reinicios.

## Pulsar para hablar

En **Configuración → Calibración de voz → Pulsar para hablar**, elige
**Suprimir** (Delete), una tecla F1–F11 (excepto F8) o escribe una combinación
como `Ctrl+Alt+M`. Pulsa **Guardar**. El atajo funciona con el chat oculto y
la tecla sigue haciendo su función normal en Windows: Zero solo la escucha.
Si prefieres que ninguna pulsación normal coincida con el dictado, usa una
combinación como `Ctrl+Alt+M`. Usa **Desactivar** para dejar de escucharla.

Mantén la tecla, di una orden entrenada y suéltala. Zero comprueba la orden
solo con el perfil acústico grabado en **Calibrar voz**. Zero conserva una
fracción de segundo de audio anterior y posterior a la tecla para no perder
el inicio ni el final de la orden, aunque sueltes enseguida. Si Zero te ofrece
opciones, mantén la tecla de nuevo para decir la respuesta entrenada.
Para pedir una canción en Discord, mantén la tecla y di la frase entrenada
«Pon en Discord la canción». Suelta la tecla y, cuando Zero pregunte cuál,
di el título y el artista. También puedes mantener la tecla de nuevo para
dictar el título. Para las preguntas abiertas, usa «Oye Zero» o el chat.

## Comandos y preguntas

| Di | Qué sucede |
| --- | --- |
| «Abre Discord» | Abre Discord de escritorio. |
| «Modo desconectado» | Pone tu presencia en **Invisible** en Discord y Steam. Repite la misma orden para volver a **En línea** si ambos ya están invisibles. |
| «Discord», «Llamada disco», «Llamada de Discord», «Únete a la llamada» o «Métete a la llamada» | Pregunta «¿Juegos o Hablar?». Responde con el canal. |
| «Llamada de Discord en Juegos» o «Métete a la llamada en Hablar» | Selecciona ese canal de Los Papus. |
| «Canales de Discord», «Elige un canal de voz» o «Canales de voz» | Muestra un panel con los canales de voz de todos tus servidores (requiere el vínculo RPC). |
| «Opción uno», «Opción dos»… con el panel de canales abierto | Entra en ese canal de voz en segundo plano. |
| «Siguiente» o «Cerrar» con el panel de canales abierto | Pasa a la siguiente página o quita el panel. |
| «Abre una herramienta» | Pregunta por Calculadora, Bloc de notas o Paint. |
| «Abre un navegador» | Pregunta por Chrome u Opera. |
| «Abre un sitio» | Pregunta por YouTube, Netflix o Wikipedia. |
| «¿Qué hora es?» o «Dime la hora» | Muestra la hora local. |
| «¿Qué día es hoy?» o «¿Cuál es la fecha?» | Muestra la fecha local. |
| «Explota» | Colapsa un núcleo estelar en el centro del monitor, lanza una onda de plasma y hace temblar brevemente la imagen. |
| «Pon música» | Reanuda YouTube Music en el navegador de Zero o pone una canción al azar de la portada. |
| «Pon la canción Instant Crush de Daft Punk» | Busca coincidencias y muestra un panel numerado para elegir cuál reproducir. |
| «Siguiente» con el panel de canciones abierto | Muestra la siguiente página de resultados y reinicia los 30 s de dictado. |
| «Cerrar» con el panel de canciones abierto | Quita la lista de canciones. |
| «Pon en Discord la canción» | Pregunta el título y el artista. Al elegir un resultado, envía su enlace con `m!play` a `#general` de Los Papus. |
| «Pausa la música» | Pausa YouTube Music en el navegador de Zero. |
| «Reproduce la música» o «Reanuda la música» | Reanuda la canción desde donde quedó. |
| «Siguiente canción» o «Canción anterior» | Cambia de pista en la cola de YouTube Music. |
| «Sube el volumen de la música» o «Baja el volumen de la música» | Sube o baja el volumen de YouTube Music en pasos de 10 % desde el navegador de Zero, en segundo plano y sin quitar el foco. También acepta «de YouTube Music», «de Zero» o «del reproductor». |
| «Abre reproductor de música», «Abre música» o «Abre Music» | Abre YouTube Music en el navegador de Zero, maximizado. |
| «Abre Netflix» o «Abre Netflix con el perfil Messi» | Abre Netflix en Opera y selecciona el perfil Messi. |
| «Log», «Abre el log» o «Abre los registros» | Abre el visor de registros de Zero con filtro y actualización automática. |
| «Cerrar», «Cierra» o «Cierra el popup» | Cierra el popup de voz. |

Para entrar en llamadas de Discord en segundo plano, vincula una aplicación con acceso RPC en **Configuración → General → Vincular Discord…**. Consulta la configuración inicial en el README. Con el vínculo, «Canales de Discord» lista todos los servidores y canales de voz de tu cuenta; no hace falta marcar puntos TAS. «Sal de la llamada» funciona también sin vínculo: Zero pulsa **Desconectar** en el panel de voz de Discord y comprueba que desaparece.

Si Zero muestra «Discord necesita el foco», cambia a Discord con Alt+Tab en un máximo de 12 segundos. Zero continúa con el canal que ya elegiste.

Para cambiar la presencia, deja abiertos Discord y Steam con la sesión iniciada.
Discord pasa brevemente al frente y Zero muestra el resultado de cada aplicación.
También puedes escribir la orden en el chat. Para usar solo reconocimiento
acústico, entrena la frase en **Calibrar voz → Zero → Presencia**.

## Multimedia y salida de audio

«¿Qué está sonando?» despliega debajo del panel de voz una tarjeta con la pista
que reproduce el **navegador de Zero**: título, artista, portada y si está en
pausa. No lee la sesión multimedia de Windows ni el audio de Opera u otros
programas; si el navegador de Zero no está reproduciendo nada, la tarjeta lo
indica.

«Cambia el audio al monitor», «pasa el sonido a los audífonos» y «audio a la
PC» seleccionan las salidas que configures en `.env`. También acepta
«pon el audio en los cascos», «manda el sonido a las bocinas», «audio a la
pantalla» o «cambia a auriculares». Usa sus nombres exactos en Windows para
`ZERO_AUDIO_OUTPUT_MONITOR`, `ZERO_AUDIO_OUTPUT_HEADPHONES` y
`ZERO_AUDIO_OUTPUT_PC`; si el nombre se queda corto («LG FHD»), Zero lo
empareja con la salida única que lo contenga.

Cuando dos frases de audio se parecen, Zero elige la más cercana y lo anota en
el log con las distancias. Si el nombre configurado no existe, el aviso lista
las salidas activas para corregir el `.env`.

## Calibrar la voz

**Calibrar voz** tiene un buscador y un filtro **Solo pendientes**. Cada fila
lleva «✓» si ya tiene las muestras necesarias y «·» si le faltan. Con
**Intro** grabas sobre la orden seleccionada.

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

Pide un título y elige una de las opciones numeradas con su portada. Al
aparecer el panel, di «opción uno», «opción dos», etc. Zero escucha esa
elección durante 30 segundos y cierra la lista al vencer el plazo. El panel de voz queda encima de la lista (mismo
ancho y misma pantalla que el cuadro) para que veas cuándo está escuchando.
También puedes escribir «opción dos» en el chat de Zero. En **Calibrar voz →
Música → Elegir canción**, graba tres muestras de cada opción que quieras
entrenar.

Si ninguna de las seis canciones es la que buscas, di «siguiente» (o escríbelo
en el chat) para ver la siguiente página. Cada «siguiente» reinicia los 30
segundos de dictado. Di «cerrar» para quitar la lista. «Siguiente» se calibra
en la misma pantalla que las opciones. Si no aparece ninguna, usa el botón
**Cerrar** del panel.

Zero reproduce la pista elegida en **Zero · Navegador**. Si la ventana está
cerrada, se inicia en segundo plano al elegir la pista. Di «Abre reproductor de
música» (o «Abre música», es la misma orden) para verla maximizada y al frente
en la barra de tareas; **Abrir navegador de Zero…** en el menú hace lo mismo.
La **X** oculta la ventana: la música sigue sonando y el navegador no aparece en
la barra de tareas. Vuelve a abrirla con esas mismas órdenes. Para cerrarla de
verdad y liberar WebView2, usa **Cerrar navegador de Zero** en el menú.

«Pon música» reanuda lo que estuviera sonando; si no hay nada cargado, elige
una canción al azar entre las de la portada de YouTube Music y la confirma.

Para usar Jockie Music, di la frase entrenada «Pon en Discord la canción» y
espera la pregunta antes de dictar el título. En el chat puedes escribir la
orden y el título juntos. La selección envía `m!play` con el enlace de la pista
desde tu cuenta en el chat de **Los Papus → #general**. Únete a la llamada donde
quieres escuchar la canción. Zero comprueba el canal y el texto del comando
antes de enviarlo. Discord toma el foco para escribir y enviar el comando.
Zero lo devuelve a la ventana anterior enseguida y verifica la publicación
en segundo plano.

En **Calibrar voz → Discord → Música → Pon en Discord la canción**, graba
tres muestras de «Pon en Discord la canción», sin añadir un título. Puedes
probar el reconocimiento desde esa pantalla. Zero abre el dictado con el
perfil acústico. Para el título y el artista usa Moonshine Small Streaming
en español. Puedes seleccionar inglés con `ZERO_DISCORD_TITLE_LANGUAGE=en`
en `.env` y reiniciar Zero.

Moonshine transcribe los títulos de las canciones y admite órdenes con títulos
distintos sin entrenamiento previo. También distingue «Pon música» de «Modo IA»
por las palabras si las plantillas acústicas se cruzan. Puedes entrenar «Pon
música», pausa, reanudación, siguiente, anterior y apertura del reproductor en
**Calibrar voz → Música → YouTube Music**.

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
Calibra «Abre Netflix con el perfil Messi» en **Opera → Abrir Netflix · Messi**.
Los controles del reproductor se calibran en **Música → YouTube Music**.

**Probar reconocimiento** comprueba el audio del perfil seleccionado sin
ejecutar la orden. En **Muestras guardadas** puedes elegir una toma o el
promedio. Para quitar una toma, selecciónala y pulsa **Eliminar toma**. Para
quitar todas las de una orden, usa **Más → Borrar muestras**. Zero conserva
localmente las características acústicas de las muestras.

Para usar una frase entrenada, di «Oye Zero», espera la ventana de escucha
y luego di la frase. En modo acústico, una frase sin coincidencia clara no
ejecuta ninguna orden. Para habilitar la transcripción como respaldo,
desactiva **Usar solo reconocimiento acústico** en Configuración.

Para **«llamada disco»**, entrena también **Juegos** y **Hablar** como acciones hijas si quieres contestar por voz sin transcripción. En **Añadir orden → Acción padre**, selecciona **Llamada disco** para ver sus opciones. Al responder una pregunta de elección, Zero solo compara el audio con las opciones de esa pregunta; si no hay coincidencia acústica, transcribe la respuesta y la busca entre esas mismas opciones.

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
