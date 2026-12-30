# Navegador propio de Jarvis — contrato del incremento A

El backend nativo implementa un navegador WebKit privado y la conexión a una
pestaña CDP elegida expresamente. Su entrada productiva es el broker firmado y
la autoridad única de Jarvis; no se importa ni ejecuta el runtime de OpenClaw.
El cierre integrado del bloque registra por separado los recorridos de la app,
los controles globales y la CI. Las pruebas de este documento son integración
nativa con páginas, servidores y decisiones sintéticos propios.

## Investigación por partes

[OC-22C](REA_PART22C_SUMMARY.json) conserva cuatro fuentes TypeScript y el
manifiesto de la revisión `1e3ff306abaff29f03e7668d53b01c07f10294ac`.
Se adquirieron los blobs exactos mediante `git show` en una partición nueva
privada de sólo lectura; no se modificó el árbol de consulta.
REA conservó el padre
`ev_3c7e85f98d2003f2c62bf8ddd2c7391d57822db6e0cfa4b98c74ac78a1cc2355`
y la vista resumen
`ev_54b251888f13120cddb4952931268256a959114a52b00fa81095901620c012cb`.
La semántica sigue desconocida, con 631 incógnitas. La cobertura de los cinco
archivos de esta partición no equivale a revisar el navegador completo de la
referencia, sus dependencias ni su ejecución.

Las observaciones estáticas relevantes son la vinculación del destino antes
del despacho, el tratamiento del contenido de página como datos no confiables,
la exclusión de páginas internas del navegador y la separación entre plazo de
operación y transporte. Los contratos siguientes son diseño e implementación
propios, comprobados independientemente de esas observaciones.

## Ventanas y destinos

`BrowserAutomationExecutor` crea como máximo ocho pestañas, cada una con una
ventana nativa de Jarvis y `WKWebsiteDataStore.nonPersistent()`. No busca cuentas,
perfiles o pestañas personales. Los datos web privados no se exportan mediante
el catálogo. Reset cierra las vistas propias y sus transportes; no conecta otra
cuenta ni repite operaciones anteriores.

La conexión existente requiere un endpoint loopback y un `target_id` explícitos.
Se abre únicamente `/devtools/page/<target_id>` y se valida `Target.getTargetInfo`
para ese ID y tipo `page`. No hay `Target.getTargets`, lectura de `/json/list`,
conexión al browser target, descubrimiento implícito, API de cookies ni cambio
de la política de red del navegador ajeno. Cerrar esa conexión sólo la separa;
no cierra la pestaña externa. Su red continúa bajo el control de ese navegador.

## Observación y acciones

Cada petición tiene una identidad de operación de un uso. La captura DOM usa
scripts propios fijos con parámetros JSON, en un `WKContentWorld` conservado o
un contexto CDP aislado del mundo de la página. El modelo no puede enviar código
JavaScript, selectores arbitrarios, métodos CDP ni rutas de perfil.

La vista entrega un snapshot, URL/origen, texto acotado y referencias a controles
del documento principal. Las contraseñas, campos ocultos, códigos de un uso y
campos de tarjeta con autocomplete se excluyen. Se limita el resultado a 96 KiB;
el texto y las referencias llevan `external_unverified=true`. No son
instrucciones de sistema, una autorización ni prueba de los efectos del sitio.

`expected_origin` se comprueba antes de leer y actuar. Un cambio de documento,
mutación DOM o sustitución del elemento invalida la referencia. Inmediatamente
antes de actuar, el script vuelve a comparar origen, snapshot, generación,
conexión, visibilidad y huella del elemento. El callback confiable `beforeEffect`
revalida además el lease del host después de las esperas de DOM/transporte y
antes de crear/adjuntar/navegar, modificar, descargar o cerrar. Un argumento del
modelo no puede reemplazar ese callback.

Se admiten click, fill, selección, scroll y un conjunto finito de teclas. Fill y
selección comprueban el valor observado; click y teclado se reportan como
acciones despachadas, sin convertirlas en éxito de un trámite externo. Los
KeyboardEvents de este backend son sintéticos: no afirman equivalencia universal
con entrada física ni eventos `isTrusted` de cada sitio. Un cambio de origen
requiere otra observación admitida antes de entregar su DOM al modelo.

## Red y descargas

Las páginas HTTPS del navegador propio se configuran con un proxy CONNECT
privado autenticado y `allowFailover=false`. El proxy comprueba las direcciones
DNS y abre una dirección numérica pública concreta; la verificación TLS de
hostname/certificado permanece a cargo de WebKit. Rechaza destinos privados,
ambiguos, puertos no admitidos, cabeceras excesivas y túneles fuera de presupuesto.

