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

La validación usa servicios HTTP locales y sesiones de prueba. Este
recorrido cubre una respuesta del destino aprobado. Las redirecciones,
los recursos subordinados de una aplicación, WebSocket, LAN, ingress
remoto y nodos quedan abiertos, junto con la cualificación productiva
amplia de A-62. [Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
