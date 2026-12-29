# A-12 · Síntesis y límite de contexto de Codex

[Estado de entrega](OPENCLAW_BASELINE_PARITY.md#a-11-a-a-20) · [Mediciones sin contenido de cuenta](qa/a12-codex-20261229.json)

## Qué se contrastó con REA

La partición OC-49 de [REA_COVERAGE.json](REA_COVERAGE.json) fija 12 archivos de
OpenClaw en `1e3ff306abaff29f03e7668d53b01c07f10294ac`. REA leyó 103.299 bytes,
recorrió 11.224 nodos, registró 254 hallazgos y 2.246 incógnitas semánticas.
Los 12 archivos se analizaron sin errores de sintaxis. La referencia se examinó
por lectura estática. Jarvis usa su propia implementación.

| Pregunta | Referencia bajo `src/agents/` | Comprobación en Jarvis |
| --- | --- | --- |
| ¿Qué ventana está disponible? | `context-window-guard.ts`, líneas 27–80 y 140–152. Se resuelve el tamaño efectivo y se distingue el aviso del bloqueo. | El último evento de uso válido del turno aporta `modelContextWindow` y `last.totalTokens`. El total acumulado sirve para la contabilidad. |
| ¿Qué coste queda pendiente? | `sessions/compaction/request-budget.ts` separa entrada, cola y reserva. | Al continuar un hilo, Jarvis suma a la ocupación anterior una cota conservadora en bytes para el texto pendiente y reserva 4.096 tokens. Si Codex comunica `contextCompaction`, descarta la ocupación anterior hasta la próxima muestra válida. |
| ¿Qué ocurre con un desbordamiento? | `embedded-agent-runner/run/overflow-context-recovery.ts`, líneas 47–54 y 124–173. La entrada pendiente puede seguir siendo excesiva después de compactar. | Un fallo terminal `contextWindowExceeded` se clasifica como `codex_context_window_exceeded`. Los avisos de reintento del cliente se esperan hasta el desenlace. Jarvis no vuelve a despachar la petición. |
| ¿Qué pasa con los efectos anteriores? | `agent-hooks/compaction-safeguard-tool-failures.ts`, líneas 35–97, y `embedded-agent-runner/post-compaction-loop-guard.ts`. | La síntesis es texto histórico sin autoridad. Las referencias a recibos y operaciones se conservan por separado, incluso si el resultado es incierto. |

## Criterios y evidencia

La [prueba previa por IPC](qa/fase-a-codex-20261226.json) ya cubría cancelación,
descarte, cambio de huella, aplicación y recuperación. La comprobación adicional
separa tres medidas. Un mensaje de 32.001 bytes rebasa el máximo de entrada de
Jarvis. La ocupación que anuncia Codex corresponde a un modelo e hilo concretos.
Para acreditar un desbordamiento del proveedor hace falta el error terminal del
cliente oficial. Ni el número de caracteres ni un error local lo demuestran.

## Ventana de Jarvis con la cuenta de prueba

El 29 de diciembre de 2026 UTC se abrió la app de QA firmada en la
[CI de `45061f7d`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52405785094)
con el servicio de `aea50f5c`, en un perfil aislado. El ZIP del artefacto
`18097007907`, sus cuatro archivos internos y la firma de desarrollo se
verificaron antes de ejecutar el bundle. En ese corte, la única diferencia
de código nativo con la app de CI era el nuevo texto del error por
desbordamiento. La revisión de la síntesis aún no había cambiado.

1. El cliente oficial 0.163.0 completó tres turnos de preparación por IPC.
   Seis mensajes contenían `INICIO 7219`, un tramo de 13.702 bytes con
   `ORQUIDEA 9264` y una solicitud de escritura. Se autorizó exclusivamente
   `workspace_write` para crear `a12.txt` con `A12 VERDE`. Hubo un recibo
   de escritura verificado.
2. En **Gestionar → Contexto y ramas** se añadió la decisión `AZUL 3491`
   con la referencia a `a12.txt`. La primera confirmación permitió sintetizar
   dos mensajes en un hilo temporal sin herramientas. La ventana todavía
   mostraba la revisión 6. REA leyó la propuesta visible y el aviso
   **Texto de Codex · No fiable**. El panel mostró cuatro mensajes
   conservados, dos fuera del contexto, 3.068 de 12.000 bytes, una decisión
   y tres recibos. La propuesta conservó el marcador del tramo omitido.
3. La segunda confirmación aplicó el contexto. El servicio registró la
   revisión 8. La ventana mostró el registro de compactación, el recuento
   y la conservación del historial. Las dos confirmaciones se accionaron
   con Accesibilidad en el proceso de prueba porque REA no exponía las
   ventanas flotantes.
4. Al cerrar la app y reabrir el servicio, la huella SHA-256 del texto
   mostrado coincidió con la síntesis almacenada. Siguieron presentes
   todos los mensajes originales, las tres huellas de recibos y la
   referencia a la operación. La síntesis seguía marcada como histórica,
   sin permisos ni autoridad para repetir acciones. Codex recuperó los
   tres códigos y el nombre del archivo sin herramientas. El archivo
   mantuvo su identidad y su fecha de modificación.

La ejecución duró 285,577 segundos de los 600 permitidos. El máximo medido
fue de 224.129.024 bytes sobre un presupuesto de 768 MiB. La app salió con
código cero y se desmontó el volumen. El primer sondeo de IPC se adelantó
a la creación del socket. El siguiente confirmó la revisión 6. Las
comprobaciones preliminares con un proveedor sintético se excluyen de
la evidencia con cuenta.

## Alcance de la medición del proveedor

| Comprobación | Resultado observado |
| --- | --- |
| Turno breve | Ventana de 475.000 tokens y 7.701 tokens en el último turno. |
| Entrada de 32.001 bytes por el adaptador ordinario | `codex_message_invalid`, sin despacho de `turn/start`. La muestra anterior se conservó. |
| Petición sintética autorizada, máximo 520.000 caracteres | Un `turn/start` de 519.887 caracteres ASCII, en un hilo efímero del cliente oficial ajeno al chat. Sin herramientas dinámicas, sin avisos de reintento y sin compactaciones notificadas. |
| Resultado del diagnóstico | El modelo `gpt-6.1-terra` informó `modelContextWindow = 475000` y `last.totalTokens = 527541`. El turno terminó en `completed`. |

**El umbral de rechazo sigue sin determinarse.** El contador del turno
superó la ventana anunciada en 52.541 tokens. Incluye el trabajo del turno
y no permite deducir cuántos tokens de entrada acepta el modelo, cuánto
texto retuvo o el valor exacto de su límite. Se agotó el único intento
autorizado. La medición se hizo fuera del chat de Jarvis para mantener
intactos sus límites normales. No se reutilizó ese hilo para la recuperación.

## Correcciones y comprobaciones automáticas

- En `codex.py`, Jarvis descartaba los recuentos superiores a la ventana.
  Ahora conserva la muestra válida y respeta el turno completado. Rechaza
  localmente el siguiente envío que exceda el presupuesto de ese hilo.
  La cuenta acumulada se calcula de forma independiente. Una compactación
  de Codex invalida la estimación anterior.
- `test_codex_usage.py` reproduce la pareja observada con y sin acumulado,
  comprueba que no haya un segundo despacho y conserva los casos de
  contadores incoherentes. `test_codex.py` simula el error terminal,
  los avisos de reintento, el recibo incierto y la deduplicación por IPC.
- `SessionCoreIntegrationTests` comprueba en el servicio reiniciado el
  vínculo entre petición inicial, decisión, texto histórico, recibo y
  operación incierta sin exponer su salida. `SessionContextSummaryTests`
  comprueba el descarte y el bloqueo de una aplicación tardía.
- El panel decía «1 decisiones» durante la revisión y después de aplicar.
  Ambas vistas comparten ahora el formato de mensajes, decisiones y recibos
  en singular y plural. `RPCFrameTests` distingue el error local del de Codex
  y verifica el aviso sobre recibos, compactación y ausencia de repetición.

REA comprobó el texto corregido en el artefacto `18100704564` de
`ba997742` con un proveedor sintético, fuera de la cuenta real. El primer
simulador no respondió a tiempo. En el perfil siguiente, con el intérprete
del sistema sin búfer, tanto la revisión como la vista guardada mostraron
«1 decisión · 3 recibos». Los recibos incluyen los identificadores REA y las
huellas de ambas vistas. Esta comprobación visual no repitió la carga.

## Validación remota

La [CI de `aea50f5c`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52411890797)
pasó en Ubuntu. GitHub canceló el trabajo macOS sin asignarle ejecutor.
La [CI de `ba997742`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52414269902)
terminó correctamente tras reintentar el trabajo de macOS que no obtuvo
ejecutor. Ubuntu aprobó 5.848 pruebas Python (48 omitidas) y 11 del relay.
macOS aprobó 5.895 pruebas Python (una omitida) y 1.070 de Swift.
También pasaron la compilación y cualificación del bundle autocontenido,
wheel, sdist e instalación aislada.

## Punto de reanudación

El recorrido visual queda acreditado. A-12 sigue en verificación por el
rechazo terminal real. Conservar el caso actual como contraejemplo a la
suposición de un corte en 475.000 tokens. Si se observa un rechazo en otra
ejecución de prueba, cotejar el estado final, la identidad del turno y los
recibos sin repetir sus efectos. Otra prueba de carga requiere un presupuesto
nuevo. El siguiente trabajo independiente es [A-14](PHASE_A_BACKLOG.md#punto-de-reanudación).
