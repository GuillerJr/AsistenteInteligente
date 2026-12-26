# Enlaces temporales a servicios de una sesión

El punto 15 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
añade `portal` al chat y a los controles nativos del dueño. Cada enlace
queda ligado a la sesión y al destino de loopback que se revisó.

## Contratos observados con REA

Los lotes OC-38W y OC-38X examinan selecciones inertes extraídas de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo se contrastó con su
objeto Git. El registro conserva el SHA-256 de las selecciones, las huellas
de sus archivos y los Evidence IDs. El análisis es estático y se limita a
las fuentes seleccionadas. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-38W | Siete fuentes de esquema, acciones de herramienta y gateway, vinculación de la sesión y del entorno. Cero fallos de análisis y 612 incógnitas semánticas. | `ev_a82d4bd2796b50b61dab02578e4087b73e6cb8f86735e35dc7eaf8b0109b4a49` |
| OC-38X | Seis fuentes de proxy HTTP y WebSocket, orígenes, autenticación, custodia, transporte de nodo y alcance del navegador. Cero fallos de análisis y 1.530 incógnitas semánticas. | `ev_f81db7a0b5dd8a65e3786e9875f1b258de067c63b17a01ea91b3633d775f0925` |
| OC-40E | Dos archivos de pruebas HTTP y utilidades, 30.521 bytes, 4.639 nodos AST y 1.144 incógnitas semánticas. Sin errores de análisis. | `ev_621481c460a72e327eb6bca99818303e8b5f41c34c2c669297a4a630a1f321a9` |
| OC-40M | Tres archivos de redirecciones, cabeceras y pruebas del transporte, 40.135 bytes, 5.854 nodos AST y 1.637 incógnitas semánticas. Sin errores de análisis. | `ev_3f08f971170e58c63ef311a2f430f72b0212719a65f0ecbef0567a6f804d2eeb` |
| OC-40R | Cuatro fuentes sobre el cambio de protocolo y la retirada de conexiones. Cero fallos de análisis y 1.889 incógnitas semánticas. | `ev_1c3f6c7c7c5aa95c5b2395b8320cc1ba5f3e2abe4b05fc1522ec702832248e17` |

