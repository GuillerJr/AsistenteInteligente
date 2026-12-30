# Automatización propia de Jarvis

Estado del incremento: **qualified_selected_increment**. Los ocho recorridos
nativos iniciales y el posterior del bundle d474, diagnóstico y cierre están
verificados. El producto de ese bundle es idéntico al de 1481983, cuya
[CI exacta 40877800263](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/40877800263) aprobó Ubuntu/macOS, Swift, bundle, paquetes y smoke.
El [registro](PHASE_A_AUTOMATION_QUALIFICATION.json) y el
[cierre](PHASE_A_AUTOMATION_CLOSEOUT.md) conservan identidades, resultados y
fallos históricos. No quedan pendientes dentro de este incremento elegido.
La fase A global permanece abierta y B no ha comenzado.

Alcance elegido: app macOS Apple Silicon, servicio local y Codex con ChatGPT.
La implementación es propia. OpenClaw se estudió sin ejecutarlo mediante los
lotes REA OC-25A/B/C, conservando commit, hashes e incógnitas. Las dependencias
no seleccionadas y las plataformas aplazadas no se presentan como verificadas.

## Capacidades conectadas

| Parte | Comportamiento |
| --- | --- |
| Calendario | Una vez, intervalo, diario, cron de cinco campos y evento explícito; zona IANA, listas/rangos/pasos y nombres de meses/días. Se omiten huecos DST y se elige la primera repetición de un minuto ambiguo. Las ausencias se agrupan, sin ráfaga de trabajo atrasado. |
| Heartbeat | Intervalo con ventana activa opcional, también nocturna. Los resultados quedan en conversaciones y recibos; no se abre un canal ni se envía una notificación por defecto. |
| Wake | Identidad de evento durable, revisión exacta y motor activo. Repetir el mismo evento devuelve la misma ocurrencia; un cambio incompatible se rechaza. |
| Control | Activar, detener, suspender/reanudar el programador y cancelar una ocurrencia. Suspender cancela trabajo en vuelo y conserva incertidumbre si no se acredita el efecto. |
| Hooks | Reglas declarativas deshabilitadas al crear. Eventos manuales, terminación de conversación, terminación de tarea y webhook; destino agente/workspace fijado. El contenido externo es un dato, no instrucciones ni permiso. |
| Flujos | Hasta 16 pasos, checkpoint conocido, pausa explícita, reanudación CAS y recibo por paso. Denegación, caducidad, cancelación, reinicio o efecto incierto no repiten automáticamente el paso. |
| Webhook | Una entrada exacta por activación, sólo 127.0.0.1 y puerto efímero. HMAC SHA-256 sobre timestamp, nonce y cuerpo; plazo, límite de cuerpo, concurrencia, idempotencia durable y rechazo de firma/nonce discordantes. Secreto sólo en RAM y cierre de conexiones bajo custodia. |
| Nativo | Programador y panel de eventos con revisiones, historial paginado, estados, recibos, siguiente página y controles de revocación. Respuestas antiguas no cambian otro perfil o revisión. |
| Conservación | Scheduler SQLite v2 con migración transaccional v1; respaldo/diagnóstico/restauración reconocen wake y automation.json. Restaurar deshabilita hooks e interrumpe checkpoints activos; no abre motores, cuenta ni puerto. |

## Autoridad y ciclo de vida

El dueño revisa la configuración antes de activar cada motor. La conexión del
cliente que lo activa queda ligada al trabajo y se comprueba de nuevo antes del
efecto. Un webhook no concede autorización. Cada herramienta conserva la misma
autoridad de operación, sesión, ejecución y argumentos usada por un chat manual.
Las aprobaciones delegadas del dueño sólo se realizan en perfiles sintéticos.

Revocar un hook o cambiar su revisión invalida trabajo anterior. Una pausa durante
un efecto no se convierte en un checkpoint conocido. El siguiente paso espera la
limpieza; si el cierre no termina, se retienen propietario, descriptor y estado.
Los eventos producidos por los propios flujos no crean un bucle de hooks.

Los motores y el webhook requieren activación explícita después de arrancar.
No se instala un daemon, no se despierta físicamente el Mac y no se publica un
puerto de Internet. La suspensión del sistema se trata al volver a observar el
reloj: un único vencimiento agrupado, sin ejecución duplicada. Wake significa
despertar el motor de trabajo que ya está abierto.

## Protocolo de entrada

