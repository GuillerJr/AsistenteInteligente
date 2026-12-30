# Disposición y navegación de la ventana del chat

El punto 16 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md) añade
`screen` para ordenar la ventana nativa que originó el turno de Jarvis.

## Contratos observados con REA

Los lotes OC-38Y y OC-38Z analizan selecciones inertes de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo se contrastó con
su objeto Git. El registro conserva las huellas de las selecciones y los
Evidence IDs. El análisis es estático y se limita a los archivos
seleccionados. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-38Y | Seis fuentes del esquema, la herramienta, el origen del turno, la revalidación de autoridad y el diagnóstico de portal. Cero fallos de análisis y 914 incógnitas semánticas. | `ev_2c289fcd00b02046b47d5923cf8267e85bbdd568d181c0e2d5f98f54238abfd2` |
| OC-38Z | Seis fuentes del adaptador de UI, el reducer de paneles, la persistencia, el foco, la navegación y las superficies por sesión. Cero fallos de análisis y 2.150 incógnitas semánticas. | `ev_07008d529b3050038975d7031a7bace3c4af6ab9c4394feb98229b424a294d5c` |
| OC-40S | Cinco fuentes de selección, autoridad y comprobación de portales. Cero fallos de análisis y 888 incógnitas semánticas. | `ev_e9eaf0456284ed7fe169e50f4160b2fa98fec17443c583ed816d7b7294471c7b` |

