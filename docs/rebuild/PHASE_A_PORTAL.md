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

1. El dueño revisa la sesión, el puerto de `127.0.0.1`, la ruta y la
   caducidad. El recorrido del modelo exige aprobación nueva para abrir
   o cerrar. La acción iniciada por el dueño en la app usa el control
   firmado y su revisión de la operación.
2. Cada enlace abre un listener local efímero que atiende una lectura
   HTTP GET del destino exacto. El puerto del servicio debe estar entre
   1024 y 65535. La vigencia se puede elegir entre 15 y 900 segundos y
   la app propone 300 segundos. Los enlaces viven en memoria. El modelo
   y los listados reciben metadatos, y el dueño obtiene la credencial
   con una solicitud nativa separada de esa misma sesión.
3. Jarvis acota la lectura a 4 MiB y ocho segundos y entrega HTML con
   scripts y subrecursos bloqueados. También admite texto UTF-8 y JSON.
   El destino sólo recibe los datos necesarios del GET. La revisión fija
   el puerto y la ruta. Un servicio que se reinicie en ese puerto durante
   la vigencia del enlace sigue atendiendo el mismo destino revisado.
   La caducidad, el cierre y la retirada de autoridad cancelan el
   transporte pendiente de ese enlace. El archivado, borrado de la sesión y el
   cierre del servicio retiran sus enlaces.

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
Las redirecciones, los subrecursos, WebSocket, LAN, ingress remoto y
nodos quedan abiertos, junto con la equivalencia amplia de A-62.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