`POST /hooks/<hook_id>` con objeto JSON como cuerpo. Cabeceras:
`X-Jarvis-Timestamp` (segundos Unix), `X-Jarvis-Nonce` (identidad de evento) y
`X-Jarvis-Signature` (hexadecimal de HMAC SHA-256). Los bytes firmados son
`timestamp + "." + nonce + "." + cuerpo_original`. El secreto tiene 32–64 bytes
ASCII imprimibles, no se devuelve por RPC, no aparece en listados ni se conserva
en respaldo. La entrada local no sustituye un relay HTTPS autenticado remoto.

## Continuaciones y rearme desde el chat

REA OC-38B analizó seis fuentes TypeScript del commit fijado
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Las fuentes distinguen un
turno único en la conversación de origen y una propuesta de `next_check`
ligada a la ocurrencia activa. La propuesta se aplica tras un resultado
satisfactorio si esa ocurrencia conserva la revisión. El grafo estático
conserva dependencias sin resolver y el runtime de la referencia queda
fuera de la prueba. [Fuentes y huellas REA](REA_COVERAGE.json)

Jarvis ofrece `automations` en un turno del dueño firmado, dentro de su chat
privado persistente y con el programador activo bajo su identidad. El dueño
revisa el título, el prompt y la demora de `schedule_continuation`, entre
dos segundos y siete días. La tarea conserva el chat, agente y carpeta
de origen. El planificador espera el cierre conocido de un turno que ya
ocupa ese chat y vuelve a comprobar el destino antes de inferir. Pausar
o quitar la continuación mientras espera libera el planificador y conserva
el turno anterior. Otro cliente no
puede ver la definición, modificarla ni consumir su vencimiento. Los
recibos de ocurrencia conservan el resultado y usan etiquetas genéricas
para evitar duplicar el prompt privado fuera de la definición y el chat.

Durante una ocurrencia, `next_check` puede proponer otra demora para la
misma tarea y su revisión exacta. Requiere una aprobación nueva. Tras un
cierre satisfactorio con limpieza confirmada, SQLite registra el recibo
y el siguiente vencimiento en la misma transacción. El historial anterior
se conserva y el nuevo turno recibe otra identidad. Denegar, cancelar,
revocar, interrumpir o cambiar la revisión impide el rearme. Los permisos
recordados del chat quedan fuera de las decisiones del turno automático.

El panel permite administrar estas continuaciones. Un reinicio mantiene
pendientes los vencimientos durables hasta reactivar el programador. Una
restauración conserva el destino y deja la tarea desactivada y sin un
vencimiento pendiente. El rearme desde el agente cubre la continuación
única activa. Las tareas generales siguen bajo el control del panel.

### Cualificación con Codex real por IPC firmado

El 16 de noviembre de 2026, Codex oficial 0.163.0 con ChatGPT programó
una continuación en un chat sintético de macOS. Jarvis validó el
destino con la sesión firmada y creó la tarea tras recibir la aprobación
de una sola operación. La primera ejecución comenzó al vencer los
15 segundos, en el chat de origen y con el prompt guardado.

Dentro de esa ejecución, Codex propuso `next_check` sobre la revisión 1
de la misma tarea. El programador mantuvo consumido el primer vencimiento
mientras esperaba la nueva aprobación. Tras un cierre con resultado
conocido y limpieza confirmada, Jarvis conservó el primer recibo y guardó
la revisión 2 con otro vencimiento a los 20 segundos. Ambas operaciones
rechazaron una huella de revisión incorrecta, el permiso permanente y
la repetición de la aprobación.

Se reabrió el servicio con el programador detenido. SQLite y el IPC
firmado devolvieron el mismo trabajo, vencimiento y recibo anterior.
El segundo plazo venció mientras el programador seguía detenido. Al
activarlo con la configuración revisada, Jarvis ejecutó una sola
ocurrencia nueva en el chat de origen. Reactivar el programador otra
vez y reiniciar el servicio de nuevo conservaron la tarea consumida
sin otro vencimiento, las dos ocurrencias y los tres recibos de Codex.

El recorrido usó el servicio real y datos sintéticos, con un pico
de 33 MiB en el volumen temporal, retirado tras comprobar el cierre.
En el primer intento, el arnés confundió la huella física de la carpeta
con su ID registral. Se corrigió la comparación y se repitió la prueba
en un estado sintético limpio. A-46 y A-47 conservan el alcance parcial
de sus familias en la matriz. Este recorrido acredita la continuación
y el rearme del programador de A-46.
[Evidencia](qa/automations-codex-ipc-20261116.json)
· [CI de la revisión cualificada](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43885667299)