La herramienta transforma acciones tipadas en comandos de `ui.command` y
requiere la capacidad `ui-commands`. El gateway captura la conexión del
cliente que admite el turno y revalida la identidad y la autoridad antes
de enviar el comando a esa conexión. `sessionKey` identifica el chat
destino. La selección del solicitante usa la identidad capturada en el
turno, o un participante admitido, con comprobación de vigencia. La pérdida
del cliente produce un error de disponibilidad. [Herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/screen-tool.ts#L140) ·
[Captura de la conexión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/chat-send-user-turn.ts#L245) ·
[Selección y entrega](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/ui-command.ts#L65)

El cliente aplica división, foco y cierre a una disposición local. Para
dividir desde un chat explícito, exige que su panel esté presente. El cierre
recalcula el foco y la disposición restante. La navegación actualiza la ruta
del chat y la apertura de una superficie conserva la sesión a la que iba
dirigida. La superficie admite expansión y acoplamiento a la derecha o
abajo. Ocultar una superficie modifica su visibilidad y conserva los
recursos subyacentes. [Aplicación de los comandos](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/pages/chat/chat-page-state.ts#L273) ·
[División y foco](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/pages/chat/split-layout.ts#L175) ·
[Superficies por sesión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/pages/chat/chat-pane-session-panel-toggle.ts#L126)

El resultado ordinario `ok` confirma que el gateway despachó el comando.
La apertura de un portal puede añadir un diagnóstico correlacionado con un
ID del gateway, la conexión receptora y el portal solicitado. La espera
termina a los ocho segundos o al desconectarse el destinatario. Incluso
la detección de alcance de red se conserva como presentación sin verificar.
[Correlación y plazo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/ui-command.ts#L31) ·
[Resultado](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/ui-command.ts#L150)

## Recorrido de Jarvis

1. El agente consulta `screen` con `status` para obtener la identidad y
   revisión de la vista. Cada cambio exige una aprobación nueva para la
   ventana, la sesión de origen y los argumentos exactos. El trabajador
   nativo usa el canal firmado y comprueba que el trabajador, la ventana y
   el chat de origen sigan vigentes. La navegación se limita a sesiones
   legibles y activas. El acuse durable conserva la acción y la huella
   de su resultado. Los identificadores de los paneles y la ventana se
   devuelven al turno autorizado.
2. El panel principal conserva la conversación y su compositor. La
   división a la derecha o abajo admite hasta tres transcripciones de
   solo lectura. Se puede enfocar cualquier panel, cambiar su conversación
   y cerrar cada referencia por separado. La navegación del panel principal
   usa la ruta habitual del chat y conserva el ámbito de las ejecuciones
   en segundo plano.
3. El agente puede mostrar u ocultar la barra de sesiones y las vistas
   del inspector, incluidos los procesos y portales. La acción cambia la
   visibilidad. Procesos, sesiones y portales mantienen su ciclo de vida.
   El controlador comprueba el estado resultante antes de acusar la
   operación. El acuse acredita estado de presentación en Jarvis y la
   comprobación por píxeles queda fuera de este recorrido.

## Cuatro paneles y acoplamiento

El 12 de diciembre de 2026 se amplió la disposición a partir de los
contratos de OC-38Y y OC-38Z. En el menú **Paneles**, el dueño puede
añadir una referencia a la derecha o abajo y después enfocarla, moverla
o cerrarla. El menú de conversaciones de cada referencia cambia solo
ese panel. La columna derecha reparte la altura entre sus referencias.
La fila inferior reparte el ancho. Si el espacio es insuficiente, la
ventana permite desplazarse y lleva a la vista el panel que toma el foco.

| Acción de la herramienta | Alcance de la revisión |
| --- | --- |
| `split_right`, `split_down` | Abren o sustituyen la vista indicada por `pane`. Se admite `secondary`, `tertiary` o `quaternary`. Omitir el panel conserva el comportamiento de `secondary`. Si se omite el destino se usa el chat del turno. |
| `dock_right`, `dock_down` | Reubican una referencia abierta, mantienen la transcripción y le dan el foco. |
| `focus`, `navigate` | Admiten las tres referencias y `primary`. La navegación exige el identificador y el modo temporal del destino. |
| `close_pane` | Cierra una referencia concreta. Los demás paneles conservan su identidad. Si se cierra el que tiene el foco, este vuelve al principal. |

El menú asigna la primera posición libre. El agente siempre elige una
posición revisable. Una referencia al chat A puede coexistir con otra
al mismo chat. Cada una conserva su propio destino y contiene como
máximo 50 mensajes. Al dejar de estar disponible un chat se retiran
todas sus referencias. El cierre de la ventana y la reconexión invalidan
las revisiones anteriores y vacían las referencias.

El acuse nativo de éxito `jarvis.screen.v2` identifica el panel de la
operación. El estado incluye `primary`, `secondary`, `split` y
`additional_panes`, donde cada posición adicional abierta contiene
solo `scope` y `split`. El núcleo comprueba la ventana, la revisión,
el panel, la dirección, el foco, el destino y la legibilidad de todos los
chats devueltos según la operación. Conserva compatibilidad con los
acuses v1 de las órdenes originales. Las órdenes nuevas exigen v2.
Una respuesta incongruente deja el efecto sin confirmar e impide
repetir automáticamente el cambio.

Se añadieron [casos de IPC y acuses inválidos](../../tests/test_screen_tools.py),
[validación de solicitudes](../../native/JarvisDesktop/Tests/AppLayoutTests/ScreenApprovalTests.swift)
y [casos de estado y tamaño](../../native/JarvisDesktop/Tests/AppLayoutTests/ScreenPresentationTests.swift).
El [caso AppKit](../../native/JarvisDesktop/Tests/AppLayoutTests/NativeScreenIntegrationTests.swift)
se amplió para solicitar cuatro transcripciones, cotejar sus regiones,
reubicar una referencia y cerrar otra intermedia. La evidencia histórica
siguiente corresponde al recorrido de dos paneles. En la
[ejecución de ca9e87e3](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48995406349)
pasaron los acuses de apertura y foco, pero venció la detección visual de
cuatro vistas. El recuento de áreas de desplazamiento usaba umbrales
que podían excluir paneles válidos o incluir otros controles. Esa versión
no registró las dimensiones de cada vista. La comprobación posterior
identifica cada transcripción por panel en la ventana activa, verifica el
contenido sintético esperado y mide la disposición de las cuatro áreas
visibles sin solapes. Consultar la CI del cambio antes de acreditar el caso.

## Inspector de la ventana

OC-38Y y OC-38Z distinguen el chat al que va dirigida una orden de la
posición que ocupa una superficie. En Jarvis, `show_surface` y
`hide_surface` se limitan al selector de la ventana activa y a la barra
lateral. El selector y la tarjeta de aprobación utilizan el mismo catálogo.

| Grupo | Identificadores |
| --- | --- |
| Conversación | `dashboard`, `coordination`, `projects`, `context`, `delegation`, `queue` |
| Configuración visible | `clients`, `tools`, `memory`, `mcp`, `agents`, `skills`, `plugins`, `schedules`, `telegram` |
| Dispositivos y servicios | `desktop`, `browser`, `terminal`, `portal` |

El menú de posición permite acoplar el inspector a la derecha o abajo
y ampliarlo reservando espacio para la conversación. Se puede ajustar
por arrastre la altura o el ancho del panel acoplado. El agente puede
solicitar `placement` con `right`, `down` o `expanded` al mostrar una vista.
Omitir la posición conserva la actual. La barra lateral y el cierre no
admiten este parámetro. Un cambio manual de posición retira la revisión.

La aprobación incluye el nombre del panel y advierte de la visibilidad
de datos locales. No concede permisos para usar los controles, conectarse
a cuentas o leer el contenido del panel. La herramienta rechaza desplazar
una aplicación MCP activa, en curso o con cierre sin confirmar. Solo
se puede ocultar el inspector si el destino solicitado sigue visible.

El acuse `jarvis.screen.v3` devuelve el identificador del panel y su posición
o ambos nulos si está cerrado. Sigue admitiendo acuses anteriores para
operaciones antiguas. Una posición cambiada, un destino distinto, campos
adicionales o el uso de un acuse antiguo para una operación nueva dejan
el efecto sin confirmar. Se añadieron casos por IPC, pruebas de selección
y revisión en Swift y una prueba de la ventana con el inspector de memoria.
Codex real abrió Memoria en posición expandida en el [ensayo de A-60](#cuatro-paneles-y-teclado-en-macos).

## Selección de un portal del chat

OC-40S estudia el [destino por identificador en la herramienta de OpenClaw](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/screen-tool.ts#L106-L145)
y la [autoridad del comando de ventana](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/ui-command.ts#L150).
Jarvis integra la selección en la acción existente.

1. Usar `portal_list` en el chat de origen y `screen` con `status` para
   identificar la ventana y su revisión.
2. Solicitar `show_surface` con `surface=portal`, `view_id`,
   `expected_revision` y el `portal_id` exacto de 32 caracteres hexadecimales
   en minúsculas. Se puede indicar la posición. Omitir el identificador
   sigue mostrando el listado general.
3. Revisar el destino antes de aprobar. Jarvis vuelve a consultar el
   listado firmado en el cliente. Solo la ventana vinculada destaca la
   entrada. No solicita la URL privada ni abre el navegador.
4. El acuse dirigido `jarvis.screen.v4` exige el mismo `screen.portal_id`
   y un portal vigente. Una respuesta antigua, un ID diferente o el cierre
   durante la confirmación impiden acreditar el efecto. No hay reintento.
   El acuse describe la selección del inspector. La disponibilidad del
   servicio y el contenido del enlace deben comprobarse aparte.

En [15b35b37](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49021576582),
el caso de AppKit terminó con `InvalidTransition` al añadir la comprobación
visual. La primera prueba recorría objetos de accesibilidad de toda la
ventana. Para acotar la observación, la etiqueta «Enlace seleccionado»
usa un campo de texto estático de AppKit. El caso comprueba que hay una
sola etiqueta visible en la ventana activa, con el texto y el identificador
del segundo de dos portales homónimos. Cualquier petición de la URL privada
desde la vista durante esa selección hace fallar el caso.

El caso de AppKit exige ahora dos portales WebSocket de igual etiqueta,
puerto y ruta. Comprueba los dos identificadores del listado y la marca
visible del segundo. La [prueba de emisión](PHASE_A_PORTAL.md#portales-con-el-mismo-destino)
coteja por separado el acuse v4 con el objetivo seleccionado y comprueba
la continuidad de otro chat al cerrar la conexión.
Codex eligió el segundo identificador del listado en [la prueba por IPC](qa/fase-a-codex-20261226.json).
Las dos aprobaciones de `status` y `show_surface` se vincularon a la misma
sesión. El receptor sintético comprobó la revisión y el ID antes de
confirmar la selección. En la [CI de macOS de la misma revisión](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52001556977),
AppKit verificó por separado la marca en la ventana exacta. WebKit
comprobó la apertura explícita y la presentación de los mensajes como
texto inerte.

El [recorrido local del 26 de diciembre de 2026](qa/relay-portales-reinicio-20261226.json)
reunió Codex con ChatGPT y el controlador nativo en `2fde21fc`. En la vista
de accesibilidad se distinguieron dos portales de igual destino en A y uno
en B. Codex listó los de A, consultó `status` y solicitó `show_surface`
para el segundo. Las dos operaciones de ventana recibieron aprobaciones
distintas. La revisión 6 y el enlace de la ventana coincidieron con el
acuse dirigido `jarvis.screen.v4`. En el inspector expandido solo el segundo
portal de A quedó destacado. El foco no abrió el navegador ni contactó al
origen. La [lectura de las emisiones](PHASE_A_PORTAL.md#portales-con-el-mismo-destino)
se hizo después, con clientes locales de prueba.

[Pruebas de autorización y acuse](../../tests/test_screen_tools.py) ·
[Portales y límites](PHASE_A_PORTAL.md#texto-en-vivo)

## Cualificación de la ventana nativa

La CI de macOS Apple Silicon ejecutó `NativeScreenIntegrationTests` en
`4e01dca227318faa1d3dfaf89634c3c600028f73`. El caso montó la vista de
producción `ContentView` en una `NSWindow` con dos chats sintéticos. Usó
el servicio local y el trabajador nativo mediante IPC firmado, con
aprobaciones sintéticas de uso único y un proveedor de prueba.
[CI remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42918785736) ·
[Caso nativo](../../native/JarvisDesktop/Tests/AppLayoutTests/NativeScreenIntegrationTests.swift)

| Comprobación | Resultado observado |
| --- | --- |
| División y cierre | `split_down` pasó de una transcripción a dos regiones de desplazamiento apiladas, alineadas y sin superposición. `close_pane` devolvió la ventana a una transcripción. |
| Foco y navegación | El panel de referencia tomó el foco al dividir. La herramienta enfocó el principal, lo cambió de A a B y luego cambió el secundario de B a A. Se comprobó el ámbito y el texto de cada chat cargado. |
| Acuse de la ventana exacta | El acuse firmado devolvió la acción, `view_id`, revisión y ámbitos de la ventana vinculada. Se cotejó la huella del resultado con el acuse del servicio y la del texto entregado al turno con el recibo durable. |
| Segunda ventana activa | Con la original aún visible, el trabajador devolvió `screen_window_unavailable` y conservó su foco y revisión. Al volver a la ventana vinculada, se aprobó y aplicó una solicitud nueva con el mismo `view_id`. |

La suite remota ejecutó 875 casos XCTest con cero fallos. Los 25 casos
Python focales pasaron con un pico temporal de 3,54 MiB y limpieza
confirmada. Incluyen el rechazo, antes del despacho, de la navegación
hacia un chat privado de otro dueño.
[Contratos Python](../../tests/test_screen_tools.py)

Este recorrido acredita la geometría de la división vertical, el foco
de panel y la navegación interna en AppKit.

La [CI de 8e03ec23](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48999799495)
aprobó las 925 pruebas Swift. El caso de la ventana exacta tardó 5,343 s y
verificó las cuatro transcripciones con los rectángulos de SwiftUI de cada
panel asociados a la ventana activa. Se probaron foco, navegación y cierre,
además de los cambios de tamaño y de posición del inspector de memoria.

## Cuatro paneles y teclado en macOS

El 30 de diciembre de 2026 se contrastaron los seis archivos de OC-38Z
con sus objetos Git y se repitió la lectura estática acotada con REA.
La huella de conjunto coincide. Persisten las 2.150 incógnitas semánticas.
Los [recibos de A-60](qa/a60-paneles-20261230.json) distinguen la referencia, las ventanas de QA,
sus huellas y los resultados de Codex con ChatGPT. Los ensayos usaron la
app de QA de GitHub Actions, un servicio local y conversaciones sintéticas
en un Mac. La prueba de escritorio utiliza Python externo. La compilación
autocontenida se comprueba por separado en CI.

### Uso del teclado

| Atajo | Acción en la ventana activa |
| --- | --- |
| ⌥⌘1 a ⌥⌘4 | Enfocar el principal o una referencia abierta. |
| ⌥⌘I | Mostrar u ocultar el inspector. |
| ⌥⌘↓ y ⌥⌘↑ | Pasar a la vista siguiente o anterior con el inspector abierto. Al llegar al extremo, volver al otro lado. |
| Tab y Espacio | Elegir y pulsar un botón de decisión en la tarjeta de automatización. |

Los comandos pertenecen a la escena vinculada. El inspector conserva
las restricciones de una app MCP en curso. Solo se escribe en el chat
principal. Se revisaron el selector y el contenido accesible de las
19 vistas, el recorrido circular y el cambio de sentido. Codex abrió
Memoria en modo expandido y el atajo ocultó el inspector. La selección
de una vista no acredita todas sus operaciones internas.

### Ventana y recibos

En la [primera compilación de los atajos](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52675217371) se verificaron
primero por menú los cuatro textos A, B, C y D en regiones distintas.
El cierre del tercero conservó el cuarto en su posición lógica. La consulta
al terminar el acceso oficial devolvió `screen_window_unavailable`.
Se conservó el rechazo sin contarlo como acuse positivo.

En otro perfil, Codex consultó la ventana, abrió B a la derecha, C y D
abajo, enfocó C y cambió D por E. Las solicitudes se aprobaron una por una.
Los mensajes de B, C, D y E conservaron su texto inicial. La consulta tras
recorrer los cuatro atajos confirmó el cuarto panel activo. Al cerrar las
referencias se conservó A. Con el teclado se rechazó una tarea periódica
y se permitió guardar un flujo de dos pasos. Quedaron cero tareas y el
flujo en pausa en el paso cero. Empezar requiere otra aprobación.

El supervisor detuvo tres tramos por caída del espacio libre global.
El máximo medido en el volumen privado fue de 225,4 MiB
sobre 768 MiB. La medida global no permite atribuir la diferencia a
Jarvis. Se verificó la identidad de los cinco chats y de la misma ventana
al retomar. Se rechazaron dos solicitudes inconclusas. Los doce recibos
de operación coinciden con los eventos y SQLite. Se cerró el proceso y
se desmontó el volumen. El acta conserva huellas sin transcripciones
del proveedor, credenciales ni capturas completas.

### Recuperación del foco

La navegación entregó el cuarto panel en la revisión 6. Al reactivar la
ventana, Accesibilidad indicó el tercero y la siguiente consulta confirmó
esa desviación en la revisión 7. Ahora Jarvis descarta eventos de foco de
ventanas inactivas y concilia la referencia al volver a la ventana vinculada.
El ajuste respeta las solicitudes nuevas y los campos de edición.

La [CI de c2b4fe7e](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52680274862) cambia el foco de C a E al navegar, activa
una segunda ventana de control y exige el mismo estado firmado al volver,
incluidos los cuatro destinos, el foco y la revisión. El servicio rechaza
un cierre basado en una revisión anterior aunque el foco haya vuelto
a su posición original. Los [contratos Python](../../tests/test_screen_tools.py)
cubren el rechazo de acuses con destino, distribución, foco o revisión
incompatibles. Los [casos del inspector](../../native/JarvisDesktop/Tests/AppLayoutTests/ScreenPresentationTests.swift)
cubren las vistas, sus posiciones y la caducidad de una revisión anterior.

El ensayo local de la versión corregida usó Codex real. Un intento de
acceso anterior venció y se descartó un arranque con el Mac bloqueado.
Con el Mac desbloqueado, Jarvis conectó el perfil nuevo a ChatGPT.
Los siete recibos corresponden a la consulta inicial, la apertura de
tres referencias, el foco en C, la navegación de D a E y la consulta final.
Tras ocultar y reactivar Jarvis, Accesibilidad señaló el cuarto panel
con E y REA observó B, C y E en la misma ventana de A. La consulta de
Codex confirmó el mismo estado y la misma revisión 6. Se cotejaron los
objetos completos sin depender del orden de sus claves. Los cuatro
atajos llevaron el foco de teclado al panel indicado.

### Qué comprueba cada entorno

En CI, XCTest aloja la conversación en una `NSHostingView` con un proveedor
sintético. La lectura adicional desde una vista de fondo terminó con
`InvalidTransition` en [a4101028](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52686041177).
En [b464ac08](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52689663100)
la ventana estaba visible y activa, pero el observador de `FocusState`
no registró el tercer panel. Se retiró ese observador de diagnóstico.

El [caso de AppKit](../../native/JarvisDesktop/Tests/AppLayoutTests/NativeScreenIntegrationTests.swift)
exige una solicitud de foco por orden, ninguna por el rechazo ni por
la reactivación, cuatro regiones visibles y el mismo estado firmado
al volver. Python coteja la navegación desde el tercer panel con la
consulta posterior. Para acreditar qué panel recibió el teclado se
compararon los datos de Accesibilidad en el Mac y los acuses de Codex
real. El acta identifica la compilación `c2b4fe7e` usada en ese recorrido.

[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
