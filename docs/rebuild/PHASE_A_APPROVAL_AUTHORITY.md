# A-10 · Qué autoriza una decisión y qué acredita su recibo

28 de diciembre de 2026 UTC · [Matriz de fase A](OPENCLAW_BASELINE_PARITY.md#A-01-a-A-10) · [Reanudación](PHASE_A_BACKLOG.md#punto-de-reanudación)

La autorización cubre una operación de una herramienta, en una sesión y
un turno concretos, con los argumentos que vio el aprobador. Dos llamadas
iguales reciben identidades distintas. Si una acción se revoca antes del
efecto, terminar el turno con una respuesta del modelo no acredita la acción.

## Lectura de OpenClaw con REA · OC-47

Se aislaron 12 fuentes TypeScript del commit `1e3ff306abaff29f03e7668d53b01c07f10294ac`.
El [registro REA](REA_COVERAGE.json) conserva las rutas, huellas, objetos Git
y observaciones por módulo. REA procesó 110.564 bytes y 12.029 nodos de
sintaxis, con 308 hallazgos, cero errores de análisis y 2.150 incógnitas
semánticas. Es una lectura estática. No se ejecutó OpenClaw.

| Evidencia | Identificador |
| --- | --- |
| SHA-256 de la selección | `a62f8282c7cc238da6ad6191e3d373966cbe91bc4c551a6863c20aac99cf444a` |
| Análisis | `ev_eb11e15f1e23fde88ec0fbedee9c505772540509400f601fd7ee162a5e4a2c42` |
| Resumen | `ev_9007def4d5129a7e521f6e8787d6daedee728f014e17e747e537a24ffdf78acc` |
| Módulos | `ev_6dc95ce27cc8968b4e60895d4c329d0358fdc2cbf1bbe895187933d119d46062` |

| Ruta estudiada | Comportamiento relevante |
| --- | --- |
| [Consumo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/exec-approval-consumption.ts#L17-L83) y [gestor](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/exec-approval-manager.ts#L615-L671) | Comprueban la decisión de un uso, el consumidor y la vigencia del registro. El gestor vuelve a comprobar el vínculo tras el consumo. |
| [Solicitante](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/approval-request-authority.ts#L100-L164) y [cliente de línea de comandos](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/cli-runner/cli-native-tool-approval.ts#L304-L327) | El solicitante puede perder autoridad durante la espera. El adaptador coteja la decisión y vuelve a validar la acción al entregarla. |
| [MCP Apps](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/mcp-app-tool-approval.ts#L93-L127) | Revalida antes y después de esperar la decisión y de consumir el permiso para esa llamada. |
| [Ejecución en nodo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/node-invoke-system-run-approval.ts#L295-L417) y [extensión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/node-invoke-plugin-approval.ts#L181-L206) | Vinculan la aprobación al destino y los parámetros de ejecución. La extensión comprueba que la autorización continúa vigente. |

## Cruce de las entradas de Jarvis

| Entrada | Argumentos cambiados | Segundo uso | Revocación y control positivo |
| --- | --- | --- | --- |
| [API por IPC firmado](../../tests/test_approval_effects.py) y [atribución](../../tests/test_product_service.py) | Rechaza sustituir el texto o la ruta, su huella recalculada, otro chat y una identidad parcial o ajena. | Dos conexiones compiten por una única tarjeta. Solo una decisión se acepta y queda un registro de solicitud. | Se detiene el turno tras emitir el permiso y se revoca por IPC. No hay archivo ni recibo de ejecución. Repetir los argumentos exige revisión nueva y deja una escritura verificada. |
| [Catálogo](../../tests/test_tools.py), [motor](../../tests/test_runtime.py) y [autoridad local](../../tests/test_host_authority.py) | Se cotejan propuesta, copia validada e identidad. El permiso sin consumir se retira si la propuesta cambia. | Otra copia del permiso o un segundo consumo no dan acceso. El rechazo libera la plaza incluso con capacidad uno. | Las pruebas de generación, cancelación y comprobación tras la espera impiden el efecto. Se conserva el caso de escritura autorizada. |
| [Cliente y ACP](../../tests/test_product_client_service.py) | Cambiar la segunda ruta mientras se espera deja solo el primer archivo. | La primera decisión no libera la segunda escritura del mismo turno. [ACP](../../tests/test_product_acp.py) exige un recibo único de la operación y herramienta correctas. | Revocar justo antes del reemplazo impide el segundo archivo. La primera operación queda completada y la segunda fallida, aunque el modelo termine normalmente. |
| [MCP HTTP y SSE](../../tests/test_mcp_remote_qualification.py) y [stdio](../../tests/test_mcp_registry.py) | Rechaza otros argumentos con la misma solicitud. En stdio se envía la copia revisada y se vuelve a comprobar el catálogo. | Se rechaza la decisión anterior. Repetir una solicitud idéntica ya completada devuelve su identidad sin duplicar el envío. | En HTTP y SSE se revoca con el socket abierto, antes de escribir. El servidor local recibe cero llamadas a `prompts/get`. Una nueva autorización permite una sola llamada con la huella esperada. |
| [Nodos por TLS](../../tests/test_device_node_model_effects.py) y [cola](../../tests/test_device_nodes.py) | La entrega coteja los argumentos en cola, incluso tras reiniciar. Cambiar la selección de archivo del modelo bloquea la entrega de bytes. | Se rechaza tanto repetir la decisión del anfitrión como repetir la autorización del nodo. | El control final detiene el trabajo revocado. El caso positivo coteja ambas autorizaciones y el recibo. Tras el despacho, una pérdida de autoridad puede dejar el resultado incierto. |

## Qué cambió

- El [servicio](../../src/jarvis_core/service.py) expone `operation_id` en la
  solicitud y en el evento de decisión. El identificador de tarjeta enlaza
  la decisión registrada y el de operación enlaza el recibo. La huella SHA-256
  cubre también turno, sesión, herramienta y el JSON canónico de los argumentos.
  Si se envían los identificadores de operación y turno deben coincidir ambos.
  Los clientes anteriores pueden seguir decidiendo mediante tarjeta y huella.
- [Swift](../../native/JarvisDesktop/Tests/DesktopCoreTests/CapabilityModelsTests.swift)
  y el [cliente Python](../../tests/test_product_client.py) comprueban la
  huella de las tarjetas nuevas. Swift usa los bytes del texto de argumentos
  sin volver a convertir números. Una revisión antigua sin identidad de
  operación no permite a ACP atribuirle un éxito.
- El [transporte MCP](../../src/jarvis_core/mcp_http.py) conserva el rechazo
  local antes de escribir. La conexión sigue disponible. El [nodo](../../src/jarvis_core/device_nodes.py)
  coteja la solicitud antes de entregarla y conserva en memoria la identidad
  del trabajo del modelo hasta la comprobación previa al efecto.

## Permisos recordados entre clientes y conversaciones

La revisión adicional reutiliza OC-47. REA cotejó las huellas de los 12
módulos con el registro. En OpenClaw, la [autoridad del solicitante](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/approval-request-authority.ts#L169-L209)
comprueba la identidad y la revisión de acceso. La [vista MCP](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/mcp-app-tool-approval.ts#L25-L38)
busca permisos por solicitante, servidor y herramienta. Jarvis aplica sus
propias reglas de alcance y revocación en el servicio local.

- **Dos clientes firmados.** Si el dueño de un chat aprueba la escritura
  solicitada por otro cliente admitido, solo puede autorizar esa operación.
  Antes podía dejar una regla a nombre del otro cliente sin poder retirarla.
  El [servicio](../../src/jarvis_core/service.py) indica que la aprobación
  es de un uso y rechaza recordar la decisión antes de registrar el evento.
  La [prueba de atribución](../../tests/test_product_service.py) conserva
  el caso positivo y verifica que ambos intentos de recordar dejan intactas
  las reglas.
- **Revisión obsoleta.** El [control de permisos](../../src/jarvis_core/automation_management.py)
  comprueba la revisión de la sesión antes de cancelar trabajo. Si falta,
  es inválida o está desactualizada, la tarjeta y la regla siguen vigentes.
  Una revocación válida de sesión deja disponibles los demás chats.
  El [trabajador nativo](../../tests/test_native_automation.py) solo cancela
  las ejecuciones indicadas. Una regla permanente puede abarcar varias
  conversaciones del cliente, por lo que se detienen sus turnos en curso.
- **Permiso concedido y aún sin usar.** La [prueba de IPC](../../tests/test_approval_effects.py)
  detiene la escritura tras obtener el permiso de sesión o permanente.
  Retirarlo en ese intervalo cancela el turno sin escribir. Al repetir
  exactamente los argumentos se requiere una tarjeta nueva. La escritura
  con argumentos distintos también requiere revisión para esta herramienta.

## Validación y límites

La [primera ejecución de A-10](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52355605341)
aprobó en Ubuntu 5.830 casos de Python con 48 omisiones, los 11 del relay
y la instalación aislada. En macOS pasaron el paquete autocontenido y
`testApprovalBindsExactOperationAndArgumentsBeforeDecision`. El supervisor
interrumpió la suite Swift a los 600,3 segundos por plazo y confirmó la limpieza.
La [CI de `bbf38d6c`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52360633340)
pasó al conceder 900 segundos a Swift en CI con el mismo presupuesto de
6.144 MiB. Pasaron 1.068 pruebas Swift, 5.830 Python en Ubuntu (48 omitidas),
5.877 en macOS (una omitida), 11 del relay y la instalación aislada. La
ampliación de permisos recordados requiere el [flujo de CI](../../.github/workflows/ci.yml)
de su propio commit.

El cruce usa servicios, archivos y conexiones locales en perfiles aislados.
Las propuestas, las decisiones y los extremos de prueba son sintéticos.
Se conserva el [rechazo real de la subida a la PR 2](qa/a64-pr2-adjunto-20261227.json)
sin repetir la operación externa.

La firma identifica al cliente del perfil. No permite identificar a la persona
que pulsó. Tampoco se acredita resistencia a la reescritura conjunta del
almacén privado y sus huellas por quien controla el perfil. Las comprobaciones
no requieren nuevas cuentas, permisos del sistema ni un segundo Mac.