## Verificación

Las pruebas Python/Swift cubren calendario/DST, coalescencia, migración, wake,
CAS, duplicados, autorización, cancelación, checkpoint, firma y replay HTTP,
revocación, cierre incierto y restauración desarmada. Incluyen RPC/SQLite/archivos
y sockets reales con proveedores y decisiones sintéticos, separados de la
cualificación nativa y de inferencia real.

Las suites completas, compilación Swift, wheel/sdist y smoke se ejecutan en CI
remota. El registro de aceptación conserva el commit exacto y los resultados;
compilar o pasar un fixture no acredita por sí solo el bloque completo.

## Límites explícitos

Cron admite cinco campos; no ejecuta expresiones, shell, jitter ni código externo.
Los hooks son declarativos propios, no módulos ejecutables de otro producto.
Se conservan cuotas de tareas, eventos, documento, payload y transporte; alcanzar
una cuota falla de forma visible, sin borrar historia ni repetir efectos. Los
históricos se paginan para respetar el límite de IPC.

Este incremento no implementa cuentas nuevas, publicación remota, notificaciones
push, iPhone o una distribución autocontenida. Esas capacidades siguen en sus
bloques. La fase B no comienza por terminar este incremento.

## Gestión de tareas privadas desde el chat

El 12 de diciembre de 2026 se contrastaron en REA las seis fuentes del
lote [OC-40B](REA_COVERAGE.json) en OpenClaw `1e3ff306`. El despacho en
`cron-tool.ts` separa estado, listado e historial de los cambios. La
selección de `cron-job-access.ts` restringe la visibilidad y vuelve a
comprobar la identidad. Se revisaron también escritura, listado propio,
errores de revisión e historial. La partición produjo 6 763 nodos AST,
261 hallazgos y 1 265 incógnitas semánticas. La referencia sigue sin
ejecutar. El registro conserva las huellas y los identificadores de evidencia.

Con el programador activado, un turno manual del dueño puede pedir
`status`, `list`, `get` y `runs` para las tareas del chat privado.
La lista omite las instrucciones y el historial conserva los identificadores
de los recibos. La tarea de otro chat da el mismo error que una inexistente.
Los cambios requieren siempre una aprobación. Las operaciones sobre una
tarea existente requieren su identificador, revisión y título exactos.

- `add` y `update` admiten una sola ejecución, intervalo desde 60 segundos,
  hora local diaria o cron de cinco campos con zona horaria. El permiso de
  recurrencia queda explícito en la definición. La edición no cambia de un
  tipo de permiso a otro ni modifica una tarea en ejecución.
- `pause`, `resume` y `remove` controlan el ciclo. Para reactivar o ejecutar
  ahora se revisa además el texto exacto. `run` consume la ejecución única
  o crea una ocurrencia extra de una tarea periódica sin mover su calendario.
- La tarea periódica no puede rearmarse ni administrar el calendario.
  Un fallo, una cancelación o un cierre incierto pausa su revisión activa.
  Recuperar un respaldo conserva la definición y desactiva sus vencimientos.
  UTC se resuelve incluso cuando el entorno restringe la base de zonas. Las
  demás zonas tienen que estar disponibles en el sistema.