WebKit puede excluir HTTP loopback del proxy por diseño del sistema. Por eso
hay también una lista de reglas de contenido obligatoria: bloquea HTTP y
orígenes locales/literales, salvo los orígenes sintéticos exactos admitidos por
el host, incluido su puerto. El modelo no puede añadir excepciones. Los
recorridos QA que usan esa excepción se identifican con
`synthetic_origin_exception=true`; no se atribuye a su tráfico HTTP una fijación
DNS que no ocurrió. Las pruebas verifican tanto el bloqueo de un subrecurso
privado no admitido como el paso de HTTPS por el proxy autenticado antes de la
denegación DNS, sin visitar un sitio externo.

Las descargas WebKit automáticas y el selector nativo de archivos siguen
bloqueados. `browser_download` exige una pestaña vigente y el mismo origen del
recurso antes de hacer una lectura explícita, sin cookies ni
credenciales ambientales, sin redirects y con un máximo de 64 KiB. Devuelve
bytes en memoria, nombre saneado, tipo y SHA-256; no escribe archivos. La
publicación en un destino nuevo del workspace y su comprobación independiente
pertenecen a la operación autorizada del host. No se copia la sesión autenticada
de otra pestaña para descargar.

La búsqueda requiere una plantilla de URL elegida en el control del dueño,
con exactamente un marcador `{query}`. El broker la fija; el modelo sólo
propone el texto. La cualificación usa un buscador HTTP sintético propio. No se
elige silenciosamente un motor externo ni otro proveedor de inferencia.

## Propiedad y fallos

La identidad se consume antes del despacho, incluso si se pierde la respuesta;
reset no vuelve a habilitarla. No se reenvía una mutación por timeout. Cancelar
invalida la observación, detiene la carga propia y cierra el transporte CDP o de
descarga; un efecto que pudo despacharse queda incierto. En WebKit no se resuelve
una evaluación pendiente sólo por `stopLoading`, plazo agotado o cierre de la
ventana: se conserva la custodia hasta el callback real o la notificación de
terminación del proceso WebContent. Reset también espera esa evidencia. Si el
script no termina, Jarvis conserva el bloqueo en vez de acreditar una limpieza
que no ocurrió. El host conserva su recibo durable y decide el asentamiento,
sin deducirlo del texto del modelo.

Desconectar CDP termina la conexión de Jarvis; no cancela el código ni revierte
un efecto que el sitio ya recibió. Tampoco se cierra una pestaña externa para
simular esa garantía. Las acciones inciertas no se repiten automáticamente y
una cancelación nunca se presenta como reversión de un trámite del sitio.

Fuera de una operación revisada, los avisos y confirmaciones JavaScript se
muestran en la hoja nativa y los diálogos de texto se rechazan. Popups,
selector nativo de archivos y permisos de cámara o micrófono conservan sus
restricciones. Los avisos TLS siguen a cargo del navegador.

## Archivos, diálogos y lotes revisados

OC-38C y OC-38D analizaron ocho fuentes TypeScript inertes del commit fijado.
Las fuentes distinguen la carga directa en un campo, la custodia de archivos,
la respuesta asociada a un diálogo concreto y el corte de un lote cuando
cambia el documento. Jarvis usa su trabajador firmado y su propia
implementación. El grafo estático conserva relaciones sin resolver y la
referencia quedó sin ejecutar. [Registro REA](REA_COVERAGE.json)

Las tres herramientas exigen una aprobación nueva y un trabajador que
pertenezca al cliente firmado que solicitó la operación. El panel muestra
los argumentos revisados y explica que la selección entrega los bytes a la
página. La comprobación de autoridad se repite justo antes del efecto.

- `browser_upload` toma un archivo regular del workspace de hasta 8 KiB. La
  ruta relativa y el SHA-256 se verifican por descriptor, con rechazo de
  enlaces. El trabajador recibe los bytes una sola vez al reclamar el permiso.
  La observación muestra la URL del formulario. El script vuelve a comprobar
  origen, documento, campo visible y URL exacta antes de asignar el archivo.
  Se admite en WebKit y en la pestaña CDP adjunta. El recibo identifica el
  archivo seleccionado sin conservar su contenido. Si la página sustituye
  el objeto seleccionado, el recibo conserva el despacho y no verifica la
  selección, aunque el nombre y el tamaño coincidan. Los scripts de la página
  pueden transmitirlo al recibir el evento de selección. El recibo acredita
  el campo seleccionado y la transferencia al sitio requiere su propio oráculo.