`portal` pertenece a los 67 IDs base. El recorrido global puede seleccionar
un puerto del host del gateway o un entorno disponible según su autoridad.
Las RPC `portal.session.*` corresponden a una variante restringida. Antes de
abrir un destino, capturan la autoridad vigente del chat y un entorno
admitido. El vínculo incluye la revisión del ciclo de vida de la sesión y
la generación del entorno. El listado y el cierre usan ese mismo ámbito.
[Herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/portal-tool.ts#L49) ·
[Autoridad de sesión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/portals.session.ts#L17)

La referencia entrega un origen distinto para el portal y separa la URL
con credencial de la URL de la aplicación. Omite la credencial al
proyectar el listado para una lectura sin permiso de escritura y al
publicar eventos. El proxy autentica por enlace y aísla las cookies que
envía a cada destino. El transporte de nodo retiene la autoridad del
entorno durante su conexión. Asignar un enlace deja sin verificar su
alcance desde el navegador solicitante y si se mostró la aplicación.
[Proyección del listado](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/portals.ts#L125) ·
[Autenticación del proxy](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/portals/portal-http-proxy.ts#L146) ·
[Alcance del navegador](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/docs/gateway/portals.md#L40)

El cierre retira el destino y termina el transporte bajo su custodia.
El proceso de la aplicación conserva su ciclo de vida. Una retirada de
autoridad comprueba la instancia vigente antes de cerrar, para que una
señal anterior no cierre una reapertura. En la selección se observó una
vigencia asociada a la custodia del enlace, con cierre explícito o fin de
la autoridad del recurso. El plazo fijo de Jarvis responde al requisito
de caducidad de este punto.
[Cierre del servicio](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/portals/portal-service.ts#L374) ·
[Retirada por instancia](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/portals/portal-service.ts#L626)

## Recorrido en Jarvis

1. El dueño revisa la sesión, el puerto de `127.0.0.1`, las rutas y la
   caducidad. El recorrido del modelo exige aprobación nueva para abrir
   o cerrar. La acción iniciada por el dueño en la app usa el control
   firmado y su revisión de la operación.
2. Cada enlace abre un listener local efímero que atiende una lectura
   HTTP GET del destino exacto y los saltos aprobados. El puerto del servicio debe estar entre
   1024 y 65535. La vigencia se puede elegir entre 15 y 900 segundos y
   la app propone 300 segundos. Los enlaces viven en memoria. El modelo
   y los listados reciben metadatos, y el dueño obtiene la credencial
   con una solicitud nativa separada de esa misma sesión.
3. En el modo HTTP sin recursos ni saltos adicionales, Jarvis acota la lectura a 4 MiB y ocho segundos y entrega HTML con
   scripts y subrecursos bloqueados. También admite texto UTF-8 y JSON.
   El destino sólo recibe los datos necesarios del GET. La revisión fija
   el puerto y la ruta. Un servicio que se reinicie en ese puerto durante
   la vigencia del enlace sigue atendiendo el mismo destino revisado.
   La caducidad, el cierre y la retirada de autoridad cancelan el
   transporte pendiente de ese enlace. El archivado, borrado de la sesión y el
   cierre del servicio retiran sus enlaces.

## Subrecursos locales aprobados

El 12 de diciembre de 2026, OC-40E contrastó las pruebas de
[cabeceras y separación entre portales](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/portals/portal-http-proxy.test.ts#L270).
En la referencia se observan solicitudes posteriores y cookies por destino.
Para la vista estática de Jarvis, el núcleo obtiene sólo las rutas aprobadas
y el navegador recibe un único documento. Esta decisión y los límites
siguientes son propios de Jarvis.

En «Portales del chat», el dueño puede escribir una ruta por línea en
«Estilos e imágenes opcionales». En `portal` con `action=open`, el campo
opcional `subresources` acepta de una a ocho rutas diferentes, de hasta
160 caracteres cada una. Se admiten las extensiones en minúscula `.css`,
`.png`, `.jpg` y `.jpeg`. La revisión, el recibo, el listado y el cierre
conservan esa selección. El panel y la tarjeta del chat muestran cada
GET completo. Una URL, un puerto adicional, un duplicado, una consulta o
un segmento de recorrido invalidan la solicitud antes de abrir el enlace.

Para una página `/ui/index` con una hoja `main.css` y una imagen `/logo.png`,
el conjunto sería `["/ui/main.css", "/logo.png"]`. Una ruta declarada y
ausente de la página no genera una petición. Una referencia no aprobada
se omite. Cada recurso aceptado se lee una sola vez por carga, al mismo
puerto de loopback. Se descartan cabeceras y credenciales ambientales.
El núcleo reconstruye etiquetas de presentación, inserta los estilos
con un valor aleatorio de CSP por documento y las imágenes como datos.
Se excluyen scripts, marcos, enlaces activos, redirecciones del navegador y formularios.
La lista de CSS se limita a reglas estáticas sin funciones, importaciones,
escapes ni comentarios. Se comprueban el tipo de respuesta, cabecera y
dimensiones declaradas de las imágenes. La decodificación la hace el navegador.

El tiempo conjunto es de ocho segundos. Las lecturas comparten 4 MiB por
carga y el documento resultante también debe caber en 4 MiB. Cada HTML
de origen admite 256 KiB, cada CSS 64 KiB y cada imagen 1 MiB, hasta
4.194.304 píxeles y 4.096 por lado. Las recargas del mismo enlace se
serializan y comparten 64 GET y 16 MiB de lectura durante su vigencia.
Los intentos fallidos consumen la reserva de esa petición. Un fallo al
leer o validar un recurso solicitado impide devolver una vista parcial.
La caducidad y la revocación se comprueban para cada lectura.

Las pruebas cubren aprobación, sustitución, rechazo, cuotas concurrentes,
aislamiento y vencimiento durante la lectura de una imagen. El caso de
WebKit comprueba el color calculado, los píxeles y los GET de origen.
La evidencia histórica siguiente corresponde al recorrido sin recursos.

## Redirecciones HTTP con rutas aprobadas

OC-40M contrasta la [prueba de reescritura del origen publicado](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/portals/portal-service.test.ts#L512)
con el [proxy del lote OC-38X](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/portals/portal-http-proxy.ts#L309).
La referencia distingue redirecciones absolutas de loopback y relativas.
El lote también revisa [cabeceras entre orígenes](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/infra/net/redirect-headers.ts#L24)
y una [prueba de reutilización de cuerpos HTTP](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/infra/net/fetch-guard.release.test.ts#L35)
en el transporte general de OpenClaw. Esas dos fuentes no demuestran que el
proxy use esas mismas funciones. La siguiente política es propia de Jarvis.

En «Portales del chat», «Redirecciones opcionales» admite hasta cuatro
destinos en orden, uno por línea. En el chat, `portal` con `action=open`
acepta el campo opcional `redirects`. Por ejemplo, para abrir `/entrada`
que redirige a `/inicio` y después a `/qa/view`, se revisa
`redirects=["/inicio", "/qa/view"]`. Cada ruta debe empezar por `/`, medir
hasta 160 caracteres y ser distinta de las otras, de la inicial y de los
recursos. La revisión y el recibo conservan el orden. Al omitir ese campo
se rechazan todas las redirecciones.

Cada paso debe devolver 301, 302, 303, 307 o 308 y una sola cabecera
`Location` que coincida con el siguiente GET aprobado. Se reconoce la
ruta absoluta, su forma relativa al directorio actual o la URL exacta
`http://127.0.0.1:<puerto>/<ruta>`. Se rechazan otros orígenes, alias,
credenciales, parámetros, fragmentos, escapes y rutas ambiguas. Una
respuesta final prematura, un salto adicional o una redirección de CSS
o imagen cancela la vista. El núcleo construye cada GET con la ruta
revisada, sin transportar cookies, credenciales ni la URL del enlace.
El navegador recibe el documento final filtrado. Los recursos se resuelven
desde el último directorio.

Los saltos comparten el plazo de ocho segundos y las cuotas de lectura
con el documento y sus recursos. Cada cuerpo intermedio consume hasta
64 KiB y se descarta. La respuesta final admite hasta 256 KiB antes de
incorporar recursos. La retirada del enlace o de su autorización interrumpe
la cadena. Las [pruebas de transporte](../../tests/test_portal_transport.py)
y [sesión](../../tests/test_session_portals.py) incluyen orden, aislamiento,
caducidad y límites compartidos. La [prueba de WebKit](../../native/JarvisDesktop/Tests/DesktopCoreTests/PortalBrowserIntegrationTests.swift)
confirmó dos saltos y los GET exactos del documento, el CSS y el PNG del
servicio sintético en macOS. El recurso sin referencia se omitió. El caso
terminó en 17,795 segundos en la [CI de 8e03ec23](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48999799495).

## Texto en vivo

OC-40R examina el [cambio de protocolo del proxy de OpenClaw](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/portals/portal-http-proxy.ts#L422-L540)
y las [pruebas de cierre](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/portals/portal-http-proxy.test.ts#L677).
La referencia mantiene conexiones bidireccionales. El alcance de esta
entrega de Jarvis es leer mensajes de texto de un servicio del propio Mac.

Elige «Texto en vivo (WebSocket)» o pide `portal` con `action=open` y
`websocket=true`. El modo figura en la revisión, el listado y el cierre.
En HTTP se omite la opción. Se rechazan valores ambiguos, redirecciones
y recursos auxiliares en el modo en vivo. Listar o destacar el enlace con
[`screen`](PHASE_A_SCREEN.md#selección-de-un-portal-del-chat) no contacta al servicio.

- Al abrir la URL privada, Jarvis negocia con la ruta aprobada en
  `ws://127.0.0.1` según [RFC 6455](https://www.rfc-editor.org/rfc/rfc6455).
  Genera el saludo sin reenviar cabeceras del navegador. Valida la respuesta
  antes de entregar texto plano, sin subprotocolos, cookies ni scripts.
- Cada mensaje UTF-8 completo termina en un salto de línea. Se admiten
  fragmentos y tramas de control. Hacia el origen solo se envían el saludo,
  la respuesta a ping y el cierre. Los datos binarios o inválidos terminan
  la lectura. Si ya empezó la emisión, el navegador puede conservar el
  prefijo válido. El tiempo de presentación depende del búfer del navegador.
- El saludo tiene ocho segundos. La lectura completa admite hasta 60 s,
  256 mensajes, 64 KiB por mensaje y 1 MiB incluyendo separadores.
  El enlace comparte 64 lecturas y 16 MiB. Una lectura interrumpida puede
  consumir toda su reserva. La vigencia del portal manda incluso en reposo.
  El cierre del cliente o la pérdida de autoridad corta el origen.

En [15b35b37](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49021576582)
el caso de WebKit para texto en vivo pasó en 2,068 s y el de HTTP en
17,633 s. Se comprobó que crear y listar el portal, así como obtener
su URL temporal, no inició la conexión WebSocket. La prueba de WebKit solo accedió al servidor sintético
al navegar, recibió etiquetas literales, texto UTF-8 y ningún script.
Esa ejecución tuvo un fallo aparte en el caso de AppKit de `screen`.

En la comprobación adicional por IPC firmado, dos chats abrieron en
paralelo la misma ruta del mismo puerto. El cierre desde el chat ajeno
fue rechazado. Tras el cierre autorizado del primero, su servidor vio
el fin de conexión y el navegador del segundo recibió otro mensaje en
el mismo socket. Pasaron los 66 casos focales de `test_session_portals.py`
en una selección independiente con limpieza confirmada.

[Pruebas de transporte](../../tests/test_portal_websocket.py) ·
[Controles por sesión](../../tests/test_session_portals.py) ·
[WebKit en macOS con servidor local sintético](../../native/JarvisDesktop/Tests/DesktopCoreTests/PortalBrowserIntegrationTests.swift)

## Portales con el mismo destino

Se abrieron dos portales en A y otro en B con la misma etiqueta, ruta,
puerto y modo WebSocket. El modelo sintético recibió solo los de A.
El listado original se cortaba en el byte 512 del recibo persistente.
Ahora las operaciones de portal conservan hasta 4.096 bytes. Si el
listado supera ese tamaño, el recibo contiene `portal_ids` en el orden
original y marca `output_truncated`. La huella y el tamaño corresponden
al listado completo que recibe el modelo. Ninguno incluye la URL privada.

El acuse de `screen` confirmó el segundo ID. Hasta entonces no hubo tráfico
al origen. Después, dos clientes HTTP abrieron la emisión elegida y la de B.
Se rechazó un intento de cierre cruzado. El cierre aprobado en A cortó
su conexión, mantuvo disponible el otro enlace de A y permitió recibir otro
mensaje en B sin reconectar. La prueba también comprobó el caso de cuatro
entradas con las rutas y etiquetas máximas.

El [acta local](qa/a60-a62-portales-20261226.json) corresponde al servicio
de Jarvis, IPC firmado y sockets locales. El controlador de ventana y
el modelo fueron sintéticos.

En una [segunda comprobación con Codex real](qa/fase-a-codex-20261226.json),
el listado íntegro midió 547 bytes y solo contenía las dos entradas de A.
Codex consultó el estado de la ventana y solicitó mostrar la segunda.
El receptor de ventana de prueba cotejó los argumentos y la huella y
devolvió el acuse v4. Hasta ese momento hubo cero conexiones al origen.
Dos clientes de prueba abrieron las emisiones. El cierre cruzado fue
rechazado. Al cerrar la seleccionada terminaron ambos extremos, la primera
de A quedó disponible y B recibió otro mensaje en la misma conexión.

El 26 de diciembre de 2026 se [repitió con Codex real y la ventana nativa](qa/relay-portales-reinicio-20261226.json)
sobre `2fde21fc`. La vista de accesibilidad mostró dos enlaces homónimos en
A y uno en B. El listado de A midió 557 bytes. Codex consultó el estado y
seleccionó el segundo. La ventana confirmó el ID con el
[acuse v4](PHASE_A_SCREEN.md#selección-de-un-portal-del-chat). Hasta ese
momento el origen seguía sin conexiones.

Dos lectores de prueba obtuvieron por IPC firmado las URL privadas del
segundo enlace de A y del de B. Las abrieron por HTTP local, sin usar
el navegador predeterminado ni registrar las URL. El origen recibió dos
conexiones con el GET y la negociación WebSocket previstos. Jarvis rechazó
el cierre desde otro chat. El cierre autorizado del segundo enlace de A
cortó ambos extremos de su emisión. El primero quedó disponible y B recibió
otro marcador en su conexión. Al terminar se cerraron los tres enlaces.

## Cualificación del portal local con navegador

La prueba de `56dda52e29d87518b68c47c5fff0cec6d179ce52` ejecutó
WebKit con datos de navegación efímeros, el cliente nativo por IPC
firmado, el listener de Jarvis y un servicio HTTP de prueba real.
Cada chat listó su propio portal. El segundo chat recibió un rechazo
del servicio al intentar recuperar el enlace del primero o solicitar
su cierre, aunque conocía el ID.

WebKit mostró el marcador del destino de cada chat. Después del cierre
aprobado del primer enlace, una nueva navegación a su misma URL recibió
un error de conexión. Para medir la caducidad se abrió otro enlace en A
con los 15 segundos de vigencia mínimos. Después del plazo monotónico real,
una navegación nueva falló antes de consultar su estado por IPC. El
enlace de B siguió mostrando su marcador después de ambos cortes.
El oráculo independiente registró cinco GET exactos a las rutas
revisadas y al puerto de origen, sin reenviar Cookie, Authorization
ni Referer. [Prueba WebKit](../../native/JarvisDesktop/Tests/DesktopCoreTests/PortalBrowserIntegrationTests.swift)

La prueba de contratos por IPC cubre además una decisión de cierre
presentada desde B y rechazada. El enlace de A sigue abierto, y el
servicio exige una revisión nueva antes de que A cierre. El cierre
aprobado corta ambos sockets de la lectura en curso sin entregar el
cuerpo parcial. El servicio de origen y el enlace de B conservan su
funcionamiento. [Prueba de cierre en curso](../../tests/test_session_portals.py)

La CI de ese commit aprobó 5.031 pruebas Python en Ubuntu y 5.078 en
macOS, con 48 y una omitidas respectivamente. Pasaron 874 pruebas
Swift sin omisiones ni fallos, incluido el caso de WebKit en 17,460
segundos. También pasaron el bundle autocontenido y la instalación
aislada del paquete. La selección focal del portal aprobó 65 casos,
con un pico temporal de 3,52 MiB y limpieza confirmada.
[Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42897303572)

El aislamiento entre chats corresponde a las operaciones firmadas de
listado, recuperación y cierre. La URL es una credencial temporal
de portador en loopback. Quien la posee puede usarla mientras esté
vigente. Esta cualificación cubre una respuesta del destino aprobado.
Las aplicaciones dinámicas, el WebSocket bidireccional, LAN, ingress remoto y
nodos quedan abiertos, junto con la equivalencia amplia de A-62.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
