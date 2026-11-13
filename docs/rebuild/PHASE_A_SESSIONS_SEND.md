# Envío y resultado entre sesiones

El punto 19 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
amplía el envío local entre conversaciones. Jarvis liga cada operación al
turno solicitante y a la ejecución de destino. La bandeja local de
`agent_message_send` conserva su propio contrato.

## Contratos observados con REA

Los lotes OC-39E y OC-39F analizan selecciones de OpenClaw en
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Se verificaron los bytes contra
los objetos Git y se conservaron huellas, vistas de los archivos y los
Evidence IDs. Las relaciones con imports no seleccionados siguen abiertas.
[Registro REA](REA_COVERAGE.json)

| Lote | Alcance estático | Evidence ID padre |
| --- | --- | --- |
| OC-39E | Siete fuentes TS, 83.083 bytes, cero fallos de análisis y 1.522 incógnitas semánticas. Selección de modo, resolución del destino, admisión y guía. | `ev_05c38e3feeecfef5899af4b9cef991a67349877666502ad68747617e88beb87a` |
| OC-39F | Siete fuentes TS, 90.125 bytes, cero fallos de análisis y 1.941 incógnitas semánticas. Custodia de la comunicación, reanudación, espera y correlación del resultado. | `ev_0c73bf418e718c36e60afef16c6131d9ac6a34157bb8264673751d7d30221291` |

`sessions_send` resuelve el destino y contrasta su visibilidad, identidad
y permisos entre agentes. El origen también conserva su identidad de
sesión. El mensaje se marca como entrada entre sesiones. La selección de
modo distingue la notificación, el turno siguiente, la guía del turno
activo y la reanudación. [Resolución y admisión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-send-tool.ts#L350-L466) ·
[Modos y plazos](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-send-tool.input.ts#L34-L62)

El despacho de `followup` separa el resultado de la aceptación inicial.
Una aceptación confirmada por su custodio se reconcilia con su
identificador original aunque se pierda el acuse del transporte. La
espera utiliza el `runId` admitido. La guía devuelve el acuse del turno
activo porque el texto final de ese turno carece de una identidad
independiente ligada a la entrada añadida. [Despacho y custodia](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-send-followup.ts#L27-L74) ·
[Guía con autoridad vigente](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-send-tool.steering.ts#L15-L61) ·
[Espera y resultado](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-send-reply-flow.ts#L364-L454)

El modo `resume` captura al padre admitido y prepara un sucesor para la
tarea pausada exacta de una sesión hija vigente. Devuelve la admisión del
sucesor y deja la entrega del resultado al dueño de la tarea en el
registro. La prueba fuente del gateway describe el despertar del padre
original tras el cierre del lote. REA leyó esa prueba como fuente inerte.
[Reanudación desde la herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-send-resume.ts#L20-L109) ·
[Prueba fuente del gateway](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/sessions.send-yield-resume.test.ts#L109)

## Recorrido de Jarvis

El agente usa `sessions_send` desde una conversación local, privada y
durable. El destino pertenece al mismo dueño de acceso y espacio de
trabajo. Cada llamada requiere aprobación nueva. La revisión fija la
identidad y el título de la sesión, la revisión de coordinación, la
generación de seguridad, la revisión del agente y, cuando corresponde,
el identificador de la ejecución.

| Modo | Efecto revisado |
| --- | --- |
| `inspect` | Consulta metadatos del destino admitido y de su ejecución para preparar una revisión exacta. |
| `followup` | Inicia un turno de inferencia sin herramientas con el texto aprobado y vincula el resultado de esa ejecución. |
| `steer` | Entrega el texto a la ejecución directa y activa seleccionada. El acuse de guía y el resultado de la ejecución conservan identidades distintas. |
| `resume` | Inicia un sucesor de inferencia sin herramientas para el último envío vinculado y cerrado con resultado conocido. Reclama su predecesor una sola vez y conserva el contexto del destino. |
| `status` | Consulta el estado del envío vinculado al origen. Con ambos ámbitos vigentes puede recuperar la respuesta de la ejecución exacta. |

El registro durable conserva la intención, el destino y la huella del
texto. Los acuses distinguen la admisión, el plazo y la incertidumbre.
La espera se limita a 30 segundos por operación y puede cancelar un
turno iniciado por el envío. Una guía a un turno preexistente conserva
el control del dueño sobre ese turno y exige revisión nueva para las
herramientas que necesiten confirmación. La incertidumbre conserva la
identidad de la operación y evita otro despacho. La respuesta del
destino es texto del modelo. El recibo durable conserva la correlación
y omite ese texto.

La reanudación de este incremento usa un sucesor de un envío ya cerrado.
La cesión de un turno activo tiene su propio contrato en
[`sessions_yield`](PHASE_A_SESSIONS_YIELD.md). La comprobación con Codex real
está registrada en [la cualificación nativa de A-20](PHASE_A_A20_NATIVE.md).
Quedan abiertos la pausa del mismo turno en el proveedor, los trabajadores
y los destinos externos.

## Cualificación entre dos chats de prueba

El caso de `68665850fb147424c708c31a3ebcad9d7c1b4ca1` usa el
servicio real de Jarvis, IPC firmado y SQLite con un proveedor sintético.
Dos chats privados persistentes, A y B, reciben marcadores distintos.
Cada operación pasa por la aprobación exacta del chat de origen.
[CI remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42936970198) ·
[Caso de integración](../../tests/test_session_send_service.py)

| Comprobación | Resultado observado |
| --- | --- |
| Guía | Con un turno directo de B todavía activo, A entregó la guía al hilo y turno exactos del proveedor. El acuse confirmó la aceptación mientras B seguía ejecutándose. La respuesta posterior quedó atribuida al turno de B. |
| Inicio | A inició un turno en B mediante `followup`. El envío identificó la ejecución de B y recuperó su respuesta. El turno recibió el historial de B y un catálogo vacío de herramientas. |
| Reanudación única | `resume` creó un sucesor con otro identificador en el mismo hilo del envío vinculado y registró una sola vez el consumo del predecesor exacto. Un segundo intento aprobado, tras reabrir el perfil, devolvió `session_send_predecessor_unavailable` con efecto conocido. B conservó tres ejecuciones. |
| Correlación durable | Al abrir una nueva instancia del servicio sobre el mismo perfil físico, `status` en A recuperó cada respuesta mediante su par `source_run_id` y `send_id`. Los tres recibos conservaron sus identificadores y la huella SHA-256 del resultado completo. Su vista durable omitió la respuesta. B no pudo consultar el enlace de A. |

El focal local pasó 39 casos, con un pico de 4.845.568 bytes y limpieza
confirmada. [Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
