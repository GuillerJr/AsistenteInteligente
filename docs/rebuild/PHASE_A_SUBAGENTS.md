# Control y delegación recursiva de subagentes

El punto 22 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
estudia el control de subagentes por su coordinador y la delegación
recursiva local. La selección de un trabajador remoto requiere otra
decisión de alcance.

## Contratos observados con REA

Los lotes OC-39K y OC-39L examinan OpenClaw en la revisión
`1e3ff306abaff29f03e7668d53b01c07f10294ac`, árbol
`197c70097790e30087bbef323b0f2cc5148ab9b7`. Cada selección se extrajo
de los objetos de Git fijados. El registro conserva la identidad de la
partición, las huellas y blobs de las fuentes y las vistas retenidas de
módulos. La cobertura es estática. Quedan abiertas las dependencias
fuera de la selección y el comportamiento en ejecución.
[Registro REA](REA_COVERAGE.json)

| Lote | Alcance estático | Evidence ID padre |
| --- | --- | --- |
| OC-39K | Siete fuentes TS, 131.878 bytes, cero fallos de análisis y 2.766 incógnitas semánticas. Lista, espera, cancelación y dirección de un intento activo. | `ev_3430824c517dd29aacdabfa3b6b5a211d64b6fc10559cf126be670ea8d4632dd` |
| OC-39L | Siete fuentes TS, 85.627 bytes, cero fallos de análisis y 1.586 incógnitas semánticas. Profundidad, propiedad, admisión y arranque local. | `ev_9a790dceae1fc10c2096f1c9e64498efed13bb04293ef5faef5950e163ec05ad` |

La herramienta `subagents` de esta revisión declara `list`, `wait` y
`cancel`. La lista obtiene los registros del controlador y proyecta
activos y recientes. La identidad del controlador combina sesión y
agente. La espera filtra los IDs solicitados dentro del ámbito legible,
observa el estado de las ejecuciones y termina por plazo o entrada
pendiente sin cancelar el trabajo ni consumir su entrega.
[Ámbito del controlador](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/registry/subagent-control-scope.ts#L132-L171) ·
[Espera y lista](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/subagents-tool.ts#L245-L405)

La cancelación recorre el linaje por aristas bajo el control de cada
sesión y distingue entre ejecuciones legibles y controlables. Fija la
sesión hija, agente, ejecución, tarea, generación y dueño esperado.
Comprueba de nuevo la identidad y la generación al admitir el efecto.
La interrupción conserva el ámbito descendiente capturado y coordina
el corte de ramas sin extender la selección a otras ejecuciones.
[Admisión de cancelación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/subagents-tool.ts#L408-L453) ·
[Interrupción del árbol](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/registry/subagent-control-kill.ts#L263-L441)

La guía del intento activo se despacha desde `sessions_send` en modo
`steer`. Selecciona el intento vivo de la sesión de destino, comprueba
la identidad esperada y conserva las comprobaciones del origen y del
destino durante la entrega. El control de sesión conserva por separado
la preparación, el envío y la resolución de un acuse incierto.
[Despacho de guía](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-send-tool.delivery.ts#L198-L329) ·
[Custodia del intento](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/sessions/session-controller.steer.ts#L48-L204)

`sessions_spawn` conserva la profundidad y el origen del hijo. Para
recuperar la profundidad, prefiere el valor guardado y sigue `spawnedBy`
con detección de ciclos cuando hace falta. El dueño del control y el
destinatario de la terminación se resuelven por separado. La admisión
suma reservas pendientes e hijos activos bajo un límite por controlador
y comprueba la profundidad antes de admitir otro hijo. El arranque
conserva comprobaciones de autoridad y custodia durante la preparación,
la aceptación y la limpieza de una sesión provisional.
[Profundidad y linaje](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/spawn/subagent-depth-policy.ts#L20-L68) ·
[Dueño y entrega](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/spawn/subagent-spawn-ownership.ts#L8-L33) ·
[Reserva de admisión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/child-admission.ts#L43-L110) ·
[Arranque y limpieza](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/subagents/spawn/subagent-spawn.ts#L131-L274)

## Contrato local de Jarvis

`subagents` permite actuar sobre el objetivo exacto de un chat privado
durable del dueño. Cada llamada requiere una aprobación firmada nueva
que fija la sesión de origen, la ejecución, el objetivo y los argumentos.
El ámbito se limita a los hijos directos del objetivo. La ejecución
vuelve a comprobar el vínculo antes del efecto.

| Operación | Efecto revisado |
| --- | --- |
| `list` | Consulta IDs, estado y otros metadatos de los hijos directos. Si hay un turno activo, devuelve su huella para seleccionarlo. |
| `wait` | Observa un hijo exacto durante un máximo de 25 segundos. El plazo de observación es independiente del plazo del hijo y deja el trabajo en curso. |
| `steer` | Añade la instrucción revisada al turno activo cuya huella coincide. La escritura hacia Codex vuelve a comprobar ese turno y la autoridad. Un acuse incierto queda registrado sin repetición automática. |
| `stop` | Solicita la cancelación de un hijo exacto y de los descendientes que dependen de él. El recibo separa la solicitud de la liquidación confirmada. |

`agents_delegate` puede admitir una segunda generación local de forma
síncrona. Cada hijo puede iniciar como máximo un objetivo anidado, sujeto
al presupuesto de pasos y al plazo del padre. El linaje conserva las
identidades del chat, la ejecución y el objetivo, con carriles de
ejecución separados por nivel. Se conserva la revisión del dueño antes
de la delegación anidada y antes de las operaciones que soliciten
aprobación en un nieto. El panel de delegación del chat raíz consulta
esas solicitudes por sesión y ejecución, y comprueba que el vínculo siga
vigente antes de decidir. Un objetivo raíz en segundo plano puede
tener hijos que deleguen de forma síncrona. Cada objetivo anidado
espera sus propios recibos. Quedan abiertos los trabajadores remotos
y la comprobación con Codex real.
