# Producto, sesiones y coordinación avanzadas

El [acta de A-19](PHASE_A_AGENT_ISOLATION.md) recoge la separación de archivos,
memoria y credenciales para dos agentes en carpetas independientes.

El [acta de A-17](PHASE_A_COLLABORATION.md) acredita la atribución de la decisión
en la ventana y la retirada de la membresía de un cliente firmado.

**Corte del 27 de diciembre.** El [caso J6](qa/product-background-native-20261107-j6/SNAPSHOT.json)
acreditó el aislamiento entre chats. La [CI de `3502350f`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52073438633) aprobó
la navegación a una solicitud sintética existente en macOS. En A-64 queda
el recorrido desde la consulta inicial con destino simulado, además del
vínculo local y otras transiciones de PR. Consultar el [backlog](PHASE_A_BACKLOG.md#casos-condicionados-por-el-entorno)
antes de preparar una cuenta. Conservar la PR #2 sin repetir la subida.

Seguimiento del 4 de noviembre: la [CI completa de `46c10a1`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41890910372)
terminó **fallida**, con Swift como único paso fallido. Ubuntu aprobó 4062
pruebas Python (47 omitidas) y macOS 4109. Swift ejecutó 725 casos, una omisión
y siete fallos en cuatro métodos (213,929 s). El bundle y los restantes pasos
no convierten esos fallos en una cualificación aprobada.

La [comparación local con REA](qa/native-media-local-comparison-20261104/REA_SUMMARY.json)
conserva exactamente la misma identidad completa de fuentes: las 26 pruebas
reales pasaron en modo host sin Seatbelt, pero el control con Seatbelt volvió a
fallar con ocho afirmaciones. Ambos conservaron fuentes y cerraron grupo/cuota.
La diferencia observada es del aislamiento agregado local: no identifica una
regla concreta ni la causa de CI. Host mantiene cuota, plazo y recibo, pero
**no confina filesystem, red ni XPC**; no se presenta como sandbox.

El rápido de revisión 3 sí reconoció el marcador en la CI nueva, con callback
sin error y con resultados; el preciso devolvió `objc_missing_error` código 0,
con callback sin error ni resultados. Eso difiere del control Seatbelt físico,
donde el rápido devolvió Vision 8 (`VNErrorNotImplemented`). El Mac/SDK local
27.2 y CI macOS 27.0.1/SDK 27.0 difieren; la causa remota sigue sin atribuirse.
El selector optativo `predeterminado`/`27.2` del workflow focal ya tiene once
pruebas aprobadas (ocho nuevas), pero su ejecución remota 27.2 sigue pendiente.
La CI principal y la política OCR del producto no se han cambiado.

Pasaron 146 regresiones focales del supervisor en grupos de 89 y 57; los once
casos del selector se registran por separado, con sus propios árboles y recibos.
Son comprobaciones focales, no una suite completa ni aprobación del SHA futuro.
Se mantienen los fallos previos y la concesión IOSurface retirada por ineficaz.

[H](qa/product-background-native-20261104-h/SNAPSHOT.json) ya se ejecutó como
diagnóstico independiente. Un único run terminó conocido, limpio y sin
herramientas; B quedó vacío. El watcher falló su límite agregado: 263.399 frente
a 262.144 bytes. La UI observó inicialmente B vacío/desactivado durante A, pero
luego mostró A seleccionado sin retorno intencional del root; la causa sigue
sin resolver. El cierre GUI a los 492,207 s fue normal: seis identidades conocidas
ausentes, mismo lease libre y un desmontaje sin fuerza, sin señales a la app
ni incidencias registradas.
H **no está cualificado**. El metadato de dos cachés no cambió desde después del
arranque y antes del run; no acredita supresión universal al iniciar.

La [plantilla G](qa/product-background-native-20261104-g-template/SNAPSHOT.json)
permanece **NOEXEC**, sin cambios. Las suites completas siguen en CI y el dueño
autorizó el fallback local focal. Faltan la comparación remota 27.2 y la
cualificación completa/nativa. La fase A sigue abierta y B aplazada: **62 familias
parciales, 18 sin implementar y ninguna completa; REA 48 lotes y 186 rutas**.

El runner estándar ARM64 `xcode-27` mantiene todas las suites y presupuestos.
El recibo de entorno registra SO/SDK y herramientas reales; no equivale al
checkpoint macOS 26 ni reescribe sus fallos de capacidad. Las concesiones
optativas del focal local están delimitadas en [límites](TEST_RESOURCE_LIMITS.md):
no modifican el producto ni acreditan el cierre de servicios Apple externos.

Continuación solicitada el 30-10-2026. La implementación está conectada y la
[CI completa de `2c8259de`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41842491175)
aprobó 3980 casos Python en Ubuntu (47 omitidos), 4027 en macOS y 710 Swift
(una omisión, cero fallos), paquetes, bundle/helper, exportador nativo y smoke
de cierre por EOF. Los 25 casos nuevos del exportador pasaron en ambas plataformas.
Los recorridos finitos de clientes, Git, GitHub, preguntas, carpetas y paneles
conservan evidencia separada en el
[registro de cualificación](PHASE_A_PRODUCT_COORDINATION_QUALIFICATION.json).

La QA de octubre del artefacto `1b0a7ead` acredita la navegación por un clic físico
OS confirmado por el dueño. Con B seleccionado, el clic volvió a A: la interfaz
mostró «Prueba de aviso terminada», el control de avisos en 1 y «Chat abierto».
El mismo aviso pasó de `delivered` revisión 3 a `resumed` revisión 4. Hubo un
único run de Codex `completed`, resultado conocido, limpieza confirmada y cero
herramientas; B quedó vacío, con avisos desactivados y revisión 0.

El intento sigue parcial respecto de su plan de seis etapas: un índice AX
inválido y la respuesta rápida impidieron observar B mientras A seguía activo.
La navegación OS está cualificada en ese caso; el recorrido UI completo no.
El nuevo caso independiente E tampoco alcanzó esa etapa: su único run real
terminó sin llamar a la pregunta canónica ni a otra herramienta. Se observaron
las preferencias A/B antes y después. F observó B mientras A seguía activo,
pero se detuvo por el sublímite del proveedor antes de completar el recorrido.
Se conserva parcial y no se repitió su run. El bloque no se
presenta como completo: la matriz mantiene 62 familias parciales, 18 sin
implementar y ninguna familia amplia completa. La fase A sigue abierta y B
aplazada. En ese punto aún faltaba verificar una publicación real de GitHub.

El cierre de esta QA fue normal, sin señales: cuatro identidades conocidas
ausentes, el mismo lease libre y ambas cuotas desmontadas normalmente al primer
intento. El recibo de cierre conserva SHA-256
`8fd28daeb775a09fdc7cefa4989a368cc3cde9fc34230fefa56d8704f79578fe`.

El intento anterior de `4686f25` se conserva con su explicación: el dueño
confirmó que pulsó «Ver chat» dentro de Jarvis, gesto que consume la notificación
y retira su solicitud del sistema. Su ausencia posterior no demuestra un fallo
de envío; aquel ACK y `resumed` tampoco acreditaban por sí solos un clic OS.
El nuevo caso con clic físico no reescribe ese registro histórico.

La continuación cambia la etiqueta de `delivered` a «Aceptado por macOS» y
explica su límite en la propia fila. El adaptador inmutable usado por los
controles fija identidad, revisión y ambos valores al construirlos. Así un clic
antiguo no puede tomar la revisión actual y sobrescribir una preferencia nueva
del mismo chat. Una revisión obsoleta no envía RPC ni modifica el snapshot y
pide revisar los avisos actuales; un contexto que ya cambió se descarta sin
escribir errores en el nuevo chat. Las pruebas del adaptador y Store reales usan
barreras para A → B → respuesta A demorada → B → A, rechazo de contexto/revisión
y CAS vigente. Pasaron la CI remota exacta de `1b0a7ead`. Un valor AX de
preferencias que no coincidió con el snapshot RPC de B se conserva como
observación sin causa establecida, no como una fuga de permisos demostrada.

La primera CI de esa continuación (`3c35fa0`, ejecución `41115001544`) aprobó
3952 casos Python en Ubuntu (47 omitidos), 3999 en macOS, bundle y paquetes.
Swift ejecutó 708 casos con una omisión y dos fallos del único caso nuevo de
render, uno inesperado. Los seis casos del núcleo de avisos y los tres de
apariencia pasaron. El oráculo AX no informó el estado ni la etapa que no
coincidían; ese registro no acredita una fuga de preferencias ni una causa de la
ausencia del aviso. La segunda CI (`c403ba7`, ejecución `41118849186`) aprobó de
nuevo Python, bundle y paquetes; Swift ejecutó 708 casos, una omisión y un fallo.
El diagnóstico ahora identifica A inicial: 47 nodos, ningún control ni texto del
panel, ventana visible pero no principal, sin mutaciones. Nunca alcanzó B.

Ese extractor no permite evaluar la UI y se retira de las pruebas activas; su
código y ambos fallos permanecen en Git y en el registro. Se sustituye por los
contratos deterministas de inputs/Store, sin atribuirles cobertura de render.
La UI A → B → B tras completar A → A y el texto de aceptación siguen siendo
requisitos obligatorios del recorrido externo con CUA. E observó los valores
de A y B antes y después, pero no B durante A. El clic OS ya está
acreditado en la QA de octubre; aún falta esa observación durante el run. Ni un
snapshot RPC ni una representación AX sintética sustituyen esa evidencia.
En esos recorridos de octubre no se ejecutaron suites ni compilaciones locales.
La excepción focal del 4 de noviembre se registra por separado arriba.
CI conservará además el log ya acotado de Swift inmediatamente después de esa
suite, antes de Python, con `pipefail` y el código de salida original; las pruebas
del fragmento YAML verifican fallo 37, éxito 0, salida y archivo exactos.
Los [resultados vigentes de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/workflows/ci.yml?query=branch%3Amain)
deben contrastarse con el SHA exacto del código y del artefacto. La CI aprobada
de `1b0a7ead` no transforma los fallos de `3c35fa0` y `c403ba7` en éxitos.

## Reanudación del 4 de noviembre

La CI del mismo código `1b0a7ead`, intento 2, volvió a aprobar ambas plataformas:
3955 Python en Ubuntu (47 omisiones), 4002 en macOS y 710 Swift (una omisión,
cero fallos), paquetes y bundle autocontenido. Las referencias temporales de
octubre ya no conservan sus archivos originales; el registro distingue esa
disponibilidad actual de la custodia que se verificó al cerrar aquel recorrido.

Tres preparaciones nuevas terminaron antes de abrir Jarvis. La primera detectó
un recorrido de 2642 directorios repetido por bloque de descarga; las siguientes
conservaron sus límites y fallaron al transferir el ZIP de 299 MB, tanto por la
vía directa como por la referencia del conector. Cada cuota se desmontó
normalmente al primer intento, conservando su imagen y los recibos saneados.
No hubo inferencia ni se modificó la app instalada. Los códigos exactos y sus
límites están en el registro; no se atribuye una causa de red no establecida.

Para este único caso UI se añade un artefacto nativo de desarrollo separado,
producido desde el bundle ya compilado en CI. Exporta el ejecutable, el
lanzador, Info.plist y su sello nuevo; conserva las secciones de código y los
bytes del lanzador. Excluye runtime, configuración, perfiles y recursos ajenos.
Tiene manifiesto propio, límites de 32 MiB comprimidos y 128 MiB expandidos y
retención de 14 días. La CI exacta `2c8259de` aprobó el exportador y sus 25
casos nuevos; generó el artefacto nativo de 7.698.129 bytes que usaron D y E.
Pasaron también las suites completas, el bundle autocontenido y sus paquetes.
Estos resultados remotos no acreditan el recorrido UI pendiente.

La QA de desarrollo usó Python 3.11.15, fuentes seleccionadas y dependencias
locales copiadas a una cuota nueva, junto con Codex oficial 0.163.0. Falta
`soundfile` en ese entorno local y no se ejercitará audio: su importación es
diferida al decodificar Ogg. Esta selección verifica preguntas y aislamiento
de la interfaz; no cualifica distribución autocontenida, códecs ni todas las
capacidades. Cada proveedor fue nuevo y privado; el dueño completó el acceso
oficial de E.

La preparación D terminó en 45,472 s, pero el observador falló al confirmar
metadatos de proceso antes de admitir el caso. La recuperación posterior por
GUI cerró sus tres identidades conocidas y desmontó la cuota normalmente, sin
señales; no hubo login, modelo ni herramientas. Se conserva el cierre original
incierto por separado: el lock libre observado después de salir no tenía un pin
previo y no demuestra el cierre del mismo lease. Su
[snapshot saneado](qa/product-background-native-20261104/SNAPSHOT.json) conserva
las fuentes y ambos recibos, sin perfiles ni credenciales.

E corrigió únicamente la observación acotada de procesos y llegó al caso real.
CUA observó A con avisos habilitados/silenciados (1/1), B vacío y desactivado
(0/0), B todavía igual tras terminar A y A de nuevo en 1/1. El único run de
Codex terminó con resultado conocido y limpieza confirmada, pero devolvió
«Prueba de fondo terminada.» sin ninguna llamada de herramienta. No creó la
pregunta canónica: el probe de espera falló sus condiciones y no se intentó
responder ni repetir el run. La causa de la omisión sigue sin establecerse.

E salió por GUI a los 330,088 s: doce identidades conocidas ausentes, el mismo
lease libre y desmontaje normal al primer intento, sin señales ni fallos de
recursos. El pico de la cuota fue 561.090.560 bytes dentro de 2 GiB; el proveedor
alcanzó 106.471.424 bytes de su límite muestreado de 128 MiB. Se conservaron las
imágenes y los originales. El
[snapshot de E](qa/product-background-native-20261104-e/SNAPSHOT.json) separa
estas comprobaciones aprobadas del caso funcional incompleto. La observación
de B mientras A espera sigue pendiente; un cierre normal no la sustituye.

## Alcance de esta entrega

El caso F añadió una observación real de B vacío y desactivado mientras A seguía
«En curso», emparejada con un recibo firmado del mismo run `running`. Sigue
parcial: el proveedor superó su sublímite de 128 MiB antes del estado final; el
supervisor detuvo la app y se confirmó después la ausencia de sus cuatro
identidades, el mismo lease libre y el desmontaje normal. No se amplió el límite
ni se repitió la consulta. La [evidencia F](qa/product-background-native-20261104-f/SNAPSHOT.json)
conserva esa parada, sin presentarla como cierre GUI normal.

Los tamaños, sin leer contenidos, identificaron 170.102.784 bytes en el proveedor:
un catálogo remoto de plugins de 58.605.568 bytes y un repositorio temporal entre
sus mayores archivos. La configuración `apps=false` no desactiva la sincronización
de plugins del cliente oficial 0.163.0. Se añaden `features.plugins=false` y
`features.remote_plugin=false`, ambos necesarios para impedir también la
alternativa Git. Los peers de autenticación/protocolo y herramientas dinámicas
rechazan el arranque si falta cualquiera de esos bloqueos. Esta corrección debe
aprobar la CI exacta y un caso nativo nuevo antes de declararse verificada. No
explica por sí sola que E terminara sin invocar la pregunta.

- Proyectos, repositorios y worktrees propios: selección explícita, estado/diff,
  historial y efectos Git revisados, con conservación de trabajo y recibos.
- Integración GitHub mediante cuenta elegida, repositorio/destino exactos,
  lectura y publicación revisadas; ninguna credencial ambiental del dueño.
- Preguntas estructuradas, progreso, presencia, sugerencias, paneles declarativos
  y notificaciones locales optativas con navegación al contexto correcto.
- Workspaces simultáneos por conversación, agrupación y fijado; colaboración
  entre identidades locales admitidas y comunicación correlacionada entre agentes.
- Presupuestos de tokens/coste con reserva y conciliación. Un consumo o precio
  no informado permanece desconocido; no se presenta como cero.
- Clientes locales firmados para operar estas capacidades desde CLI/TUI y ACP,
  conservando las mismas barreras y aprobaciones del servicio.

Son ampliaciones de A-14/17/18/19/20/50/61/63/64/68/79 y de sus conexiones. No
habilitan por silencio un proveedor de inferencia nuevo, servicios cloud,
colaboración por Internet ni clientes iPhone. La fase B sigue aplazada.

## Contratos de integración

La autoridad de efectos continúa siendo la de Runtime. Una revisión de proyecto
o un mensaje entre agentes son datos; nunca crean una autorización de herramienta.
Cada ejecución fija su sesión, agente, cliente, carpeta física y generación. Los
callbacks revalidan ese ámbito antes del efecto y la revocación cancela el run.
La selección global de carpeta deja de ser el destino implícito de otras sesiones.

Los temporales conservan registros y respuestas sólo en RAM. Las respuestas a
preguntas usan un canal efímero al turno que las solicitó; el host no añade sus
valores a recibos, SQLite o logs. Si el modelo cita una respuesta en su texto,
ese texto sigue la política normal de conservación del chat. Las credenciales
se introducen en controles
seguros del host y no son argumentos de herramientas del modelo.

Git se ejecuta mediante argv, sin shell ni hooks/filtros del repositorio, con
programa explícito, identidad física, límite de salida/plazo y cierre confirmado.
La lectura de un repositorio requiere seleccionarlo. No se recorren repositorios,
historiales ni credenciales personales para descubrir proyectos.

## Pestañas y distribución del panel

La selección estática OC-38H estudió seis fuentes de OpenClaw fijadas a
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. La herramienta separa las
mutaciones de `board.update` del foco, que emite por `board.command`
al cliente de la sesión. El layout conserva los IDs de los widgets, exige
una permutación completa al reordenar pestañas y calcula la posición del
widget después de retirarlo de su ubicación anterior. Las huellas y los
identificadores de evidencia están en [REA_COVERAGE.json](REA_COVERAGE.json).
El análisis registró 1.708 incógnitas semánticas y se limitó a fuentes
estáticas. La ejecución de OpenClaw queda sin comprobar.

Jarvis conserva la separación entre el contenido declarativo publicado
por `publish_panel` y la estructura que muestra el cliente nativo.
`dashboard_read` consulta la estructura y revisión, sin devolver el
contenido de los widgets ni resolver sus fuentes. `dashboard` admite
`tab_create`, `tabs_reorder`, `focus_tab`, `widget_move`,
`widget_resize` y la importación revisada que se describe más abajo.
Los controles nativos del dueño usan el mismo contrato
de distribución por IPC firmado. El modelo necesita aprobación nueva
para cada mutación, ligada al turno, destino, identidad, revisión y
argumentos exactos. El destino es el panel del run actual por omisión,
o el panel del dueño o de un run exacto de la misma conversación.

Cada panel admite hasta ocho pestañas con ID estable y orden explícito. El
movimiento usa una posición base cero en el tab de destino después de
retirar el widget. Las dimensiones válidas son 1 a 12 columnas y 1 a 20
filas. Los paneles previos se proyectan en «Principal» con dimensiones
de 12 por 1. La republicación conserva ubicación y tamaño por ID para
widgets que siguen presentes. Al crear el primer tab en un panel vacío,
se enfoca ese tab. Jarvis registra el foco en la revisión del panel para
que el cliente nativo lo recupere junto con su estructura.

Las pruebas de contrato cubren el orden, el foco, los cambios de tamaño,
la compatibilidad con paneles anteriores y el rechazo de ámbitos ajenos
o revisiones vencidas.
[Dominio](../../tests/test_product_interactions.py) ·
[IPC y herramientas](../../tests/test_dashboard_tools.py)

La CI de `3e7125e69ed50888e97636dca5963970efc9cce0` aprobó Ubuntu, macOS
y el renderizado sintético a 320 y 560 puntos. A-61 sigue parcial. La
edición arbitraria de widgets de plugins y las variantes amplias de
dashboards remotos quedan fuera de este recorrido.
[Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42680161456)

### Widgets de extensiones en el panel del chat

REA OC-40K examinó cinco fuentes estáticas de `1e3ff306` que cubren la
propiedad del registro de capacidades, conflictos entre presentadores,
pruebas del panel y límites del HTML. Registró 40.383 bytes, 5.157 nodos
AST, 81 hallazgos y 1.010 incógnitas semánticas. La referencia quedó sin
ejecutar. Las huellas y los identificadores de evidencia constan en
[REA_COVERAGE.json](REA_COVERAGE.json).

En el chat local del dueño, `dashboard_read` con `include_plugin_widgets=true`
añade hasta ocho propuestas externas de extensiones habilitadas para el
agente actual, con un presupuesto de 10.000 bytes. Cada recurso debe
figurar en el manifiesto como `application/json` bajo `widgets/<nombre>.json`.
El archivo admite 16 KiB y su objeto normalizado 2.048 bytes. El objeto
define título, tipo y un dato. Los tipos `text` y `notice` llevan `text`,
`stat` lleva `value` de texto, `progress` lleva `value` numérico de 0 a 100
y `list` lleva `items` con hasta doce textos. Puede incluir `symbol` y
`color` del repertorio nativo.

La acción `dashboard.widget_import` requiere una aprobación nueva con la
propuesta literal en `plugin_widget`, la pestaña `tab_id`, el panel y su
revisión. El servicio comprueba el agente, la extensión, su revisión y las
huellas SHA-256 del paquete y del archivo antes de escribir y antes de
confirmar la transacción. Un mismo origen se admite una sola vez por
panel. La vista muestra la procedencia y conserva una copia estática al
desactivar la extensión. Una edición posterior del contenido pierde esa
procedencia. Las fuentes privadas, las acciones, HTML ejecutable y las
actualizaciones automáticas quedan fuera de este formato.

Las [pruebas del servicio](../../tests/test_dashboard_plugins.py) y del
[lector nativo](../../native/JarvisDesktop/Tests/DesktopCoreTests/ProductInteractionTests.swift)
cubren la aprobación, el rechazo, la sustitución, la revocación y la
identidad. Falta verificar esta importación con Codex real en la ventana
nativa. La cualificación siguiente corresponde a la distribución de los
widgets del panel.

El [ensayo de widgets por IPC](qa/paso-2-20261226.json) usó un ZIP de
prueba y un proveedor sintético. Se denegó una propuesta y se aceptó otra.
El duplicado no alteró el panel. La copia mantuvo su origen al desactivar la
extensión y reabrir el perfil. El recibo de lectura conserva el número de
propuestas y su condición externa. El de importación conserva el widget y
las huellas de paquete y recurso. Ambos omiten los textos de las propuestas
y conservan el tamaño y la huella del resultado completo.

En la [repetición con Codex](qa/paso-2-codex-20261226.json), la huella
de `dashboard_read` coincidió con la propuesta completa. Denegarla dejó el
panel intacto. Una aprobación nueva agregó un solo widget con la procedencia
esperada. La herramienta devolvió `product_dashboard_widget_exists` al
repetir la importación. La copia persistió al desactivar la extensión y
reiniciar. Falta observar esta importación en la ventana nativa.

### Cualificación del dashboard con Codex real

El 16 de noviembre de 2026, en un perfil sintético de macOS, Codex oficial
0.163.0 con ChatGPT consultó el panel del chat con `dashboard_read` y propuso
cinco operaciones con `dashboard`. Cada mutación recibió su propia aprobación
por IPC firmado. Las operaciones crearon la pestaña «Notas», la movieron
delante de «Principal», trasladaron el widget «Nota», lo redimensionaron
a 6 × 4 y enfocaron «Notas».

Jarvis reabrió el mismo perfil con el contenido, el orden, el tamaño y el
foco intactos en la revisión 6. Codex consultó ese estado. Mientras
esperaba la aprobación de otra propuesta para enfocar «Principal», un
segundo cliente firmado redimensionó «Resumen» a 8 × 2 y avanzó el panel
a la revisión 7. La propuesta anterior devolvió `product_revision_changed`
y dejó intacta la revisión 7. Una segunda reapertura confirmó el estado
y los ocho recibos durables.

REA observó la misma ventana de Jarvis tras abrir el perfil: «Notas»
apareció delante de «Principal» y seleccionada, con «Nota» a 6 × 4.
La ventana usó el binario firmado de CI `ed00cad2` con el servicio
`4e40784c`. Se comprobó que los diez archivos del dashboard examinados
eran idénticos entre ambas revisiones. El pico de la prueba fue de
225 MiB dentro del volumen temporal con cuota, desmontado y retirado
tras el cierre. Acredita el panel nativo del chat. A-61 sigue parcial
para widgets de plugins y dashboards remotos.
[Recibos, identidad del binario y huellas de REA](qa/dashboard-codex-native-20261116.json)
· [CI del servicio cualificado](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43879492632)

## Criterios de cierre

La CI completa debe aprobar Ubuntu/macOS, Swift, paquetes, bundle autocontenido y
smoke. Los recorridos nativos posteriores usarán perfiles/repositorios nuevos de
prueba bajo cuota y plazo: dos carpetas simultáneas sin contaminación; invitación
y revocación entre clientes firmados; pregunta/respuesta efímera y cancelación;
mensaje correlacionado sin transferencia de permisos; límites/uso desconocido;
proyecto/worktree con estado/diff y conservación; panel funcional y navegación.

El acceso real de GitHub y el permiso de avisos los concedió el dueño. Las
aprobaciones de los perfiles sintéticos se realizaron bajo su delegación. Los
recorridos de octubre no incluyeron suites locales ni compilaciones; sus pruebas
de interfaz e IPC tuvieron cuotas, plazos y recibos propios. La excepción focal
del 4 de noviembre, con compilación necesaria para esa selección, no es una suite completa. La CI exacta de
`1b0a7ead`, ejecución `41123446861`, pasó 3955 casos Python en Ubuntu (47
omitidos, 302,13 s), 4002 en macOS (ninguno omitido, 300,29 s) y ejecutó 710 Swift
(uno omitido, cero fallos, 170,872 s). También pasaron wheel/sdist, instalación
aislada, bundle/helper y smoke de cierre del servicio por EOF.

Siete selecciones de clientes verificaron CLI/TUI, el subconjunto ACP declarado,
colaboración, cancelación, A2A, presupuestos y revocación. Son 57 comprobaciones
finitas, no cobertura exhaustiva de esos protocolos. El uso observado incluyó
20 150 tokens; el coste no informado se conservó desconocido, con la reserva
separada. Diez planes Git sobre un repositorio sintético comprobaron worktrees,
snapshots y restauración con oráculos de archivos y conservación del original.
Las dos preguntas simultáneas tuvieron seis rechazos de contexto/forma/revisión,
consumo único y cierre confirmado. El oráculo de almacenamiento se limita a los
archivos y páginas propios seleccionados; no afirma nada sobre la conservación
interna del proveedor.

En la copia estable `4686f25`, dos solicitudes reales a Codex completaron tres
llamadas conocidas: un `publish_panel` y dos `suggest_next_actions`. El panel
oscuro quedó legible sobre la app clara; la lista de tareas, el progreso, la
fuente interna y el guardado de alto contraste se comprobaron en la interfaz.
Elegir una sugerencia sólo rellenó el borrador; su grupo siguió activo, como
exige el contrato de lectura. Abrir otro chat no trasladó el borrador ni el
panel. Descartar las sugerencias del segundo chat las dejó canceladas en la
revisión 2. Cada conversación conservó un run y dos mensajes, sin ejecución
adicional de las continuaciones.

El cierre de esta copia fue normal, antes de su plazo, sin señales: cinco
identidades conocidas ausentes, el mismo lease libre y ambos volúmenes
desmontados sin fuerza en su primer intento. El pico observado fue de
1 097 232 384 bytes dentro de la cuota física conjunta de 2 GiB. Los originales
y las imágenes se conservaron. Los cierres inciertos de intentos anteriores
siguen registrados y no se convierten retroactivamente en cierres normales.

## Clientes locales

La comprobación de avisos distingue el estado del producto de la respuesta de
UserNotifications. Una copia temporal de QA devolvió un error del sistema; no
se atribuye todavía a su ubicación ni a una denegación del dueño. El helper de
cualificación permite ahora únicamente una app autocontenida bajo
`<home-del-UID>/Library/Application Support/JarvisQualification/<32-hex>/Jarvis.app`,
con argumentos vacíos, identidad `local.jarvis.qa`, manifiesto/configuración
fijados y los mismos controles de propietario, enlaces y cambios. El home se
obtiene de `getpwuid`, no de `HOME`. Solicitud, recibo, perfil, proveedor y entorno
siguen limitados a `/private/tmp`. Esta excepción es del helper optativo de QA;
no activa perfiles ni amplía los destinos del producto. En el intento estable
anterior `4686f25`, macOS concedió el permiso y aceptó `add`; `delivered` revisión
3 y `resumed` revisión 4 no trazaban por sí solos un clic OS. El dueño confirmó
después el uso de «Ver chat» dentro de Jarvis, que consume y retira el aviso.
No se abrió su centro de notificaciones personal ni se cambiaron ajustes para
forzar aquel resultado. La ubicación estable y la identidad QA cambiaron juntas
y no prueban la causa del error temporal anterior. El caso nuevo de `1b0a7ead`
sí acredita el clic físico y la navegación descritos arriba, sin reescribir los
límites del intento previo. El identificador de firma del bundle original de
CI coincide con su Info.plist, comprobado sin ejecutar ese binario.

El paquete instala `jarvis` y `jarvis-acp`; también están disponibles mediante
`python -m jarvis_core.product_client` y `python -m jarvis_core.product_acp`.
Requieren `--state` y `--identity-file` explícitos. `identity-create --directory`
crea una clave en una carpeta nueva privada y muestra sólo su clave pública.
El dueño admite esa identidad desde Clientes locales en la app y después
comparte las conversaciones concretas; conocer un socket no concede acceso.

El TUI es una consola finita de comandos por líneas, con plazos y salida
acotada. ACP implementa su contrato v1 declarado de inicialización, sesión,
prompt/cancelación y actualizaciones sobre IPC firmado; no anuncia terminal,
filesystem ni MCP suministrados por el cliente. Las aprobaciones permanecen
en Jarvis. Una pérdida de respuesta conserva request_id y nunca repite el prompt.

## Pregunta de Codex y aislamiento de chats en segundo plano

J2 y J3 comprobaron el estado inicial de dos chats vacíos con ajustes
independientes. J2 cerró por la interfaz tras la denegación del socket en
el entorno restringido. J3 obtuvo la lectura firmada y el control de
almacenamiento cerró la prueba antes de enviar un mensaje.

J4 reutilizó ese perfil sintético con el artefacto ligero de la
[CI de `842e20c`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42423151572).
Un único turno de Codex oficial abrió la pregunta canónica de Jarvis en
A, visible en la interfaz. La lectura firmada acreditó la pregunta
pendiente en revisión 1 y confirmó que B seguía vacío, sin preguntas,
avisos ni ejecuciones, con sus preferencias en revisión 0.

Antes de observar B seleccionado, el supervisor cerró la copia de prueba
por el límite de caída global de almacenamiento. En ese instante macOS
creó un archivo de intercambio de 1 GiB. La imagen de Jarvis mantuvo
sus 961.548.288 bytes. El mismo lease quedó libre y se confirmó el
desmontaje sin fuerza. J4 quedó pendiente de observar B durante la espera y
ambos chats después de una respuesta. El
[snapshot de J4](qa/product-background-native-20261107-j4/SNAPSHOT.json)
conserva los recibos y los resultados parciales.

J5 reutilizó la app exacta de CI de `842e20c` con dos chats sintéticos nuevos.
Se comprobó que el código de aislamiento coincidía con el de `main` en ese
momento. Al cambiar de A a B mientras Codex seguía activo, B mostró su estado
vacío y sus avisos apagados. La pregunta de Codex apareció en A. Se volvió a
B, se confirmó por IPC firmado que la pregunta seguía pendiente en A y se
respondió una vez con B seleccionado. Al terminar, B conservó su historial
vacío y sus preferencias. La respuesta apareció solo al volver a A. Jarvis
cerró por la interfaz y desmontó la cuota sin señales. El
[snapshot de J5](qa/product-background-native-20261107-j5/SNAPSHOT.json)
documenta el recorrido y su alcance.

La revisión del código encontró que la selección nueva podía hacerse visible
antes de sustituir el historial y los recibos, mientras se esperaban los
adjuntos o el catálogo. El cambio publica la selección, el historial y los
ámbitos de la conversación en el mismo paso. La vista de adjuntos espera que
su ámbito coincida con el chat. La regresión comprueba el estado durante la
consulta del catálogo y después de un fallo, y rechaza un historial con
identidad ajena antes de cambiar la selección.

J6 repitió el recorrido con la app exacta del commit corregido `b3f5bd3`,
después de que pasaran Ubuntu, macOS y ambas regresiones en la
[CI remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42435154391).
La primera vista de B, la espera de la pregunta en A y la finalización
conservaron la separación. El
[snapshot de J6](qa/product-background-native-20261107-j6/SNAPSHOT.json)
registra los recibos y el cierre normal de la cuota.

## GitHub y conservación

El dueño seleccionó `GuillerJr/ecommerce`, introdujo la credencial directamente
en Jarvis y se comprobaron dos lecturas de rama/commit. La cuenta fue
`GuillerJr`, el repositorio 1038178262 y el HEAD observado
`ca6aca0382eee07c9e4b444e0af4cf4e72082719`. Se mostraron los datos como un
reporte externo de sólo lectura, sin verificación independiente. La conexión se
desconectó desde la interfaz. No se reutilizaron credenciales ambientales ni se
publicó una PR, comentario o cambio remoto en ese caso. Los tokens permanecen
en RAM con vencimiento. La identidad, el repositorio y la
conexión se fijan en los argumentos revisados antes de cada publicación.

El caso nativo Z de `842e20c` abrió Proyectos y GitHub y fijó un repositorio
privado de prueba. La sesión cerró antes de completar la conexión y el
registro durable no mostró ninguna publicación. Una consulta independiente
a GitHub confirmó cero pull requests para las ramas fijadas. Jarvis salió
por la interfaz y la cuota se desmontó sin fuerza al primer intento. Las
huellas del ensayo se conservan en el
[registro de cualificación](PHASE_A_PRODUCT_COORDINATION_QUALIFICATION.json).

En Z2, el dueño informó un error al conectar y el panel ya no lo mostraba
cuando se volvió a consultar. El sondeo de estado borraba el error de
conexión tras una lectura exitosa. El panel ahora conserva ese aviso junto
al formulario y presenta mensajes para un conjunto fijo de códigos locales,
sin incluir el token ni el texto libre recibido. Una consulta sin token con
el transporte de Jarvis obtuvo el HTTP 401 esperado. La causa del error de
conexión de Z2 no quedó establecida. El registro y GitHub confirmaron cero
publicaciones para la revisión y el volumen se desmontó sin fuerza.

Z3 comprobó con la app de CI de `3547005` que el aviso de formato se mantenía
visible tras actualizar el panel. En Z4 se comprobó la cuenta justo al vencer
la sesión, antes de preparar una tarjeta de publicación. En Z5 el dueño volvió
a conectar el token, revisó la tarjeta de Jarvis y aprobó una PR en el
repositorio privado de prueba. Una lectura independiente de GitHub confirmó
la PR abierta con las ramas, los commits, el título y el cuerpo previstos. La
primera comprobación del recibo omitía el directorio del cliente porque
buscaba identificadores de 32 caracteres. La lectura corregida del cliente de
64 caracteres encontró un recibo completado que coincidía con la PR. La
publicación se ejecutó una sola vez. Jarvis cerró por la interfaz y la cuota
se desmontó sin fuerza. Este recorrido verifica la publicación de prueba y
la familia A-64 sigue parcial.

### Publicación local y PR existentes

OC-38K y OC-38L estudiaron 11 fuentes fijadas de OpenClaw. La referencia
separa la preparación del workspace, el envío de cambios a una rama y la
mutación de la PR. Fija la revisión remota y la identidad del solicitante,
protege los cambios locales al detectar conflictos y distingue un efecto
despachado de uno observado. Los lotes conservan 1.834 y 1.888 incógnitas
semánticas. Son selecciones estáticas con dependencias y runtime pendientes.
[Evidencia REA](REA_COVERAGE.json)

Jarvis conserva la apertura de PR desde referencias exactas y añade creación
de rama y publicación de archivos explícitos del proyecto admitido. La
aprobación fija el repositorio conectado, la revisión local y el destino
remoto. El recorrido de publicación trabaja con un conjunto acotado de
archivos regulares para añadir, cambiar o eliminar. El índice, el HEAD y
los archivos del proyecto local conservan su estado.
`github_publication_files` devuelve el manifiesto de hasta 12 rutas y 32.000
bytes. `publish_branch` usa el HEAD local esperado y el `expectedHeadOid`
de GitHub. Para continuar una PR, se fijan también su número y revisión
y se exige que el checkout local coincida con el head remoto antes de publicar.
[Contrato de commits de GitHub](https://docs.github.com/en/graphql/reference/commits#createcommitonbranch)

Las acciones sobre una PR existente del mismo repositorio incluyen editar
título o cuerpo, cambiar su rama base, solicitar la actualización de su
rama desde la base, pedir revisión a destinatarios explícitos, enlazar
evidencia del repositorio en un commit exacto, marcarla lista, cerrarla y
fusionarla. Cada efecto exige una aprobación nueva y una revisión vigente.
GitHub puede aceptar una actualización de rama con HTTP 202. El recibo de
aceptación queda separado de la observación posterior de la nueva revisión.
Una segunda actualización para el mismo head se bloquea mientras sólo conste
la aceptación. La fusión usa el SHA esperado. Para editar metadatos y otras
acciones sin condición atómica en la API, Jarvis verifica el estado antes y
después del efecto. Los efectos inciertos conservan su identidad y bloquean
nuevas escrituras sobre el mismo destino desde esa conexión.
[API de pull requests](https://docs.github.com/en/rest/pulls/pulls) ·
[Solicitudes de revisión](https://docs.github.com/en/rest/pulls/review-requests) ·
[Mutación para marcar una PR lista](https://docs.github.com/en/graphql/reference/pulls)

La acción `attach_evidence` enlaza bytes del repositorio en un commit concreto.
La subida de un archivo local sigue el recorrido separado que se describe
más abajo. La preparación automática de carpetas nuevas y las ramas de otros
repositorios quedan fuera de este recorrido.
La prueba real Z5 acreditó la apertura. La prueba posterior de QA
acreditó también la rama, la publicación de archivos y la edición.
La CI de `a6e155a929b9a824d81d36577e37c757fa1b9f73` aprobó Ubuntu, macOS,
Swift y el bundle autocontenido. La prueba con Git real comprobó la
selección de archivos y la conservación del índice y HEAD.
[Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42710087009)

#### Subir un adjunto nativo de GitHub

**Criterio de A-64 para credenciales acotadas, 27 de diciembre de 2026.**
El flujo anterior consultaba siempre `check-runs` para leer la PR. GitHub
[documenta la lectura de Checks para tokens de aplicación](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference).
No enumera los tokens personales de granularidad fina en ese apartado.
Para preparar un adjunto, la consulta de Jarvis debe poder limitarse a la
PR abierta del mismo repositorio, indicar que omitió archivos y controles
de CI y detectar cambios entre lecturas. Conservar la consulta completa
como opción independiente. No usar una denegación para ampliar permisos.

REA volvió a examinar las seis fuentes de OC-41A en `1e3ff306`. La
partición conserva la huella `9a4f7bd0193e3fa2cef08ed97ca061875abe26c7f58e5395d1e8e9376413c9bf`.
El análisis `ev_0286ea92534069829ebb69fee819d5afc0cefc772c4ce90d3f5455fa87953d51`
identifica en `src/gateway/github-publication-evidence.ts` la comprobación
del repositorio y una preparación final del efecto antes del envío.
Esa fuente por sí sola no acredita los permisos efectivos de GitHub.

En **Proyectos y GitHub**, la conexión directa valida la cuenta. La
lectura posterior comprueba el destino. Una credencial de bóveda limitada
al repositorio permite la consulta completa y deja desactivada la opción
de adjuntos. El cliente descarta resultados de otra conexión, repositorio,
número o modalidad. La sección «Identidad de la revisión» permite cotejar
el ID del repositorio, el commit de destino y la huella de la PR.
Un error terminal de lectura permite otra consulta manual incluso sin
proyectos registrados. Los efectos de publicación inciertos siguen
bloqueados. El recibo del panel no otorga una aprobación al chat.

**Punto 9, A-64.** Criterio de aceptación para `github_publish` tras
contrastar OC-38L y OC-41A de OpenClaw `1e3ff30`. El dueño puede aprobar
una sola subida de una imagen o vídeo del espacio de trabajo del chat o
elegido en el turno. Se comprueban origen, ruta, longitud, SHA-256, tipo,
cuenta, repositorio y revisión de la PR. Una sustitución o revocación previa
al envío lo impide. Una respuesta incierta impide repetir el envío. Enlazar
la URL en la PR requiere otra decisión.

**Flujo de Jarvis.** En un chat privado y persistente del dueño, conecta
la cuenta en Proyectos y GitHub y consulta `github_connection`. La marca
`attachment_upload_allowed` distingue la conexión directa de una referencia
de bóveda restringida a `api.github.com`. Esta última no habilita el origen
de subida. La marca tampoco confirma los permisos concedidos por GitHub.

1. En el chat usa `github_pull_request` con `purpose=upload_evidence` y
   sin `project_id`. En Proyectos y GitHub elige «Comprobar destino del
   adjunto…». Se lee dos veces la PR y se contrasta su revisión. Debe estar
   abierta y compartir repositorio entre ramas. La lectura devuelve el
   destino, título, estado, ramas, HEAD y huella. Omite el cuerpo de la
   descripción, los cambios de archivos y los controles de CI. Las marcas
   `files_complete` y `checks_complete` quedan en falso. La consulta
   habitual sin `purpose` sigue solicitando las comprobaciones y el diff.
   Un error en ella no activa la consulta limitada.
2. Con `evidence_source=workspace`, consulta `github_publication_files` con
   solo `evidence_path` relativa. Calcula tamaño y SHA-256 por bloques sin
   entregar el contenido. Con `evidence_source=composer`, usa el
   `attachment_id` elegido en este turno y su nombre como `evidence_path`.
   Jarvis contrasta la selección con el manifiesto actual. Un archivo de
   Telegram o de otro turno no puede presentarse como esa selección.
3. Para `upload_evidence` usa los valores exactos de `sha256` y `byte_length`.
   El límite es 10.000.000 bytes para PNG, JPEG, GIF, WebP, MP4, MOV y WebM.
   Jarvis contrasta la extensión con la firma del formato. La tarjeta muestra
   el origen, la ruta, la cuenta, el repositorio y la PR. La aprobación solo
   sirve una vez. El cliente comprueba de nuevo el adjunto al aprobar.
4. El núcleo vuelve a leer la PR y contrasta la identidad de los bytes
   antes de escribir en la conexión TLS. Solo envía el nombre del archivo,
   su tipo, el ID del repositorio y su contenido a
   `uploads.github.com/user-attachments/assets` con la credencial de la cuenta.
   No sigue redirecciones. El recibo acepta una URL canónica de GitHub y
   mantiene la visibilidad sin verificar. Una pérdida de respuesta conserva
   un registro durable de resultado incierto y bloquea otro intento.
5. La subida no crea commits ni edita la PR. Para incluir el enlace en la
   descripción, revisa el contenido anterior y usa `edit` con aprobación nueva.

**Límites de la comprobación.** [OC-41A](REA_COVERAGE.json) examinó seis
fuentes de la revisión fijada, una ya incluida en OC-38L. Se observaron
estáticamente la procedencia del archivo de la carpeta aislada, la separación
de la edición y los casos de pérdida de autoridad. Quedan 1.436 incógnitas
semánticas. Jarvis usa su carpeta admitida por descriptores y el almacén
del chat. No reproduce el entorno de contenedores de OpenClaw. No se ejecutó
la referencia. La [prueba de la PR #2](#adjunto-de-la-pr-2-con-github-y-codex-reales)
comprobó la ruta de subida con una conexión directa al repositorio privado
de QA y un PNG de la carpeta del chat.

[Pruebas de transporte](../../tests/test_product_github_evidence.py) ·
[Pruebas de permisos e integración](../../tests/test_product_github_evidence_service.py) ·
[Revisión nativa](../../native/JarvisDesktop/Tests/AppLayoutTests/GitHubPublicationReviewTests.swift).
Las pruebas externas se limitan al repositorio privado de QA.
Comprobar los bytes descargados por separado, conservar la PR intacta hasta
aprobar la edición y no repetir una subida incierta.

#### Destino del adjunto con GitHub simulado

El 27 de diciembre de 2026 (UTC), la [app nativa de QA de `aee62ab2`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52044950391)
se conectó al núcleo de la misma revisión por IPC. El perfil no tenía
proyectos registrados. El transporte de GitHub era sintético y no se usó
Codex. La revisión completa de `synthetic/jarvis-test#7` recibió un 403
al consultar los controles de CI. El panel mostró el rechazo y permitió
pedir por separado la comprobación del destino del adjunto.

Se cotejaron dos lecturas de la PR sin pedir archivos ni controles de CI.
El panel mostró el borrador abierto, el repositorio 42, las ramas
`test` → `main` y la revisión
`74b93553975816f84ced86887fe616b45334750a2284c191123ef6fcd6d1f8b4`.
Por IPC se rechazó la solicitud independiente de subir un PNG de 69 bytes
con SHA-256 `b1ff9c8ea3a780bad09b346c423d2d0e46815926879b18e841d928376a946640`.
No hubo peticiones adicionales, efecto confirmado ni aprobaciones pendientes.
El volumen de prueba alcanzó 212.717.568 bytes y se retiró.

En la revisión posterior se detectó una carrera al confirmar la conexión.
Si empezaba una consulta automática entre abrir el diálogo y aceptar, el
formulario borraba el token y el almacén podía descartar la solicitud.
Ahora la confirmación tiene prioridad sobre el sondeo cuando no hay una
operación pendiente. El almacén descarta la respuesta obsoleta y mantiene
el resultado de la conexión. Las [pruebas del almacén](../../native/JarvisDesktop/Tests/DesktopCoreTests/ProductProjectsTests.swift)
usan credenciales sintéticas. No se atribuyen a esta carrera los fallos de
acceso anteriores sin un registro que lo demuestre.

#### Preparación de la PR privada 2 con Codex real

El 27 de diciembre de 2026 (UTC), el dueño conectó GitHub al repositorio
de QA y autorizó ChatGPT en un perfil temporal de la [app de CI de
`10df5155`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52049161967).
El [acta de A-64](qa/a64-pr2-preparacion-20261227.json) identifica el
artefacto, los tres turnos iniciados por IPC firmado y los resultados.

Las dos tarjetas de `github_pull_request` para comprobar el destino de la
[PR #2](https://github.com/GuillerJr/jarvis-qa-publicacion/pull/2) caducaron.
Ambos turnos terminaron con `approval_denied` y solo un recibo de
`github_connection`. No se registraron decisiones en `events.poll`.
Para acreditar un rechazo explícito del adjunto hay que correlacionar
`approval.decision_requested` con `allow=false` y
`approval.decision_recorded` con `accepted=true` para la misma solicitud
de `github_publish`. El código de error por sí solo es insuficiente.

En el tercer turno, Codex consultó la conexión y el manifiesto de
`jarvis-a64-qa.png` mediante `github_publication_files`. Ambos recibos
locales coincidieron con el destino, el tipo PNG, los 69 bytes y la
huella del archivo sintético. Por separado, el conector de GitHub confirmó
que la PR seguía en borrador con los mismos commits, título, descripción y
recuento de comentarios. Jarvis no llegó a consultar la PR con la credencial
del perfil. Hubo cero publicaciones en ese intento. El supervisor cerró
la app con SIGTERM y liberó el volumen temporal.

#### Adjunto de la PR 2 con GitHub y Codex reales

El 27 de diciembre de 2026 (UTC), la [app de CI de `36a61d88`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52066194348)
usó una conexión directa a GitHub y Codex con ChatGPT en un perfil aislado.
El [acta](qa/a64-pr2-adjunto-20261227.json) conserva las decisiones y las
huellas de los recibos completos. Omite el enlace del archivo y las credenciales.

1. La lectura iniciada por IPC firmado con `product.tool.start` y
   `github_pull_request` fijó la [PR #2](https://github.com/GuillerJr/jarvis-qa-publicacion/pull/2)
   del repositorio 1460428277. Coincidieron el borrador abierto, la rama
   `jarvis-qa-a64-adjunto-20261227` en `fb98d53e` y `main` en `9e096fb1`.
   El resultado de 638 bytes omitió el diff y los controles de CI.
2. Codex consultó la conexión y los metadatos del PNG. El rechazo explícito
   por IPC de la primera propuesta registró `allow=false` y `accepted=true`.
   El turno terminó con `approval_denied`, dos recibos locales y cero
   publicaciones. La consulta independiente a GitHub confirmó la PR intacta.
3. Un segundo turno propuso el mismo archivo con otra solicitud. A las
   06:34:16 UTC el servicio registró `allow=true` y `accepted=true` solo
   para esa operación. Hubo un único registro durable de `upload_evidence`.
   El SHA-256 de los 735 bytes reconstruidos coincidió con el del recibo
   del turno y los primeros 512 bytes coincidieron con su vista previa. El resultado fue `uploaded`,
   `verified=false`, `public_access=unverified` y `pr_modified=false`.
4. La descarga sin sesión devolvió HTTP 404. Chrome con sesión de GitHub
   mostró el PNG de 1 × 1. Aunque la espera de descarga venció, la copia
   en disco tenía los 69 bytes exactos del archivo sintético reconstruido
   y el SHA-256 del original. Los 23 campos cotejados de la PR conservaron
   sus valores, incluidos título, descripción, comentarios y ambos commits.
   No se enlazó el archivo en la PR ni se repitió la subida.

**Límite de la evidencia.** El dueño informó que no veía la tarjeta. El
evento identifica la clave del perfil que comparten el cliente local y
la app. No permite atribuir el clic a una persona. La petición previa de
`screen` devolvió `screen_window_unavailable`. Esta prueba acredita el
transporte y el resultado, pero no la aparición de la tarjeta al pulsar
«Comprobar destino del adjunto…».

**Corrección posterior.** El sondeo de proyectos podía deshabilitar el
botón o descartar la consulta entre el clic y el inicio asíncrono. No se
ha determinado si ocurrió en esta prueba. La consulta de PR ahora tiene
prioridad sobre el sondeo y exige la misma conexión en el servicio.
El panel muestra el estado junto al número y ofrece «Ver solicitud en el
chat» para una tarjeta vigente del turno seleccionado. El acceso cierra
el panel sin decidir. La [prueba de ventana](../../native/JarvisDesktop/Tests/AppLayoutTests/GitHubPublicationReviewTests.swift)
usa una tarjeta sintética y pulsa únicamente el botón de navegación.
Busca el botón nativo visible y habilitado en la propia ventana y exige
que, al cerrar el panel, el título visible corresponda al identificador
de esa solicitud concreta. Comprueba que Jarvis conserva el chat y la
solicitud sin registrar ninguna decisión. Es independiente
de las [pruebas del sondeo](../../native/JarvisDesktop/Tests/DesktopCoreTests/ProductProjectsTests.swift)
y del [rechazo por cambio de conexión](../../tests/test_product_github_evidence_service.py).

#### Vincular una PR a la carpeta actual del chat

[OC-40J](REA_COVERAGE.json) amplía OC-38L con cuatro fuentes estáticas
sobre la adopción por el dueño, la comprobación del origen y la revisión
que precede al vínculo. Quedan 1.701 incógnitas semánticas y la ejecución
de OpenClaw sin acreditar. La referencia también prepara carpetas y distingue
los archivos anteriores al cambio. Jarvis conserva la carpeta y todo el
historial asociado durante el turno.

1. En un chat privado del dueño, el proyecto Git registrado debe ser la
   carpeta activa. Con GitHub conectado, `github_pull_request` recibe
   `number` y `project_id`. La revisión consulta la PR, los checks y el
   diff. Requiere una PR abierta del repositorio elegido, un único `origin`
   de GitHub sin credenciales en la URL y la rama local limpia en el mismo
   commit. Git sólo devuelve nombres de claves al consultar el origen.
2. El campo `workspace_review` contiene la propuesta para `github_publish`
   con `action=adopt_workspace`. Exige aprobación aparte y caduca en 120
   segundos. Jarvis comprueba otra vez cuenta, repositorio, revisión de PR,
   sesión, propietario, carpeta e identidad de Git antes de guardar. Un
   cambio concurrente invalida la propuesta. La operación sólo usa lecturas
   de GitHub y de Git. El único efecto es guardar o sustituir la referencia
   local del chat.
3. `project_list` y `github_publication_files` exponen `saved_pr_target`
   para recuperar la rama, el número y la revisión. El manifiesto también
   indica si el HEAD actual coincide con el guardado. El vínculo se conserva
   al reiniciar salvo en chats temporales. Deja de mostrarse si se cambia
   de carpeta o se revoca el acceso. La referencia refleja la última revisión
   guardada. Publicar los archivos requiere una nueva aprobación y verificar
   las condiciones vigentes de la PR.

[Pruebas del vínculo](../../tests/test_product_github_workspace.py) cubre
el rechazo, la revisión obsoleta, los cambios de rama, origen, carpeta
o PR, la revocación y la persistencia. Incluye un caso con Git real
reservado a CI. La prueba con GitHub real y la comprobación visual de
esta tarjeta en macOS quedan pendientes.

#### Verificación con GitHub y Codex reales

El 16 de noviembre, Jarvis comprobó la cuenta y fijó el destino privado
de QA. GitHub rechazó la lectura revisada de `main` y Git devolvió
`Repository not found` al intentar preparar una copia de trabajo. El
dueño confirmó que había eliminado ese repositorio. El ensayo quedó
en la lectura previa, sin crear ramas, commits ni PR. Para reanudar
hace falta un repositorio privado de QA disponible y una credencial
limitada a ese destino. La apertura histórica de Z5 conserva su alcance.

El dueño autorizó crear un repositorio privado nuevo con el mismo
nombre. Una lectura independiente de GitHub verificó la privacidad,
`main` y el commit inicial `d7ccdece59f213cc18e328b3800960bac0b4902c`.
La copia aislada coincidió con ese SHA y tiene un único archivo
sintético sin rastrear de 70 bytes. Codex real preparó la tarjeta para
crear `jarvis-qa-a64-20261116`. La primera revisión venció sin decisión
y GitHub conservó sólo `main` y ninguna PR.

En la revisión renovada, el dueño aprobó la creación de la rama.
GitHub rechazó la consulta previa y Jarvis emitió
`github_request_rejected` con efecto conocido. El registro de publicación
no contenía un despacho y GitHub conservó sólo `main` y ninguna PR.
El diagnóstico de la credencial registró HTTP 200 para `/user` con
la cuenta esperada y HTTP 404 para el repositorio privado. «Cuenta
comprobada» confirma la identidad del token. La primera consulta al
repositorio comprueba el acceso a ese destino.

El dueño sí aprobó registrar la copia local de QA. Codex real comprobó
el manifiesto del único archivo de 70 bytes con SHA-256
`16f91fa0816837900f551a945383eec5269eae1a9134c58cfb9170f206bb0b67`.
El HEAD, el índice y el archivo local conservaron su estado.

La revisión del formulario oficial con REA confirmó que el nuevo token
seleccionaba únicamente `jarvis-qa-publicacion`, con escritura de Contents
y Pull requests. Tras la delegación explícita del dueño, cada tarjeta se
verificó por argumentos y huella y se aprobó una sola vez mediante el
IPC firmado de Jarvis. Codex real ejecutó las cuatro operaciones.

1. `create_branch` creó `jarvis-qa-a64-20261116`. Una lectura separada
   de GitHub confirmó el SHA inicial de `main`.
2. `publish_branch` añadió únicamente `jarvis-qa-a64-20261116.txt` en
   `7e2dad7ea1947d7b2478188bbcbae78ffab0779f`. GitHub devolvió los
   70 bytes exactos y el SHA-256 del manifiesto. Se comprobó el único
   padre, el único archivo y la conservación de `main`.
3. `create_pr` abrió la PR #1 desde esa rama hacia `main`. Una lectura
   separada de GitHub fijó su revisión y comprobó el único archivo.
4. `edit` actualizó el título y la descripción de la PR #1 ya abierta.
   La lectura posterior comprobó la revisión nueva y el mismo commit
   de origen. La PR quedó abierta.

El registro durable contiene cuatro operaciones completadas y verificadas,
una por efecto, todas ligadas al repositorio privado de QA.

La lectura de la PR usó la API de GitHub por separado. La prueba no
requiere consultar la API de Checks desde Jarvis. La [prueba posterior de la PR #2](qa/a64-pr2-adjunto-20261227.json)
acreditó el transporte de un adjunto y sus bytes sin editar la PR.
Quedan otras transiciones de PR y la adopción de la carpeta local.
Los forks son una variante distinta.
[PR privada de QA](https://github.com/GuillerJr/jarvis-qa-publicacion/pull/1)

Los respaldos nuevos conservarán metadatos durables y blobs de snapshots en un
sidecar histórico validado. Al restaurarlos no se admiten rutas, clientes,
membresías, colas, reservas ni efectos de forma automática; el registro histórico
no se presenta como una configuración activa restaurada.