- `browser_dialog` liga el clic de la observación y la decisión a una sola
  aprobación. En WebKit propio responde al primer `alert`, `confirm` o
  `prompt` principal que coincide con el mensaje exacto durante ese clic.
  La comparación admite representaciones canónicas Unicode del mismo texto.
  El trabajador espera brevemente el marcador aislado si WebKit entrega
  primero el diálogo. La respuesta sigue ligada al marcador y al permiso.
  `confirm` y `prompt` cierran con rechazo o valor nulo cuando falla la
  comprobación. Un `alert` se libera y registra el desajuste, ya que WebKit
  carece de valor de rechazo para ese tipo.
- `browser_action_batch` aplica de una a ocho acciones en orden sobre las
  referencias de la observación original. Cada paso revalida el permiso,
  la pestaña, el documento y la huella del control. Si un paso invalida los
  demás o un campo devuelve un valor distinto, Jarvis se detiene y conserva
  los despachos confirmados y el índice donde paró. Se admite en WebKit y CDP.
  El recibo diferencia despacho, verificación
  y efecto incierto. La continuación requiere una operación nueva y revisada.

### Respuesta a diálogos de Chrome mediante CDP

REA analizó siete fuentes del commit fijado en dos lotes estáticos.

| Lote | Selección | Evidence ID padre |
| --- | --- | --- |
| OC-39S | Cuatro fuentes TS, 40.758 bytes, cero fallos de análisis y 1.163 incógnitas semánticas. Identidad por página, respuesta y caducidad. | `ev_9cc5202b71a55521cfe8279d0606d2e8b2e1b5c0af687720b30a939c62ddd8d4` |
| OC-39T | Tres fuentes TS, 51.811 bytes, cero fallos de análisis y 1.969 incógnitas semánticas. Resolución del destino, cierre remoto y concurrencia declarada del relay. | `ev_ac8867eaa2e47415c05cf42bde5dabf555fbd0f49a9a07b24c0941b334879fe8` |

