# Cesión y reanudación de turnos

El punto 20 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
conserva el contexto de un turno cedido y vincula su continuación a la
sesión que recibió ese encargo. La cesión y la continuación tienen
recibos separados.

## Contratos observados con REA

Los lotes OC-39G y OC-39H examinan selecciones de OpenClaw en
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo se extrajo
del objeto Git fijado y se verificó contra su huella. REA retuvo la
identidad, las vistas de los módulos y las incógnitas semánticas. Los
archivos y relaciones fuera de la selección siguen abiertos.
[Registro REA](REA_COVERAGE.json)

| Lote | Alcance estático | Evidence ID padre |
| --- | --- | --- |
| OC-39G | Siete fuentes TS, 105.482 bytes, cero fallos de análisis y 1.787 incógnitas semánticas. Admisión, cierre del turno y custodia de contexto. | `ev_3eea38a10ca8824483317666e4131675bdb98e032d6070ef6071209ff498c358` |
| OC-39H | Siete fuentes TS, 100.472 bytes, cero fallos de análisis y 1.825 incógnitas semánticas. Autoridad de la continuación, transferencia de tarea y entrega. | `ev_fc563fe0e5506ccbf9d6cad62edf0bcfd42210cc4442da2cf1eb2bcd1743fec2` |
| OC-40N | Siete fuentes TS, 121.724 bytes, 12.985 nodos AST, cero fallos de análisis y 2.618 incógnitas semánticas. Identidad, entrega y cancelación del trabajo delegado. | `ev_e29972588a5b247d8b90b7fcf63d6416384ffa9b49ce166b2e3f3e753a53a396` |