Pruebas en `test_model_automations.py`, `test_scheduler.py`,
`test_recovery_sqlite.py`, `ManagementModelsTests` y
`ScheduleActionReviewTests`. El recorrido anterior con Codex acredita sólo
la continuación única y su rearme. La [prueba del 26 de diciembre](#recibos-y-reanudación-después-del-reinicio)
amplía esa comprobación a tareas periódicas y ejecuciones anticipadas.

## Secuencias de pasos en el chat privado

El lote [REA OC-40L](REA_COVERAGE.json) examinó seis fuentes inertes de
OpenClaw `1e3ff306`. La extensión Lobster distingue ejecución, decisión
sobre un punto de control, reanudación y cancelación. El índice de sesiones
y las pruebas de cron acotan el destino de las automatizaciones. La selección
registró 4.617 nodos AST, 116 hallazgos y 869 incógnitas semánticas. No
demuestra que el núcleo de OpenClaw integre ambos contratos en una sola
herramienta. Jarvis usa su propio motor de pasos y no ejecuta Lobster.

El programador habilita `automations` para el dueño en su chat privado
persistente. Para iniciar o reanudar una secuencia, el mismo dueño tiene
que activar también el motor de eventos. Se conserva la carpeta del chat,
la generación de seguridad y la revisión del agente. El sistema comprueba
estos datos antes de cada paso y de las acciones que solicite.

- `flow_create` recibe título, estado inicial y de 2 a 16 pasos con
  `prompt` y `pause_after`. Los textos suman hasta 8.000 bytes UTF-8.
  El último paso termina la secuencia. Con `enabled=false` se guarda
  en pausa. La secuencia caduca 24 horas después de su creación.
- `flow_list` pagina resúmenes de este chat. `flow_get` añade los pasos y
  recibos. Un flujo de otro chat o de un hook da la misma respuesta que un
  identificador inexistente. El listado general de hooks excluye estas
  secuencias y sus controles no pueden reanudarlas.
- Cada cambio exige una nueva aprobación. `flow_pause`, `flow_cancel`,
  `flow_update` y `flow_resume` fijan el identificador, título y revisión.
  Para editar una secuencia pausada se revisa el plan completo. El prefijo
  ya ejecutado queda fijo y la secuencia sigue en pausa. Para reanudar se
  exigen los pasos exactos y se comienza por el primero pendiente.
- Antes de despachar un paso se comprueba que el alta o la reanudación
  tenga un recibo confirmado del chat, turno y operación exactos. Si el
  ejecutor estaba ocupado y se canceló el turno de origen, la cola no
  despacha ese paso. La tarjeta nativa muestra cuándo la decisión vale
  solo para esa acción y oculta la opción de recordarla.
- Cada paso usa el chat original y espera el cierre de la ejecución
  anterior. No puede administrar la secuencia ni reutilizar permisos
  recordados. Una denegación o efecto incierto impide avanzar. Interrumpir
  un paso en curso conserva la incertidumbre. Tras reiniciar el motor,
  el trabajo en cola queda en pausa y el paso interrumpido no se repite.
  Una restauración conserva el historial y desactiva el trabajo pendiente.

Se añadieron [pruebas de IPC y persistencia](../../tests/test_model_automation_flows.py)
y pruebas nativas de la revisión en `ScheduleActionReviewTests`. La [revisión en macOS](PHASE_A_SCREEN.md#cuatro-paneles-y-teclado-en-macos)
comprobó con Codex real el rechazo de una tarea y la creación de un flujo en
pausa mediante Tab y Espacio.

### Recibos y reanudación después del reinicio

El [ensayo del 26 de diciembre](qa/paso-2-20261226.json) usó dos chats,
el servicio de Jarvis en macOS y un proveedor sintético. La consulta
desde el otro chat dio una lista vacía y rechazó la lectura por ID.
Tras sustituir el segundo paso en pausa y reabrir el perfil, seguían
intactos el cursor y el recibo del primero. Una orden obsoleta y otra
denegada dejaron el flujo en pausa. Con una decisión nueva se ejecutó
solo el paso pendiente. El final bloqueó otra reanudación.

La tarea periódica pasó de 30 a 60 días sin dispararse. Se rechazó una
retirada con revisión antigua. Una tarea distinta de una sola ejecución
adelantó su turno con aprobación y consumió la fecha prevista.

En el [perfil conectado a Codex](qa/paso-2-codex-20261226.json), la
secuencia en pausa conservó el cursor y el recibo del primer paso al
reiniciar el servicio y el proveedor. El intento de editar el primer
paso, la revisión obsoleta y la reanudación denegada conservaron
su resultado. La reanudación aprobada ejecutó solo el segundo paso editado.
Se recuperaron ambos marcadores y se rechazó otra reanudación. En otro
chat, la lista estaba vacía y se rechazó la lectura directa. Se verificó
también la cancelación de una secuencia antes de ejecutar ningún paso.

La tarea periódica de prueba pasó de 30 a 60 días y se retiró sin generar
ocurrencias. Se comprobaron las fechas registradas sin esperar esos plazos.
Para la tarea única se denegó el primer adelanto. La autorización siguiente
produjo una ejecución ligada al chat de origen y consumió el vencimiento.
El historial y el marcador del turno lo confirmaron. Se bloqueó la repetición.

El servicio conserva el tamaño y el SHA-256 del resultado íntegro. El
recibo incluye un resumen JSON de hasta 4.096 bytes con las identidades,
revisiones, estados y paginación. Omite títulos e instrucciones incluso
si cabían en los antiguos 512 bytes. Las [pruebas de regresión](../../tests/test_automation_receipts.py)
comparan el evento, el recibo y la respuesta del proveedor de prueba.
