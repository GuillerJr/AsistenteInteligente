# A-02 · Solicitudes, orden de eventos y errores de IPC

## Referencia estática con REA

El lote [OC-44](REA_COVERAGE.json) estudia once fuentes TypeScript de
OpenClaw en el commit `1e3ff306abaff29f03e7668d53b01c07f10294ac`.
Se leyeron los blobs con `git show` en una carpeta privada temporal. Se
cotejaron el identificador Git y el SHA-256 de cada fuente con los bytes
originales y las identidades de los módulos que REA analizó. El clon se
conservó intacto y no se ejecutó la referencia.

### Qué identifica cada número

| Identidad | Evidencia y comportamiento observado |
| --- | --- |
| Solicitud RPC | [`frames.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/packages/gateway-protocol/src/schema/frames.ts#L174-L205) separa solicitudes y respuestas con `id` de eventos con `seq` opcional. [`authenticated-request-dispatch.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server/ws-connection/authenticated-request-dispatch.ts#L319-L344) conserva el ID al responder, incluso ante un error de serialización. |
| Solicitud pendiente | [`pending-request.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/packages/gateway-client/src/pending-request.ts#L298-L320) ignora respuestas sin solicitud pendiente coincidente. Cuando se espera el resultado final, `accepted` notifica la admisión una sola vez y mantiene la espera. |
| Entrega por conexión | [`server-broadcast.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-broadcast.ts#L449-L474) mantiene un contador por cliente. Una entrega descartada por lentitud consume su número para hacer visible el hueco. [Los envíos dirigidos y generales](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-broadcast.ts#L683-L687) comparten el contador. |
| Reacción al hueco | [`protocol-client.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/packages/gateway-client/src/protocol-client.ts#L470-L501) detecta saltos hacia delante. Puede entregar antes un estado terminal del chat. Avisa del hueco y cierra la conexión aún vigente. [Una conexión nueva](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/packages/gateway-client/src/protocol-client.ts#L201-L208) reinicia el contador exterior. |
| Ejecución | [`server-chat.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-chat.ts#L1164-L1197) mantiene otra secuencia por ejecución. Si ya había secuencia y falta continuidad, puede notificar al cliente el turno afectado y los valores esperado y recibido. El control de continuidad depende de la publicación del ciclo de vida. |
| Repetición de un envío | [`chat-send-pre-admission.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/chat-send-pre-admission.ts#L201-L253) comprueba conflictos antes de devolver un resultado guardado. Distingue una ejecución aceptada y aún activa de otra que sigue en admisión. |

### Errores antes de ejecutar

- [`message-handler.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server/ws-connection/message-handler.ts#L280-L314) valida la primera petición de conexión y sus
  parámetros. Cuando la envoltura de solicitud es válida, permite
  correlacionar el rechazo con el ID recibido.
- [`connect-admission.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server/ws-connection/connect-admission.ts#L228-L273) comprueba el intervalo de versiones. Hay reglas
  específicas para sondas y nodos. Una incompatibilidad produce
  `INVALID_REQUEST` con detalle `PROTOCOL_MISMATCH`, sin reintento, y
  cierre de la conexión.
- [`server-methods.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods.ts#L390-L414) rechaza un método desconocido. En los métodos
  con esquema, [`validation.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/validation.ts#L21-L87) devuelve un error de validación
  y evita ejecutar el manejador si los argumentos son inválidos.

### Límites de la comparación

El transporte de referencia usa WebSocket. El criterio de Jarvis se
comprueba en su IPC local firmado. Conviene rastrear por separado la
solicitud del cliente, la ejecución aceptada y el cursor de sus eventos.
No se deduce de la referencia que una numeración de conexión confiera
idempotencia, ni que se rechacen todos los eventos atrasados. La lectura
estática tampoco prueba orden de llegada en una red real.

REA procesó 256.068 bytes, 28.025 nodos del árbol de sintaxis y 701
hallazgos, sin errores de análisis. Registró 5.323 incógnitas semánticas.
La selección dejó fuera dependencias y otros métodos del catálogo. El
registro del lote conserva las once rutas, tamaños, huellas y nodos
de fuente.

| Registro | Identificador |
| --- | --- |
| SHA-256 de la partición | `e1c49879a2cb1f643728c574253334b71036bc47c5d025d2a2d1b9418f31a891` |
| Análisis REA | `ev_949129f809b83cb6abee54b5a0dad4acae3ece5f2db2ab72c498da17264d0a41` |
| Resumen REA | `ev_a5a750083898cba2b089610f0f9a493cf2cfa426cf8ad9506f34778fcd04d78c` |
| Vista de módulos REA | `ev_e52208e64e1aaa28d6a3c69ed7281382021ce5efda0c12b7fc7cec1090891a89` |

## Contrato de Jarvis · 28 de diciembre de 2026 UTC

El [servicio](../../src/jarvis_core/service.py) acepta una solicitud
identificada por `request_id` y devuelve el mismo valor en `run_id`.
Otra conexión puede consultar ese turno sin repetirlo. El ID de JSON-RPC
identifica cada llamada y el contador firmado pertenece a su conexión.
El cursor `after` cuenta eventos persistidos del turno. Un turno de otro
chat no permite continuar esa lectura.

El riesgo de perder el último fragmento aparecía si el servicio terminaba
entre la lectura de eventos y la consulta del estado. Los clientes
[Python](../../src/jarvis_core/product_client.py) y
[Swift](../../native/JarvisDesktop/Sources/DesktopCore/RunEventReader.swift)
consultan primero el estado y después leen las páginas pendientes. El
almacén confirma el recibo terminal y su evento en la misma transacción.
Cada página identifica sesión, temporalidad y turno. Los clientes exigen
secuencias consecutivas desde el cursor y validan la página entera antes
de presentar el primer evento. Una página admite hasta 50 filas y reserva
2 KiB de los 256 KiB para la envoltura. Un evento individual que excede
ese presupuesto devuelve `-32004` sin avanzar el cursor.

El [transporte](../../src/jarvis_core/protocol.py) distingue versión
incompatible de JSON-RPC (`-32600`), método desconocido (`-32601`) y
parámetros inválidos (`-32602`). La comprobación del servicio requiere
`jarvis`, `jarvis-local-rpc` y versión 1. Una respuesta que no permite
confirmar el inicio conserva la incertidumbre y no autoriza repetirlo.

### Si el servicio acepta el turno y falla el acuse

La vista REA `ev_064079a10326302672b7e94a44a0c0b5614521fed5381a3eea8be8e3402bee71`
recupera las referencias de `chat-send-pre-admission.ts` de OC-44, entre
ellas las funciones de comparación de reintentos y detección de conflictos.
Es una consulta al lote conservado. Se mantienen las 11 fuentes originales
y las limitaciones del análisis estático.

En Jarvis, un plazo agotado (`-32002`), un error interno (`-32603`) o una
respuesta imposible de codificar (`-32004`) pueden aparecer después de
que el servicio cree el turno. Una lectura interrumpida o una respuesta
mayor que el límite del lector tampoco confirman el resultado. El cliente
devuelve `outcome=unknown`, conserva el ID y bloquea un nuevo envío de esa
misma operación. ACP mantiene la sesión pendiente. Otra conexión autorizada
puede consultar el turno por su ID original y leer sus eventos.

El mismo código `-32004` puede surgir al codificar localmente una petición
antes de escribir en el socket. En ese caso el cliente confirma el rechazo
y conserva el contador de la conexión. Esta distinción depende del punto
donde ocurrió el error.

### Coherencia del recibo antes de leer eventos

Dos vistas del lote OC-44 conservado permiten localizar el cliente de
protocolo y el manejador de eventos de la referencia sin repetir su análisis.

| Fuente | Referencias de módulo | Evidencia REA |
| --- | ---: | --- |
| `packages/gateway-client/src/protocol-client.ts` | 21 | `ev_0cffcb42333fa2ff8ca5f5510fc6fc543100fdaed9ce28cd3ad485cbe057613f` |
| `src/gateway/server-chat.ts` | 76 | `ev_253fca70fb59fd3e86e44d4e7afff44cefcbeaefa2acfdd0a1bb42ec29716194` |

Las combinaciones que admite Jarvis proceden de su [almacén de estados](../../src/jarvis_core/state.py)
y del [cierre de turnos del servicio](../../src/jarvis_core/service.py).
Antes, Python validaba los dos campos por separado y podía dar por terminado
un turno con resultado pendiente. Swift permitía que una interrupción se
presentase con resultado conocido.

| Estado del turno | Resultado admitido |
| --- | --- |
| `queued`, `running`, `waiting_approval`, `cancelling`, `cleaning` | `pending` |
| `completed` | `known` |
| `interrupted` | `unknown` |
| `failed`, `cancelled` | `known` o `unknown` |

Las pruebas de [Python](../../tests/test_product_client.py) y
[Swift](../../native/JarvisDesktop/Tests/DesktopCoreTests/RunEventReaderTests.swift)
cruzan los nueve estados con los tres resultados. Cada cliente acepta las
11 combinaciones válidas y detiene la lectura en `runs.get` para las otras
16, antes de consultar `events.poll` o entregar texto. El cliente Python
conserva el ID del turno y la incertidumbre al interrumpir la espera.

## Evidencia de aceptación

| Caso | Qué comprueba la prueba |
| --- | --- |
| [Socket firmado](../../tests/test_ipc_order.py) | Lee el esquema y la exigencia de aprobación de `workspace_write`. Repite la solicitud durante la espera y tras el cierre desde otra conexión. Verifica una llamada al proveedor, una escritura, un recibo y el archivo intacto. Rechaza el conflicto y la consulta desde otro chat. |
| [Acuse perdido](../../tests/test_ipc_order.py) | Provoca cinco fallos tras admitir el turno. Comprueba que un segundo intento se detiene antes del transporte. Otra conexión recupera la solicitud y verifica el orden, la aprobación sintética y el efecto único. Una petición demasiado grande se rechaza antes de llegar al servicio. |
| [Sesión ACP](../../tests/test_product_acp.py) | Tras un resultado incierto impide iniciar otro turno incluso con otra clave. Un rechazo por parámetros inválidos permite corregir la solicitud. |
| [Páginas sobre SQLite](../../tests/test_ipc_order.py) | Inserta 106 eventos de prueba durante la espera, fuerza páginas cortas por bytes y páginas por número de filas. Compara cada posición y tipo con el registro, desde `run_queued` hasta `run_settled`. Comprueba el límite de un evento indivisible. |
| [Cliente de producto](../../tests/test_product_client.py) y [ACP](../../tests/test_product_acp.py) | Reproduce el cierre entre lecturas, rechaza páginas ajenas o discontinuas sin entregar el prefijo y descarta IDs explícitos inválidos antes del despacho. Comprueba códigos y mensajes sin copiar datos de error del servidor. |
| [Identidad y versión](../../tests/test_ipc_order.py) | Prueba versiones de la envoltura y del cuerpo firmado, cambio de tipo del ID, repetición de contador y argumentos no válidos. Comprueba la ausencia de ejecuciones, la continuidad tras un rechazo y el cierre ante un servicio incompatible. |
| [Cliente Swift y servicio Python](../../native/JarvisDesktop/Tests/DesktopCoreTests/ConversationQueueIntegrationTests.swift) | Comprueba dos errores visibles, el reenvío de la misma solicitud y 60 fragmentos en orden a través de varias páginas. |
| [Lector Swift](../../native/JarvisDesktop/Tests/DesktopCoreTests/RunEventReaderTests.swift) y [tramas](../../native/JarvisDesktop/Tests/DesktopCoreTests/RPCFrameTests.swift) | Comprueban el cambio de conversación, la correlación de la respuesta, la versión y la distinción entre rechazo y acuse desconocido. |

Se conservan los casos de [colisión entre sesiones](../../tests/test_service.py),
[recuperación tras caída](../../tests/test_service_crash_recovery.py),
[efecto incierto](../../tests/test_service_capabilities.py) y
[paginación del catálogo de modelos](../../tests/test_codex.py).

La [CI de `8cc0a876`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52204859707)
aprobó el recorrido inicial en Ubuntu y macOS, incluidas 1.066 pruebas
Swift.
En la [primera ejecución de seguimiento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52216295654)
el simulador de desconexión cortó también la lectura de eventos al compartir
el ID de turno. La prueba corregida corta únicamente la respuesta de inicio
y exige que ese corte ocurra exactamente una vez.
La [CI de `fa63e085`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52217731454)
aprobó la recuperación del acuse en ambos sistemas. La validación de las
combinaciones de estado y resultado corresponde a la CI de la revisión posterior.

Los perfiles son temporales. La prueba
usa socket privado, SQLite y archivos reales, con inferencia y decisiones
sintéticas. La comprobación visual se limita a los mensajes de presentación
del cliente. No requiere una cuenta del dueño ni prueba los 554 métodos de
referencia. El siguiente caso es [A-05](PHASE_A_BACKLOG.md#punto-de-reanudación).