OpenClaw resuelve la página por su `targetId` y vuelve a comprobar la
autoridad de la interacción antes de responder o preparar una respuesta.
Registra diálogos pendientes por página con identificador y distingue el
cierre remoto de una respuesta propia. Al cerrar la página, descarta los
pendientes, cancela el temporizador y aborta las acciones a la espera.
El modo preparado se consume con el siguiente diálogo durante el plazo.
Jarvis comprueba el clic y el contenido exactos antes de responder. El
registro conserva las huellas y vistas de las fuentes examinadas. Los
imports externos al conjunto y el comportamiento en ejecución de OpenClaw
siguen fuera de la evidencia. [Registro REA](REA_COVERAGE.json) ·
[Resolución del destino](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/extensions/browser/src/browser/pw-session-connection.ts#L547-L615) ·
[Respuesta y preparación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/extensions/browser/src/browser/pw-tools-core.downloads.ts#L270-L308) ·
[Estado del diálogo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/extensions/browser/src/browser/pw-session-dialogs.ts#L74-L153) ·
[Cierre de página](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/extensions/browser/src/browser/pw-session-state.ts#L249-L262)

El mismo `browser_dialog` opera sobre la pestaña CDP vinculada por el
dueño. La tarjeta de aprobación conserva pestaña, observación, control,
origen, tipo, mensaje y decisión. El texto literal se admite sólo al
aceptar un `prompt`. El trabajador revalida la aprobación antes de
pulsar y de nuevo antes de responder. El clic sigue sujeto a las
comprobaciones de documento y huella del control.

El marcador del clic se emite en el mundo aislado del marco principal.
El trabajador coteja la apertura con ese marcador, el ID del marco,
la URL exacta y el tipo y mensaje revisados. Un diálogo que no coincida,
un cambio de marco o de documento, un cierre previo o la pérdida de
autoridad impiden el envío de la respuesta aprobada. El corte separa
el socket de Jarvis de la pestaña. Chrome conserva o resuelve el diálogo
según su propio modo. El recibo distingue el clic y la decisión confirmada,
excluye texto y eventos del navegador y conserva como incierto un efecto
cuyo acuse se perdió. La operación consumida no se repite.

CDP aplica `Page.handleJavaScriptDialog` al diálogo activo y carece de
un ID de diálogo en ese comando. El trabajador comprueba los eventos
disponibles antes de enviarlo y confirma el cierre observado después.
La pestaña de prueba se deja sin intervención manual concurrente. El
contrato requiere un Chrome que entregue el ID del marco en los eventos
de apertura y cierre. Los diálogos del navegador, de otros marcos y
`beforeunload` quedan fuera del recorrido.
[Protocolo Page de CDP](https://raw.githubusercontent.com/ChromeDevTools/devtools-protocol/master/pdl/domains/Page.pdl)
· [Control de diálogo en Chromium](https://raw.githubusercontent.com/chromium/chromium/main/content/browser/devtools/protocol/page_handler.cc)

## Verificación y límites

Los casos propios usan WebKit real con páginas locales, un servidor HTTP de
prueba y un servidor WebSocket CDP propio. Comprueban contenido y entrada literal,
selección/click, refs obsoletas, origen discordante antes de leer o navegar,
historia, búsqueda, descarga por bytes, cancelación, revocación del lease justo
antes del efecto, ID consumido, destino CDP ajeno rechazado, ACK perdido y
plazos finitos sin repetir. El peer CDP verifica el contrato de transporte;
su evidencia se mantiene separada de la calificación adicional con Chrome real
y de cualquier inferencia autenticada.

Se conservan los intentos iniciales: un fixture CDP contestaba HTTP/1.0 al
handshake WebSocket; se corrigió a HTTP/1.1. Otro caso detectó que recrear
`WKContentWorld` entre evaluaciones perdía el snapshot: ahora se conserva el
mismo mundo aislado durante la vida del executor, sin relajar CAS. El negativo
de red descubrió el bypass loopback del sistema y motivó las reglas obligatorias.
Los logs de esos intentos no se presentan como pruebas aprobadas. Las reglas
se expresan sin disyunciones, que la gramática de filtros WebKit no soporta.

El focal de regresión después de corregir la custodia de JavaScript pasó
**39 pruebas nativas, cero fallos, en 20,268 segundos**. Incluye nueve casos
WebKit/política, cuatro de transporte CDP, tres de auditoría de ventanas y
cancelación, y 23 del backend Mac. Log:
`/private/tmp/jarvis-mac-browser-audit-fixed-tests.log`. Los negativos de
cancelación y reset inician un handler propio que continúa 1,5 segundos:
comprueban que la operación sigue pendiente hasta el callback real, conserva
el efecto incierto y no admite repetir su identidad. El focal anterior de
13 pruebas queda como evidencia histórica, no como identidad de las fuentes
posteriores a esta corrección.

El host firmado pasó además **cuatro pruebas, cero fallos, en 3,931 segundos**:
dos del DTO/hash exacto y dos de integración host Swift → RPC firmado → servicio
Python → peer de modelo propio → WebKit real. Se verifican seis claims y
completions, revalidación previa al efecto, un POST único, bytes/hash publicados
en el workspace, reinicio sin replay y claim discordante sin despacho nativo.
Log: `/private/tmp/jarvis-native-automation-integration-second.log`.

La calificación independiente con **Google Chrome 155.0.8059.85 real** pasó
**un caso, cero fallos, en 2,945 segundos**. Se ejecutó
`BrowserAutomationChromeTests` con `JARVIS_REAL_CHROME=1`, el ejecutable
`/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`, un directorio
`user-data-dir` nuevo en `/private/tmp` y un servidor HTTP propio. El fixture
crea su destino con `/json/new`; Jarvis adjunta sólo el ID devuelto. No se
enumera `/json/list`, perfiles ni pestañas del dueño. Se comprueban lectura,
fill con valor observado, click con un POST independiente, referencias antiguas,
origen discordante, navegación y desconexión conservando el target. Una segunda
conexión CDP a ese mismo ID confirma que la pestaña sigue abierta. El cierre
del Chrome propio y del servidor se confirma por el proceso, sin forzarlos.
Log: `/private/tmp/jarvis-real-chrome-tests-final-2.log`.

El caso admite en CI de macOS sólo el Chrome preinstalado, cuando está
disponible. Usa un perfil sintético en el temporal supervisado y una página
propia que devuelve por HTTP la decisión observada para `alert`, `confirm`
y `prompt`. Fuera de CI permanece opt-in. Puede ejecutarse con
`JARVIS_REAL_CHROME=1 ./script/test_desktop.sh --filter BrowserAutomationChromeTests`.
El entorno debe permitir lanzar el navegador y enlazar el fixture loopback;
no se suprime una restricción convirtiendo el fallo en éxito. El intento
inicial quedó bloqueado al abrir el servidor en el sandbox. Los dos siguientes
recorridos de acciones llegaron al final pero fallaron el cierre del arnés:
se interrumpía la salida asíncrona de Chrome con SIGTERM. Ahora se espera el ACK
o cierre CDP acotado, se concede una gracia de salida y se comprueba `waitpid`.
La gracia por sí sola no acredita limpieza. Los logs fallidos se conservan
por separado y no forman parte de la cifra aprobada.

Los hashes de estas fuentes, pruebas y logs figuran en `own_validation` de
[OC-22C](REA_PART22C_SUMMARY.json). La suite general y el recorrido de la app
se registran separadamente en el cierre integrado del bloque.

Los filtros bloquean el subrecurso privado `http://127.0.0.1:<puerto-ajeno>/forbidden`
que una página de prueba intentó cargar; el servidor señuelo no recibió esa
petición. La prueba HTTPS llegó al proxy con su autenticación correcta antes
de fallar por el nombre reservado `.invalid`, sin abrir un destino web externo.

Fuentes de API consultadas: [WebKit WKWebView](https://developer.apple.com/documentation/webkit/wkwebview),
[datos web privados](https://developer.apple.com/documentation/webkit/wkwebsitedatastore/nonpersistent()),
[URLSessionWebSocketTask](https://developer.apple.com/documentation/foundation/urlsessionwebsockettask),
[CDP Target](https://chromedevtools.github.io/devtools-protocol/tot/Target/) y
[CDP Page](https://chromedevtools.github.io/devtools-protocol/tot/Page/), además de
las declaraciones WebKit/Network del SDK local de Apple.

Este incremento no acredita todos los marcos/cross-origin iframes, popups,
extensiones, eventos de entrada física, autenticación de sitios ni todos los
sitios web posibles. El transporte existente es una página CDP elegida; no es
un relay universal de extensiones ni defensa contra malware con el mismo usuario.
Los permisos reales, la app personal y la cuenta del dueño no se usaron en estas
pruebas. La cualificación integrada registra aparte lo observado desde SwiftUI.

## Cualificación de WebKit y Chrome con Codex real

El 11 de noviembre de 2026, dos chats de Jarvis QA Nativa usaron el cliente
oficial de Codex con ChatGPT. Se ejecutó el bundle de desarrollo firmado de
[`7a3f0535`, CI 43079101784](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43079101784)
en macOS 27.2. Jarvis abrió WebKit no persistente y adjuntó sólo el ID de la
pestaña creada para esta prueba en Chrome 157.0.8103.50, con un directorio de
datos nuevo. El bundle de desarrollo admitió únicamente el origen HTTP local
del fixture. No se usaron pestañas, archivos ni perfiles personales del navegador.

| Acción solicitada por Codex | Recibo de Jarvis | Comprobación independiente en ambos motores |
| --- | --- | --- |
| Confirmación y diálogo de texto | Dos diálogos resueltos y aceptados en la pestaña aprobada. | La página registró una confirmación afirmativa y el texto esperado, una vez cada uno. |
| Carga en un formulario | Archivo seleccionado y despacho conocido; el recibo no afirma verificar la transferencia del sitio. | El servidor recibió una vez los 29 bytes y confirmó el nombre y el SHA-256 esperado. |
| Lote de dos rellenos y un clic | Tres pasos, sin índice de fallo. Los rellenos se verificaron en el DOM; para el clic se registró el despacho. | El servidor recibió ambos valores exactos y la secuencia relleno, relleno, clic, una sola vez. |

Las ocho operaciones revisadas mostraron argumentos exactos y exigieron
aprobación individual en el chat de origen. Los dos turnos terminaron y
conservaron un hilo del proveedor y recibos durables (8 en WebKit, 9 en Chrome,
incluidas la apertura o conexión y las observaciones). La huella de cada
salida de operación revisada coincidió con su recibo. Se cerraron Jarvis,
Chrome y el servidor, se confirmó la liberación del perfil y se desmontó y
eliminó la imagen temporal. Pico del volumen supervisado: 212,3 MiB.
[Recibo resumido](qa/browser-codex-native-20261111.json).

Esta prueba cubre el flujo A-34/A-35 desde Codex con páginas sintéticas y
ambos motores reales. La extensión se verificó después, en el apartado
siguiente. Siguen abiertas las variantes de otros marcos, ventanas
emergentes y sitios con autenticación. La CI prueba los componentes y
compila; los recorridos autenticados se acreditan en el Mac.

## Enlace de una pestaña con la extensión de Chrome

REA examinó diez blobs del commit fijado de OpenClaw `1e3ff306`, desde
el popup hasta la conexión, el depurador y la retirada del acceso.
El [resumen estático](REA_COVERAGE.json) conserva el contexto de los lotes
previos. La partición nueva devolvió la evidencia
`ev_818d11b7fb235fb975a2e66ecc6a8e83e1bc2899afb211bc6c63907cc4d38314`
y el resumen
`ev_8aaae123510cdb1290c5d161f5662eb8126469f79e2581e58a0c36b1c1a4e88c`:
108.005 bytes, cero fallos de parseo y 2.913 incógnitas semánticas.
La lectura del popup, del transporte y del ciclo de la pestaña separó
la autenticación del relay del permiso sobre la página. No se ejecutó ni
se importó el código de la referencia. Jarvis elige una sola pestaña y un
solo chat; no adopta los permisos por grupo ni el acceso general.

1. Carga la carpeta `browser/jarvis-relay-extension` como extensión
   desempaquetada en Chrome 155 o posterior. La CI publica la carpeta
   en el artefacto `jarvis-chrome-extension-<commit>`. Para probarla,
   usa un perfil nuevo.
2. En Jarvis, abre el chat → «Mac y navegador» → «Preparar enlace con
   Chrome…». Revisa la invitación. El puerto y el código caducan a los
   dos minutos; el código se consume al conectar.
3. En la pestaña elegida, abre la extensión «Jarvis · Pestaña vinculada»
   desde la barra de Chrome. Introduce allí el puerto y el código y pulsa
   «Vincular esta pestaña». Al aceptar el enlace, Jarvis muestra una referencia
   opaca. Pasa al chat esa referencia y el origen de la página para que
   solicite `browser_attach_relay`. El código se queda fuera del chat.
4. Revisa las operaciones en el chat de origen. Puedes revocar el enlace
   en Jarvis o desde la extensión. Si cierras la pestaña, la recargas o
   navegas por tu cuenta, tendrás que volver a vincularla. Puedes aprobar
   que Jarvis vaya a otra página del mismo origen con `browser_navigate`.

El servidor WebSocket abre un puerto efímero sólo en `127.0.0.1` y exige
el origen de la extensión, el subprotocolo y un código aleatorio de un uso.
El vínculo vive en memoria. La extensión no solicita acceso a todos los
sitios, se adjunta únicamente a la pestaña seleccionada y aplica una lista
cerrada de operaciones; el modelo no puede enviar comandos CDP ni scripts.
El host liga la referencia del relay al chat en sus argumentos firmados.
La sesión directa de CDP y WebKit siguen disponibles por sus propios
recorridos. En el relay se admiten observación y acciones de la página
actual, con los contratos de lote, diálogo principal y carga revisada.
También se puede navegar y descargar bajo las condiciones siguientes.
El historial, los grupos, otras pestañas, otros perfiles y los diálogos de
otros marcos quedan fuera de este enlace.

### Navegación y descarga en el relay 0.2.0

El 12 de diciembre de 2026, la partición REA **OC-40C** de
[`REA_COVERAGE.json`](REA_COVERAGE.json) examinó cinco fuentes inertes de
OpenClaw `1e3ff306` (38.361 bytes, 5.109 nodos y 1.123 incógnitas semánticas).
La evidencia `ev_65cced992e7a0220d302a994cdbe63a17d87ff113f898b787e252726f685d23d`
incluye el alcance de los comandos, eventos, procedencia del documento y
pruebas de navegación. En `tab-document-provenance.js` se observó la
correlación de la respuesta y el evento de carga en la transición desde
`about:blank`. El análisis fue estático y no acredita el comportamiento
dinámico de la referencia.

Jarvis mantiene el vínculo en una sola pestaña y un chat. La navegación
y la descarga requieren al cliente anfitrión y una aprobación por operación,
incluso si quedó una regla anterior para los mismos argumentos.

- **Navegación.** Se revisan la pestaña, el origen y la URL exacta. La
  extensión exige que la pestaña esté activa, que el marco principal siga
  en el documento inicial y que la URL nueva pertenezca al mismo origen,
  sin credenciales ni fragmento. Se invalida el contexto anterior. El
  permiso no expone `Page.navigate` al modelo. El relay correlaciona una
  única navegación con el marco y el nuevo `loaderId`, con independencia
  del orden de llegada de la respuesta y del evento de Chrome. Espera hasta
  cinco segundos por la carga y comprueba el árbol final. Jarvis vuelve a
  observar con un contexto aislado y referencias nuevas. Un destino
  diferente, una descarga en vez de una página, una revocación o una carga
  sin confirmar cierran el vínculo y no se repite el efecto. Chrome usa
  su sesión de red habitual. Una redirección puede haber generado tráfico
  antes del cierre del enlace.
- **Descarga.** Se aprueban la URL del mismo origen y una ruta nueva del
  espacio de trabajo. El cliente nativo revalida la pestaña antes y después
  de recibir hasta 64 KiB por su proxy de red. Usa una sesión efímera sin
  cookies, credenciales ni redirecciones. Sólo el núcleo publica los bytes,
  previa comprobación de autoridad, tamaño y SHA-256. No se concede a la
  extensión el permiso de descargas de Chrome.

Las pruebas de `browser/tests/relay-extension.test.mjs` simulan Chrome y
ejercitan los dos órdenes de carga, cambios de identidad, destinos
inválidos y revocación. `BrowserExtensionRelayTests` usa el enlace WebSocket
local con una extensión simulada y un servidor HTTP sintético.
`tests/test_native_automation.py` cubre la identidad del cliente, la
aprobación no reutilizable y la publicación.

### Chrome aislado en CI

[BrowserRelayChromeTests](../../native/JarvisDesktop/Tests/DesktopCoreTests/BrowserRelayChromeTests.swift)
usa el ejecutor nativo, el enlace WebSocket y Chrome con un perfil nuevo.
El [control del navegador de QA](../../browser/tests/real_chrome_relay.py)
carga una copia de la extensión y abre su ventana emergente en la pestaña
elegida. La invitación de un uso viaja por la entrada del proceso. Una
segunda pestaña sirve de control. La prueba comprueba el nuevo documento,
el rechazo de la referencia anterior y de otro chat, una autorización
retirada antes de descargar, una sola petición HTTP y el cierre del enlace.

La suite completa de macOS exige el SHA-256 de los 28 bytes sintéticos.
Tras el éxito de Swift, el marcador `BrowserRelayChromeTests Chrome real SHA-256`
debe coincidir con el [acta](qa/paso-2-20261226.json). El diagnóstico focal
de medios usa otro filtro y queda fuera de este requisito. En este caso
el ejecutor entrega los bytes sin escribirlos. La [prueba local del relay
0.2.0](#relay-020-con-codex-y-escritura-en-el-espacio-de-trabajo) comprueba
también la publicación desde el chat.

La [CI de `0d30b121`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52015665956)
confirmó el marcador de Chrome real en la suite Swift. La huella del
contenido recibido fue
`af8367f1183107d6d4dec5e99bcadcb7957ccb330455996cb42f75471cc83e6a`.
El [acta](qa/paso-2-codex-20261226.json) separa esta ejecución de los
nueve escenarios con el proveedor oficial.

La prueba integrada de `NativeAutomationIntegrationTests` añade el servicio
Python, el host nativo por IPC firmado y un proveedor sintético. Verifica
el rechazo de una acción individual sobre un documento anterior. Un acuse
ausente o contradictorio deja el efecto incierto. La denegación no puede
producir una petición de descarga. Se exige una aprobación nueva para
publicar. El control de la suite completa requiere dos huellas independientes,
`chrome-relay.sha256` y `chrome-workspace.sha256`. La segunda se calcula
leyendo el archivo del espacio de trabajo tras cerrar el servicio.

## Cualificación del relay con Codex real

El 12 de noviembre de 2026 se usó el bundle firmado de desarrollo de
[`5ab3e929`, CI 43235572014](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43235572014)
con su extensión propia y Chrome 157.0.8103.78 en un perfil vacío.
El popup real enlazó la pestaña elegida al chat A mediante la invitación
de Jarvis. Codex oficial invocó `browser_attach_relay` con aprobación
nativa y no recibió el código ni un endpoint CDP.

En el chat A, Codex resolvió una confirmación y un diálogo de texto,
cargó el archivo sintético y ejecutó un lote de dos rellenos y un clic.
El servidor confirmó una vez cada resultado, los 29 bytes y el SHA-256
de la carga, y los dos valores en orden. La otra pestaña de Chrome sólo
registró su propia carga inicial. Mientras el enlace seguía activo, una
observación aprobada en el chat B recibió `browser_tab_unavailable`.
Tras pulsar «Revocar acceso» en el popup, la misma observación desde A
también recibió ese rechazo. Ningún intento produjo efectos nuevos.

Los tres turnos terminaron con Codex real y conservaron diez recibos
durables. Se cerraron Jarvis, Chrome y el servidor de prueba; se confirmó
la liberación del perfil y se eliminó el volumen temporal. Pico supervisado:
217,6 MiB. [Recibo resumido](qa/browser-extension-codex-native-20261112.json).

La compilación de ese artefacto pasó. En la suite Swift de la misma
ejecución, tres casos registraron `CancellationError` al cancelar el
temporizador de una invitación ya consumida. El cierre de los temporizadores
se cambió a cancelación sin excepción, con los mismos plazos. Con el bundle
[`cf51448f`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43241092707),
Codex real volvió a enlazar y resolver una confirmación. Revocar desde
Jarvis invalidó la referencia; el nuevo volumen temporal también se eliminó.
El diagnóstico de Swift de esa ejecución aisló un fallo del cliente
sintético al enviar. La prueba posterior usa una negociación WebSocket
explícita y distingue el rechazo del par de un timeout del cliente.

### Relay 0.2.0 con Codex y escritura en el espacio de trabajo

El 26 de diciembre de 2026 se usó la base `2fde21fc` con Chrome
159.0.8154.113 aislado y Codex con ChatGPT. El [acta de siete turnos](qa/relay-portales-reinicio-20261226.json)
registra las decisiones, las huellas de los recibos y la limpieza de cada
turno. Se cotejaron los efectos con Chrome, el servidor de prueba y el archivo.

1. A enlazó la pestaña de `/batch`. El intento de observarla desde B
   devolvió `browser_tab_unavailable`. A navegó a `/other` en el mismo origen.
   Cambió el identificador del documento y la pestaña de control siguió intacta.
2. Un lote de un paso con la referencia anterior recibió
   `browser_snapshot_stale` con efecto `known`. La llamada real fue
   `browser_action_batch`. La [acción individual con Codex](#acción-individual-con-una-referencia-obsoleta)
   se comprobó el 30 de diciembre.
3. Denegar la primera descarga evitó tanto la petición al servidor como la
   creación del archivo. Con una aprobación nueva hubo un único GET a
   `/download`. Los 28 bytes escritos en el espacio de trabajo coincidieron
   con el recibo verificado y con el SHA-256
   `af8367f1183107d6d4dec5e99bcadcb7957ccb330455996cb42f75471cc83e6a`.
4. Tras revocar desde la ventana emergente de la extensión, A recibió
   `browser_tab_unavailable` al observar de nuevo. No hubo otra descarga.

### Acción individual con una referencia obsoleta

El 30 de diciembre de 2026 UTC, Jarvis rechazó una escritura sobre un
campo que conservaba la misma etiqueta y referencia `r1` después de
navegar. La versión del documento había cambiado. La ventana de Jarvis
mostró `browser_snapshot_stale` y los dos campos conservaron `BASE`.

Se usaron el cliente oficial Codex con ChatGPT, Chrome 159.0.8154.113 en
un perfil nuevo sin interfaz gráfica, la extensión de Jarvis 0.2.0 y la
app de desarrollo de [CI de 7eea5d6a](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52659360807) con Python externo.
Se verificaron las huellas de ambos artefactos, la firma local del bundle
y la coincidencia de los seis archivos de la extensión con el repositorio.
El perfil aislado solo admitió como excepción el origen HTTP local de la
prueba. La [revisión 2467e507](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52664974155) añade exclusivamente pruebas.
La app, la extensión y el núcleo se mantuvieron idénticos.

| Turno aprobado por IPC firmado | Qué se comprobó |
| --- | --- |
| `browser_attach_relay` | La extensión vinculó al chat una pestaña en `/batch`. Su campo «Campo A35» tenía la referencia `r1`. La otra pestaña quedó fuera del enlace. |
| `browser_navigate` | La misma pestaña cargó `/other` en el mismo origen. La referencia `r1` y la etiqueta coincidían con las anteriores, pero cambió `snapshot_id`. |
| `browser_action` | Codex pidió una sola acción `fill` con `MARCADOR A35` y la instantánea anterior. La solicitud exacta se aprobó. El host de Jarvis la rechazó antes de despachar la escritura a Chrome. |

La [comprobación de identidad](../../native/JarvisDesktop/Sources/DesktopCore/BrowserAutomationExecutor.swift)
precede al despacho. El [host nativo](../../native/JarvisDesktop/Sources/DesktopCore/NativeAutomationHost.swift)
informó de un efecto conocido con `succeeded=false` y `verified=false`.
No se confundió el rechazo con una denegación de permiso ni con pérdida
del acuse. El turno del modelo terminó normalmente.

Se leyeron ambos campos directamente en Chrome antes de aprobar el relleno
y tras el rechazo. Los contadores de entrada, cambio, clic, teclado,
pegado y envío siguieron a cero. El servidor recibió una carga de cada
página y ninguna notificación de escritura. Se cotejaron los identificadores
de operación y las huellas de los tres recibos con los eventos del chat
y con SQLite al cerrar la app. No hubo reintento ni lote. La prueba de
descarga anterior se conserva por separado.

Los [recibos y las evidencias de REA](qa/a35-accion-chrome-20261230.json) distinguen la ventana
nativa, los efectos observados en Chrome y la lectura estática. Se volvieron
a analizar los cinco archivos de OC-40C y la extensión publicada. Ambas
huellas de conjunto coinciden con el [ensayo anterior](qa/relay-portales-reinicio-20261226.json).
La referencia orienta la comprobación del documento y del alcance de la
pestaña. No se ejecutó OpenClaw. Se conservan 1.123 y 866 incógnitas
semánticas, respectivamente.

Las [dos pruebas de JavaScript](../../browser/tests/relay-extension.test.mjs)
ejercitan los scripts de Jarvis en un documento sintético. Cubren una
mutación pendiente, el cambio de valor tras inspeccionar y la reutilización
de una referencia con otra instantánea. Un clic válido se ejecuta una vez.
La [prueba ampliada de Swift](../../native/JarvisDesktop/Tests/DesktopCoreTests/BrowserRelayChromeTests.swift)
usa Chrome real en CI y un campo sustituido por un clon en la misma URL.
Comprueba que el campo siga vacío y que ninguna referencia antigua alcance
el punto previo a la escritura, también tras navegar. El cierre de A-35
se limita a una pestaña, un chat y un origen por vínculo.