La herramienta reclama una finalización pendiente de la ejecución o una
espera por mensaje de una tarea hija activa y elegible. Con resultados
asíncronos aún por observar devuelve un aplazamiento. Si falta una
obligación pendiente o una tarea elegible, el turno conserva el control.
El contexto privado y el acuse visible de espera tienen campos separados.
La reclamación de espera vuelve a verificar el dueño de la tarea y el
trabajo de fondo antes de publicar. [Herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-yield-tool.ts#L62-L155) ·
[Admisión y trabajo de fondo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/openclaw-tools.requester-yield.ts#L31-L109) ·
[Reclamación durable](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/registry/subagent-registry-run-pause.ts#L118-L220)

La cesión cierra la inyección en el turno activo y activa una señal de
entrega controlada. El runner intercepta otra llamada al modelo en ese
turno y retira del transcript los artefactos sintéticos del cierre. El
escritor de transcript ligado al destino conserva el contexto como una
entrada privada para la continuación. El registro termina la ejecución
y mantiene la tarea en espera de un sucesor admitido. [Señal del runner](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/embedded-agent-runner/run/attempt.ts#L245-L262) ·
[Corte de inferencia](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/embedded-agent-runner/run/attempt-stream.ts#L313-L323) ·
[Limpieza de artefactos](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/embedded-agent-runner/run/attempt-sessions-yield.ts#L32-L119) ·
[Escritura de contexto](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/plugin-sdk/session-transcript-runtime.ts#L139-L161)

La reanudación explícita selecciona la tarea pausada que controla el
padre admitido. Fija la sesión, su revisión de ciclo de vida, la ejecución
previa, la tarea y su generación. La adopción durable transfiere esa
misma tarea a un sucesor y conserva la obligación de entrega al padre.
Antes de enviar un resultado, el trabajador vuelve a comprobar el
destino y su revisión de ciclo de vida. [Autoridad del sucesor](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/session-subagent-resume.ts#L44-L209) ·
[Adopción y custodia](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/registry/subagent-registry-run-recovery.ts#L184-L246) ·
[Entrega al solicitante](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/announce/subagent-announce.requester-settle-wake.ts#L355-L396)

## Recorrido de Jarvis

`sessions_yield` opera entre chats directos, privados y persistentes del
mismo dueño y espacio de trabajo. Cada operación exige aprobación nueva
ligada a los argumentos exactos y al turno solicitante. La referencia de
cesión identifica el chat de origen, la ejecución y la cesión concreta.

| Modo | Efecto revisado |
| --- | --- |
| `inspect` | Obtiene la vinculación exacta del chat que podrá reanudar. |
| `yield` | Designa ese chat y conserva una selección acotada del historial local, la entrada original, el punto de continuación, las correcciones aceptadas del turno y los metadatos de efectos previos. Cierra el turno con evidencia de interrupción terminal del proveedor. |
| `yield_child` | Aprueba en el chat padre una única continuación automática con el informe de una tarea hija concreta, tras el cierre confirmado del turno y el fin correcto de la delegación. |
| `status` | Consulta la cesión exacta desde el chat designado con la autorización vigente. |
| `resume` | Consume la cesión vigente una sola vez e inicia un turno de inferencia sin herramientas en el chat que cedió. El sucesor usa un hilo nuevo con el contexto conservado. Su resultado vuelve sólo al chat designado. |

El contexto conservado se trata como datos del turno. El cierre separa
la evidencia del proveedor del recibo local y preserva la incertidumbre
si falta confirmación. La caducidad, las revisiones y la identidad de
ambos chats se comprueban antes de admitir la continuación.

## Continuación automática del padre

OC-40N delimita la [identidad de las tareas](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/registry/subagent-requester-settle-identity.ts#L116-L151)
y el [despertar tras la entrega de resultados](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/announce/subagent-announce.requester-settle-wake.ts#L81-L135).
La revisión de la referencia es estática. Jarvis limita esta vía al
servicio en curso y a la delegación en segundo plano que inició el
propio turno. El dueño aprueba por separado la delegación, la consulta
de identidad y la continuación automática.

1. `agents_wait` con plazo cero devuelve el identificador de la delegación
   y las tareas. El modelo usa `inspect` con el identificador y el título
   de la conversación hija para obtener su vínculo exacto.
2. La revisión `yield_child` fija ese vínculo, `goal_id`, `child_run_id`,
   el punto de continuación y un plazo de 30 a 1.800 segundos.
   Antes de mostrar la tarjeta, Jarvis registra la versión de los permisos
   del hijo y la generación de la cuenta del proveedor. Si se revocan
   mientras el dueño decide o antes de ejecutar lo aprobado, descarta la cesión.
   SQLite contrasta los enlaces de creación en el turno original y el
   coordinador de fondo con la relación de parentesco.
3. Cualquiera de los dos cierres puede llegar primero. Tras ambos cierres
   confirmados, Jarvis comprueba de nuevo el dueño, las revisiones,
   los permisos, el contexto, la cuenta y el plazo. Si hay varias tareas,
   espera a que todas finalicen bien. Sólo incorpora el informe elegido
   como dato sin verificar, con hasta 2.048 bytes y la huella de la respuesta.
4. La operación se consume en SQLite antes del despacho. El sucesor usa
   un hilo nuevo en el chat padre, sin herramientas, con un máximo de
   30 segundos dentro del plazo restante. Si Codex comunica una revocación
   entre el consumo y el despacho, volver a conectar la cuenta no recupera
   la autorización ni inicia el sucesor. Otra conversación no puede
   sustituir la entrega por una llamada manual a `resume`.

Cancelar la delegación, retirar permisos, cambiar el contexto, perder la
confirmación de cierre o reiniciar el servicio impide la entrega pendiente.
El servicio conserva el recibo original y no reintenta un despacho dudoso.
La suspensión del mismo turno remoto depende de soporte del proveedor.
Los [casos de integración](../../tests/test_session_yield_child.py) usan
IPC firmado y un proveedor sintético. La [prueba con Codex](PHASE_A_A20_NATIVE.md#cesión-y-cancelación)
verificó la cesión al hijo, un único sucesor con contexto y el caso
cancelado sin archivo ni continuación. La prueba anterior de noviembre
corresponde a la continuación explícita entre chats.

La [prueba de la tarjeta pendiente](qa/a20-a45-20261226.json) conserva
la solicitud de escritura del hijo hasta que se confirma el cierre del
padre. En el caso aprobado se cotejaron el archivo, el sucesor y su
contexto sin herramientas. Al cancelar el objetivo, la tarjeta anterior
dejó de ser válida y se verificó la ausencia de archivo y sucesor.
Estos casos usan el proveedor sintético.

## Cualificación de la cesión entre chats

El caso de `03b8ccf631d72fb370180e644d4154be7f41fb44` usa el
servicio real de Jarvis, IPC firmado y SQLite con un proveedor sintético.
El chat A cede el turno, el chat B queda autorizado para reanudar y
el chat C intenta usar la misma referencia.
[CI remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43025377784) ·
[Caso de integración](../../tests/test_session_yield_service.py)

| Comprobación | Resultado observado |
| --- | --- |
| Cierre confirmado | Mientras faltaba la confirmación del proveedor, el turno de A seguía en curso, el estado de la cesión era `closing` y la reanudación se rechazó. Al confirmar el cierre, el turno terminó sin respuesta final y su recibo asentó la cesión exacta, la limpieza y la identidad de B. |
| Contexto y destino | Tras reabrir el mismo perfil físico, B conservó la autorización. El sucesor se abrió en A, en un hilo nuevo y sin herramientas. Recibió el historial conservado, la entrada original y el punto de continuación. El historial de B y C quedó fuera de ese contexto. |
| Otro chat | El intento aprobado desde C recibió `session_yield_link_unavailable` antes de despachar. B todavía pudo consultar la cesión en estado `ready`. |
| Reanudación única | La segunda reapertura conservó un solo registro de consumo ligado a la ejecución de B y al sucesor de A. B recuperó la respuesta del sucesor exacto. El recibo durable conservó su huella y omitió el texto. Una nueva aprobación de la misma cesión recibió `session_yield_not_ready` sin iniciar otro turno. |

El focal local pasó 33 casos, con un pico de 4.493.312 bytes y limpieza
confirmada. Incluyó el cliente Codex de Jarvis contra un servidor de
protocolo sintético que comprueba la interrupción terminal exacta, el
acuse sin cierre y la identidad del turno.
[Prueba de protocolo](../../tests/test_yield_runtime.py) ·
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
