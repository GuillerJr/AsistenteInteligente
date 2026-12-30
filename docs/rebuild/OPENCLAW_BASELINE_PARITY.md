# Jarvis · auditoría de cierre de la fase A

**30 de diciembre de 2026, UTC** · [Reanudar en A-61](PHASE_A_BACKLOG.md#punto-de-reanudación) · [Matriz y criterios por familia](OPENCLAW_BASELINE_PARITY.json)

La fase A sigue abierta. De las **68 familias de base**, 56 tienen un recorrido
acreditado dentro de los límites de la tabla y 12 conservan trabajo concreto.
Las otras 12 de las 80 familias corresponden a decisiones de alcance. Estas
cifras cuentan familias por motivo principal, sin ponderar esfuerzo.

| Estado de entrega | Familias | Interpretación |
| --- | ---: | --- |
| Cerrado | 54 | Conservar el resultado de esa integración. Las variantes de la última columna quedan fuera de la prueba. |
| Cualificada | 2 | A-21 y A-23 mantienen su cualificación formal con límites. Ya están incluidas en las 56. |
| Desarrollo | 0 | Registrar aquí las brechas funcionales que revele la verificación. |
| Verificación | 4 | Hay implementación. Falta vincular evidencia o comprobar un caso delimitado. |
| Entorno | 8 | Al menos una comprobación depende de permisos, cuentas, dispositivos o destino. |
| Sin elegir | 12 | Opción sin seleccionar o plataforma aplazada. Se conserva en el inventario. |

La referencia es OpenClaw `1e3ff306abaff29f03e7668d53b01c07f10294ac`.
Los [161 lotes REA](REA_COVERAGE.json) abarcan 768 rutas TS/JS únicas y
conservan las incógnitas. No se ejecutó la referencia. Las actas describen
el artefacto y entorno de cada ensayo. El [acta de A-60](PHASE_A_SCREEN.md#cuatro-paneles-y-teclado-en-macos) documenta el cambio de foco al recuperar la ventana,
los [recibos y las observaciones de REA](qa/a60-paneles-20261230.json) y la [CI de c2b4fe7e](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52680274862).
El [acta de A-35](PHASE_A_BROWSER_AUTOMATION.md#acción-individual-con-una-referencia-obsoleta) vincula el rechazo en el relay de Chrome con los
[recibos de Codex y las lecturas de ambas pestañas](qa/a35-accion-chrome-20261230.json) y la [CI de 2467e507](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52664974155).
El [acta de A-29](PHASE_A_MAC_PATCH_PTY.md#revisión-nativa-en-macos) recoge las tres decisiones sobre el archivo,
los [recibos del perfil de prueba](qa/a29-parches-20261230.json) y la [CI de 94fe4aee](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52654055618).
El [acta de A-19](PHASE_A_AGENT_ISOLATION.md) registra el aislamiento entre agentes,
los [recibos del perfil de prueba](qa/a19-agentes-20261229.json) y la [CI de c291784f](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52454902324).
El [acta de A-17](PHASE_A_COLLABORATION.md) documenta la colaboración en macOS,
los [recibos de la prueba](qa/a17-colaboracion-20261229.json) y la [CI de 558a0b9b](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52441404100).
El [acta de A-14](PHASE_A_SESSION_CATALOG.md) documenta el catálogo en macOS,
los [fallos de persistencia](qa/a14-catalogo-20261229.json) y la [CI de 5f404640](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52433315953).
El [acta de A-12](PHASE_A_CONTEXT_WINDOW.md)
separa el presupuesto local y la ventana del proveedor, con [recibos](qa/a12-codex-20261229.json)
y [CI de `ba997742`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52414269902). El [acta de A-11](PHASE_A_TOOL_DISCOVERY.md)
enlaza los [seis turnos con Codex](qa/a11-codex-20261228.json) y la
[CI de `81c51122`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52383057960).
El [acta de A-10](PHASE_A_APPROVAL_AUTHORITY.md)
cruza argumentos, consumo único y revocación por entrada de efecto.
La [CI inicial de A-10 en `bbf38d6c`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52360633340)
pasó en Ubuntu y macOS. La misma fila incorpora el control de permisos
recordados entre clientes y conversaciones, validado en [`aa5f64c6`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52369702036).
El [acta de configuración A-05](PHASE_A_CONFIG_RELOAD.md)
recoge la [primera integración en `ba24cc5b`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52297864996)
y la [verificación del reinicio tras una publicación incierta en `2e6d82aa`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52348794796).
El [acta de IPC A-02](PHASE_A_IPC_ORDER.md) enlaza las pruebas de orden, repetición y rechazo.
La [CI de coherencia de recibos en `abfc3c24`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52223949489) pasó en ambos sistemas.
La [CI inicial de A-02 `8cc0a876`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52204859707) y la [recuperación del acuse en `fa63e085`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52217731454) pasaron en Ubuntu y macOS.
El [intercambio local A-50](PHASE_A_AUTHENTICATED_EXCHANGE.md) se comprobó en dos procesos. La [CI de A-50 `05da07ee`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52190580513)
pasó en Ubuntu y macOS. La [integración A-15](PHASE_A_CONVERSATION_EXPORT.md)
actualiza el corte documental de `3502350f`. Las demás actas mantienen su
artefacto y sus límites.

## Matriz funcional

La fuente de seguimiento es `delivery_review` de cada fila del JSON. Conserva
lo verificado, el trabajo restante, los límites y las fuentes relativas a
`docs/rebuild/`. Los enlaces numerados llevan a esas fuentes. Los registros
de incrementos anteriores conservan sus fechas y pendientes originales.
`complete_capability_count` cuenta exclusivamente las dos cualificaciones
formales. El recuento de entrega está en `progress_snapshot.delivery_audit`.

### A-01 a A-10

| Familia | Estado | Recorrido acreditado y fuentes | Pendiente o límite |
| --- | --- | --- | --- |
| A-01 · Servicio único, arranque y apagado | Cerrado | La app y el cliente local identifican al servicio del perfil. Se comprobaron residencia, cierre, liberación del bloqueo y dos reinicios con Codex. [1](PHASE_A_CORE_CLOSEOUT.md) [2](PHASE_A_DISTRIBUTION_RESIDENT.md) [3](qa/relay-portales-reinicio-20261226.json) | Servicio hijo del perfil. El arranque al iniciar sesión se trata en A-72. |
| A-02 · API tipada, descubrimiento, eventos e idempotencia | Cerrado | Catálogo y solicitud firmada con el mismo ID en dos conexiones. Una sola escritura aprobada. Eventos contiguos por turno hasta el cierre, incluso con varias páginas. Errores de versión, método y parámetros visibles y acotados. Si se pierde el acuse, se consulta el turno original sin repetir la escritura. Los dos clientes rechazan recibos contradictorios antes de leer eventos. [1](PHASE_A_CORE_SERVICE.md) [2](PHASE_A_CORE_SESSIONS.md) [3](PHASE_A_PRODUCT_COORDINATION.md) [4](../../tests/test_product_client.py) [5](../../tests/test_product_acp.py) [6](PHASE_A_IPC_ORDER.md) [7](../../tests/test_ipc_order.py) [8](../../native/JarvisDesktop/Tests/DesktopCoreTests/RunEventReaderTests.swift) [9](../../native/JarvisDesktop/Tests/DesktopCoreTests/ConversationQueueIntegrationTests.swift) [10](../../native/JarvisDesktop/Tests/DesktopCoreTests/RPCFrameTests.swift) | Socket privado y almacenamiento reales con proveedor y decisiones sintéticos. No acredita los 554 métodos de referencia ni el transporte WebSocket. |
| A-03 · Autenticación, ámbitos, pairing y revocación | Cerrado | Alta nativa de un cliente lector, lectura firmada, rechazo de mutaciones, revocación persistente y continuidad del propietario. [1](PHASE_A_CORE_CLOSEOUT.md) [2](PHASE_A_CORE_SERVICE.md) | Identidades locales. El modelo de este ensayo era sintético. |
| A-04 · Acceso remoto seguro y descubrimiento | Entorno | Dos perfiles, TLS local, huella incorrecta rechazada, reconexión y revocación. Canvas y archivos comprobados en el nodo Mac. [1](PHASE_A_REMOTE_NODES.md) | **En dos equipos físicos, descubrir por Bonjour, conceder red local, conectar por IP privada y comprobar corte, cola, recuperación y revocación sin redirigir efectos.** Un segundo perfil en el mismo Mac no demuestra la LAN. |
| A-05 · Configuración, esquema y recarga transaccional | Cerrado | Consulta y esquema por ruta. Dos clientes firmados observan la carpeta aprobada en caliente y tras reiniciar el servicio. Una ruta inválida, revisión obsoleta, caducidad o escritura fallida conservan la última configuración válida. La bóveda arranca bloqueada. Tras una publicación incierta se bloquean ambos clientes para consultar o cambiar la carpeta y crear chats. El proceso nuevo relee la versión vigente sin repetir la operación ni revertir cambios posteriores. [1](PHASE_A_REMOTE_NODES.md) [2](PHASE_A_SYSTEM_ASSISTANT.md) [3](../../src/jarvis_core/config.py) [4](PHASE_A_CONFIG_RELOAD.md) [5](../../tests/test_config_restart.py) [6](../../tests/test_setup_assistant.py) [7](../../tests/test_config.py) [8](../../tests/test_secret_management.py) [9](../../tests/test_device_model_tools.py) [10](../../src/jarvis_core/service.py) [11](../../src/jarvis_core/setup_assistant.py) | Perfil aislado, disco e IPC locales reales, aprobaciones y fallos sintéticos. El gateway solo consulta. Se acredita la preferencia del asistente, sin simular pérdida eléctrica. |
| A-06 · Supervisión y recuperación del servicio | Cerrado | Tras la caída del servicio propio, el supervisor recuperó la identidad, retiró la tarjeta y dejó la escritura interrumpida sin repetir. Se comprobó el cierre del residente. [1](PHASE_A_CORE_CLOSEOUT.md) [2](PHASE_A_CORE_SERVICE.md) [3](PHASE_A_DISTRIBUTION_RESIDENT.md) | Servicio hijo de macOS. Los límites de reintentos tienen pruebas de contrato. |
| A-07 · Ciclo de agente con herramientas y streaming | Cerrado | Chat con Codex oficial, llamada autorizada, uso del resultado y tratamiento de la desconexión sin repetir el turno. [1](BASELINE_VERTICAL_SLICE.md) [2](PHASE_A_TOOLS_MEMORY_MCP.md) [3](PHASE_A_A21_QUALIFICATION_PLAN.md) | Un proveedor elegido. Casos de protocolo inválido con dobles. |
| A-08 · Cancelación, asentamiento y efectos inciertos | Cerrado | Cancelación de generación y escritura pendiente, limpieza y siguiente turno con Codex. La caída controlada conservó el estado incierto sin repetir el efecto. [1](BASELINE_VERTICAL_SLICE.md) [2](PHASE_A_CORE_CLOSEOUT.md) [3](PHASE_A_SYSTEM_ASSISTANT.md) | El escenario de caída usó servicio real y proveedor simulado. |
| A-09 · Presupuestos, concurrencia, colas y steering | Cerrado | Cola y guía del turno exacto, aislamiento A/B, reserva de presupuesto y bloqueo ante consumo incierto. J6 acredita B mientras A sigue activo. [1](PHASE_A_CORE_CLOSEOUT.md) [2](PHASE_A_A20_NATIVE.md) [3](qa/product-background-native-20261107-j6/SNAPSHOT.json) | Colas acotadas. Límites de protocolo y saturación cubiertos por contratos. |
| A-10 · Autoridad y aprobación exacta | Cerrado | La decisión vincula sesión, turno, operación, herramienta y argumentos. El servicio, ACP, MCP y el nodo rechazan cambios, reutilización y revocación previa al efecto. El recibo se contrasta por operación. Un cliente distinto solo puede aprobar esa operación. Una retirada obsoleta no cancela trabajo y revocar una regla de sesión conserva las demás conversaciones. Se conserva el rechazo de la subida a GitHub. [1](PHASE_A_TOOLS_MEMORY_MCP.md) [2](PHASE_A_MAC_BROWSER_CLOSEOUT.md) [3](qa/a64-pr2-adjunto-20261227.json) [4](../../tests/test_host_authority.py) [5](../../tests/test_service_client_revocation.py) [6](../../tests/test_device_node_model_effects.py) [7](PHASE_A_APPROVAL_AUTHORITY.md) [8](../../tests/test_approval_effects.py) [9](../../tests/test_product_client_service.py) [10](../../tests/test_mcp_remote_qualification.py) [11](../../tests/test_device_nodes.py) [12](../../native/JarvisDesktop/Tests/DesktopCoreTests/CapabilityModelsTests.swift) [13](../../tests/test_product_service.py) [14](../../tests/test_native_automation.py) | Integración en perfiles aislados con archivos, IPC, MCP y TLS locales. Propuestas y decisiones de prueba. La firma compartida identifica al cliente del perfil, no a la persona. Un efecto ya despachado puede quedar incierto. |

### A-11 a A-20

| Familia | Estado | Recorrido acreditado y fuentes | Pendiente o límite |
| --- | --- | --- | --- |
| A-11 · Catálogo efectivo, perfiles y tool search | Cerrado | En seis turnos del mismo chat, Codex encontró y describió la herramienta MCP. Una aprobación produjo una sola llamada. Tras la retirada, la búsqueda quedó vacía y la consulta por ID devolvió tool_not_offered. [1](OPENCLAW_TOOL_CROSSWALK.md) [2](../../src/jarvis_core/tool_discovery.py) [3](../../tests/test_delegation.py) [4](../../tests/test_tool_offer_limits.py) [5](PHASE_A_TOOL_DISCOVERY.md) [6](qa/a11-codex-20261228.json) [7](../../tests/test_tool_discovery_service.py) [8](../../tests/test_service_mcp.py) [9](../../tests/test_mcp_product.py) [10](../../tests/test_codex_tools.py) | Al retirar la herramienta cambió el hilo de Codex. Al pedirla por nombre, Codex comprobó su disponibilidad sin ejecutarla. CI verificó el rechazo de la llamada directa con un proveedor sintético. |
| A-12 · Contexto, instrucciones y compactación | Verificación | En la ventana se revisó y aplicó la síntesis con dos confirmaciones. Tras reiniciar, Codex recuperó tres marcadores y el archivo por nombre. Los originales y tres recibos siguieron intactos, sin repetir la escritura. El diagnóstico registró 527.541 tokens frente a 475.000 anunciados. [1](PHASE_A_CORE_CLOSEOUT.md) [2](PHASE_A_CORE_SESSIONS.md) [3](qa/fase-a-codex-20261226.json) [4](PHASE_A_CONTEXT_WINDOW.md) [5](qa/a12-codex-20261229.json) | **Acreditar un rechazo real de Codex por agotamiento de contexto. No repetir el diagnóstico grande sin nueva autorización.** El turno terminó correctamente. El rechazo de 32.001 bytes fue local y el error terminal del proveedor se probó con un simulador. Se consumió la única petición grande autorizada. |
| A-13 · Recibos, procedencia y resultado verificado | Cerrado | Se distinguieron texto del modelo, acuse, efecto conocido, incertidumbre y verificación externa por bytes. Un informe MCP no se promovió a hecho verificado. [1](PHASE_A_TOOLS_MEMORY_MCP.md) [2](PHASE_A_MAC_BROWSER_CLOSEOUT.md) [3](qa/a64-pr2-adjunto-20261227.json) | La descarga independiente del PNG no cambia el campo verified del recibo. |
| A-14 · Sesiones persistentes, temporales y catálogo | Cerrado | La ventana confirmó búsqueda, cambio de título, archivo, restauración y grupo con árbol registrado. Tras reiniciar se conservaron los chats durables y desapareció el temporal. Los abortos SQLite conservaron el título anterior y el borrado confirmado. Se mantienen los lotes previos con Codex. [1](BASELINE_VERTICAL_SLICE.md) [2](PHASE_A_SESSIONS.md) [3](qa/sessions-codex-ipc-20261114.json) [4](qa/paso-2-codex-20261226.json) [5](PHASE_A_SESSION_CATALOG.md) [6](qa/a14-catalogo-20261229.json) | La búsqueda cubre el catálogo visible. La etiqueta Git acredita el registro. El vínculo residual queda para conciliación y bloquea lotes incompletos. |
| A-15 · Historial, adjuntos, artefactos y transcripciones | Cerrado | Exportación Markdown de un chat persistente por su titular. IPC firmado, historial completo en orden, autor y hora, referencias locales cotejadas con los bytes y recibo SHA-256. La ventana de macOS y el servicio comprobaron descarte, guardado y aislamiento. Se rechazaron rutas no admitidas, otra identidad, cambios de revisión y adjuntos retirados. [Acta](PHASE_A_CONVERSATION_EXPORT.md) [Datos](../../tests/test_conversation_markdown.py) [Permisos](../../tests/test_conversation_export.py) [Ventana](../../native/JarvisDesktop/Tests/AppLayoutTests/ConversationExportTests.swift) | Perfil aislado con datos sintéticos y servicio real. La copia se guarda en la carpeta autorizada, sin incrustar adjuntos ni exportar chats temporales. El filtrado de credenciales reconoce patrones conocidos. A-66 trata las reuniones. |
| A-16 · Ramas, fork, rewind y recuperación | Cerrado | Bifurcación y rebobinado sobre chats nuevos, linaje y recibos preservados, sin heredar autoridad ni revertir efectos externos. La recuperación conserva la interrupción. [1](PHASE_A_CORE_CLOSEOUT.md) [2](PHASE_A_CORE_SESSIONS.md) [3](qa/paso-2-codex-20261226.json) | App e IPC reales con modelo de prueba en el ensayo de ramas. |
| A-17 · Usuarios, propiedad y colaboración | Cerrado | La ventana identificó al cliente solicitante y al aprobador de la misma operación. Retirar la membresía cerró el chat abierto, eliminó el borrador local y bloqueó las lecturas. El aislamiento y el recibo persistieron al reiniciar. Se conservan el lote y el rechazo de revisiones obsoletas. [1](PHASE_A_PRODUCT_COORDINATION.md) [2](PHASE_A_SESSIONS.md) [3](qa/sessions-codex-ipc-20261114.json) [4](PHASE_A_COLLABORATION.md) [5](qa/a17-colaboracion-20261229.json) | Dos clientes locales firmados en un Mac. Asignar responsable no concede acceso. La retirada afecta al chat y conserva el historial del propietario. |
| A-18 · Decisiones, preguntas, progreso, presencia y sugerencias | Cerrado | Preguntas con consumo único y rechazos de contexto, respuesta en el chat correcto, progreso y sugerencias en la app. Seleccionar una solo preparó el borrador. [1](PHASE_A_PRODUCT_COORDINATION.md) [2](qa/product-background-native-20261107-j6/SNAPSHOT.json) | J6 resuelve el aislamiento. Los intentos anteriores mantienen su resultado histórico. |
| A-19 · Múltiples agentes, workspaces e instrucciones | Cerrado | Dos agentes con carpetas distintas leyeron su propio archivo, resolvieron su nota y usaron solo su referencia para el mismo destino. Se rechazaron rutas y enlaces cruzados, citas y credenciales ajenas. La ruta siguió intacta cuando el modelo de prueba intentó cambiarla. [1](PHASE_A_MANAGEMENT_QUALIFICATION.json) [2](PHASE_A_PRODUCT_COORDINATION.md) [3](qa/paso-2-codex-20261226.json) [4](../../tests/test_product_client_service.py) [5](PHASE_A_AGENT_ISOLATION.md) [6](qa/a19-agentes-20261229.json) | Carpetas independientes bajo un mismo dueño. La cuenta de conversación es del perfil. El dueño administra la bóveda y puede compartir carpetas a propósito. Credenciales sintéticas, sin contactar con proveedores. |
| A-20 · Subagentes, swarm, comunicación y objetivos | Cerrado | Dos hijos locales en el ensayo del núcleo. Codex real acreditó espera, guía, continuación única, cesión, nieto, presupuesto, cancelación en cascada y ausencia de escritura cancelada. [1](PHASE_A_CORE_CLOSEOUT.md) [2](PHASE_A_A20_NATIVE.md) [3](qa/a20-codex-native-20261113.json) [4](qa/fase-a-codex-20261226.json) | Un sucesor no pausa el turno remoto original. Esa variante depende del proveedor. Trabajadores externos en A-67. |

### A-21 a A-30

| Familia | Estado | Recorrido acreditado y fuentes | Pendiente o límite |
| --- | --- | --- | --- |
| A-21 · Codex con ChatGPT oficial y aislado | Cualificada | Acceso oficial, catálogo, chat, herramientas, reinicio y cierre de sesión. Se comprobaron CLI ausente, versión incompatible y desconexión. [1](PHASE_A_A21_QUALIFICATION_PLAN.md) [2](REA_OC30_A21_CODEX_CLOSURE.md) | Mantener los límites de W1–W3 sobre cuenta y hogar aislados. |
| A-22 · Contratos de proveedores y elección de modelo | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) | **Seleccionar explícitamente otro proveedor antes de desarrollar su integración.** Se mantiene Codex con ChatGPT. NVIDIA permanece excluido. |
| A-23 · Autenticación, renovación, cuentas, uso y límites | Cualificada | Uso y límites del proveedor visibles con cuenta real. Revocación en turno y cuota simuladas en CI. [1](REA_OC31_A23_CODEX_USAGE_LIMITS.md) | Se mantiene la distinción entre dato ausente y cero del caso X. |
| A-24 · Memoria durable, procedencia y controles | Cerrado | Notas aprobadas con fuente, recuperación desde otro chat tras reinicio, corrección y retirada dentro del alcance local. [1](PHASE_A_TOOLS_MEMORY_MCP.md) [2](PHASE_A_MEMORY_INTELLIGENCE.md) [3](PHASE_A_MEMORY_QUALIFICATION.json) | No autoriza guardar automáticamente conversaciones ni importar historial. |
| A-25 · Búsqueda lexical, vectorial e híbrida | Cerrado | Indexación automática de notas aprobadas, búsqueda textual, semántica e híbrida, citas y reconstrucción con MiniLM local en CPU. [1](PHASE_A_MEMORY_INTELLIGENCE.md) [2](PHASE_A_MEMORY_QUALIFICATION.json) | Modelo local elegido. Sin envío de notas a un servicio de embeddings. |
| A-26 · Recuperación activa, flush y mantenimiento | Cerrado | Recuperación por turno con Codex, mantenimiento y reconstrucción del índice local. Se conservan fuentes y revisiones. [1](PHASE_A_MEMORY_INTELLIGENCE.md) [2](PHASE_A_MEMORY_QUALIFICATION.json) [3](PHASE_A_MEMORY_RECONCILIATION.md) | Las notas recuperadas son datos. Los casos de interrupción y conflictos se complementan con contratos. |
| A-27 · Motores opcionales, wiki y migración | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) [2](PHASE_A_MEMORY_INTELLIGENCE.md) | **Elegir motor adicional, wiki o corpus externo antes de integrar.** No reabre la memoria local. |
| A-28 · Almacenamiento, transacciones, migración y privacidad | Cerrado | Recuperación de SQLite, WAL y journals en copias, activación local, migración de memoria y reconciliación controlada sin rearmar canales. [1](PHASE_A_RECOVERY_NATIVE_CLOSEOUT.json) [2](PHASE_A_RECONCILIATION_CLOSEOUT.json) [3](PHASE_A_WAL_RESTORE_LIVE.json) | Matriz finita de recuperación. No acredita cifrado de todo el perfil ni migración de datos personales. |
| A-29 · Listar, leer, escribir, editar y aplicar parches | Cerrado | Archivos reales, diff y parches de texto. Codex por IPC comprobó parches binarios y cambios de modo separados con detección de revisión obsoleta. En macOS se comprobaron el rango en bytes, ambas huellas y los permisos antes de decidir. La edición y el cambio de modo tuvieron aprobaciones propias. Rechazar la retirada conservó el archivo. [1](PHASE_A_MAC_BROWSER_CLOSEOUT.md) [2](PHASE_A_MAC_PATCH_PTY.md) [3](qa/paso-2-codex-20261226.json) [4](qa/a29-parches-20261230.json) | Hasta 32.000 bytes. Sin ejecutar el archivo. El recorrido de Codex y la comprobación de la ventana con un proveedor sintético son pruebas distintas. |
| A-30 · Exec, procesos, stdin, terminal y cancelación | Cerrado | Programa real en PTY, entrada, tamaño, señales, salida y cancelación. La revocación y los plazos tienen cobertura en el contrato. [1](PHASE_A_MAC_PATCH_PTY.md) [2](PHASE_A_MAC_BROWSER_CLOSEOUT.md) | Se admite un único proceso. La política bloquea crear hijos, incluso en un intérprete. |

### A-31 a A-40

| Familia | Estado | Recorrido acreditado y fuentes | Pendiente o límite |
| --- | --- | --- | --- |
| A-31 · Sandbox, ubicación de ejecución y privilegios | Cerrado | Seatbelt real, acceso acotado al espacio concedido y denegación de red y rutas externas. Ejecución local visible y revisada. [1](PHASE_A_MAC_PATCH_PTY.md) [2](PHASE_A_MAC_BROWSER_CLOSEOUT.md) | No ampliar privilegios ni eliminar la restricción de procesos para igualar otro terminal. |
| A-32 · Modo de código y llamadas compuestas | Sin elegir | Sin integración elegida. [1](REA_OC29_CODEX_CODE_MODE.md) | **Requiere elegir el experimento de ejecución compuesta.** Codex conversacional y herramientas individuales siguen disponibles. |
| A-33 · Búsqueda web, extracción y referencias | Cerrado | Codex real y Parallel Search sin clave, tres fuentes en el recibo y apertura en Chrome de la URL exacta de IANA. Lectura HTTPS con controles de destino y tamaño. [1](PHASE_A_WEB_SEARCH.md) [2](PHASE_A_CHANNELS_VOICE_WEB.md) | La búsqueda usa un servicio externo sujeto a cuota. Tavily se descartó. |
| A-34 · Navegador administrado, perfiles y pestañas | Cerrado | WebKit y Chrome aislados con Codex real, navegación, carga revisada de archivo, diálogo y lote. Validación de destino antes de actuar. [1](PHASE_A_BROWSER_AUTOMATION.md) [2](qa/browser-codex-native-20261111.json) | Diálogos del marco principal. La pestaña adjunta pertenece a A-35. |
| A-35 · Navegador existente y relay | Cerrado | Una pestaña de Chrome con Codex y relay 0.2.0. Aislamiento, revocación, lote obsoleto, rechazo sin tráfico y descarga de 28 bytes con huella. Tras navegar, Codex solicitó un solo relleno con la instantánea anterior. Jarvis devolvió browser_snapshot_stale. Los campos del destino y del control conservaron su valor y registraron cero eventos. [1](PHASE_A_BROWSER_AUTOMATION.md) [2](qa/browser-extension-codex-native-20261112.json) [3](qa/relay-portales-reinicio-20261226.json) [4](qa/a35-accion-chrome-20261230.json) | Una pestaña vinculada a un chat y un origen. Rechazo previo al despacho en el host de Jarvis. Prueba en páginas locales sintéticas. |
| A-36 · Observación y acciones reales del escritorio | Cerrado | Observación y acción sobre ventana de prueba con permisos macOS. Codex real grabó y reprodujo la secuencia, con parada por cambio de destino y revocación. [1](PHASE_A_MAC_AUTOMATION.md) [2](PHASE_A_MAC_BROWSER_CLOSEOUT.md) [3](qa/computer-codex-native-20261116.json) | Se comprueba el efecto en la ventana. No se conserva una grabación global. |
| A-37 · Pantallas, paneles, ventanas y UI móvil | Entorno | Selección exacta de ventana, control de foco entre pasos y captura nativa de la ventana sintética por dos perfiles del Mac. [1](PHASE_A_MAC_AUTOMATION.md) [2](PHASE_A_REMOTE_NODES.md) [3](qa/computer-codex-native-20261116.json) | **Con otra pantalla disponible, verificar que un cambio o desconexión de monitor invalida el destino elegido sin redirigir la acción.** El ensayo acredita una superficie macOS. Varios monitores quedan sin acreditar y móvil depende de A-74. |
| A-38 · Preguntas y secretos invisibles al modelo | Entorno | Campo protegido, bóveda local bloqueada al reiniciar, revocación antes del siguiente uso y recibos sin valor secreto. Adaptador bajo prueba controlada. [1](PHASE_A_SECRETS.md) | **Con una cuenta de QA elegida, crear, usar, rotar y revocar una referencia desde la app. Cotejar el siguiente uso denegado y la ausencia de valores en los recibos.** El dueño introduce credenciales. Adaptadores de Llavero, entorno, archivo y ejecución requieren alcance propio. |
| A-39 · Clientes MCP, transports, catálogo y lifecycle | Cerrado | Descubrimiento, llamada autorizada y cierre con stdio y HTTPS. Codex real usó Microsoft Learn. SSE y cambios de catálogo con servidores controlados. [1](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) [2](PHASE_A_MCP_EXTENSIONS_QUALIFICATION.json) | Servidores y versiones concretos. No se presume soporte para cualquier dialecto. |
| A-40 · Autenticación MCP, recursos y apps | Cerrado | OAuth con PKCE, renovación y revocación ante proveedor de QA. Recursos, prompts, app en WebKit y retirada de contexto en el perfil aislado. [1](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) [2](PHASE_A_MCP_EXTENSIONS_QUALIFICATION.json) | El proveedor controlado no acredita autorización de terceros. |

### A-41 a A-50

| Familia | Estado | Recorrido acreditado y fuentes | Pendiente o límite |
| --- | --- | --- | --- |
| A-41 · Servidor/relay y eventos MCP | Cerrado | Cliente HTTP independiente, autenticación, catálogo filtrado y llamada correlacionada. CI ejercitó el relay en loopback y cotejó el ID de suscripción, el filtro y la revocación. [1](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) [2](PHASE_A_MCP_EXTENSIONS_QUALIFICATION.json) [3](../../tests/test_mcp_server.py) | Relay local acotado. La exposición OAuth pública queda sin acreditar. |
| A-42 · Registro, contratos, hooks y lifecycle | Cerrado | Registro, activación, herramienta y hook de extensión declarativa propia. Se comprobaron la desactivación y la retirada del catálogo. [1](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) [2](PHASE_A_MCP_EXTENSIONS_QUALIFICATION.json) [3](PHASE_A_PLUGIN_CATALOG.md) | Solo el formato declarativo de Jarvis. No se cargó código de terceros. |
| A-43 · Catálogo, instalación, actualización y eliminación | Cerrado | Catálogo público HTTPS de QA con el transporte de producción, huellas de paquetes, instalación, configuración, actualización, reversión y retirada en Jarvis. [1](PHASE_A_PLUGIN_CATALOG.md) [2](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) | Dos versiones de la extensión de prueba. ClawHub, npm y extensiones ejecutables exigirían otra revisión. |
| A-44 · Skills, biblioteca, búsqueda y entrega | Cerrado | Biblioteca local, recursos declarados, habilitación independiente para el alcance elegido y entrega al chat. Retirada y límites de rutas comprobados. [1](PHASE_A_SKILL_WORKSHOP.md) [2](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) [3](qa/skill-workshop-codex-ipc-20261116.json) | Instrucciones sin autoridad adicional. Catálogos externos pendientes de elección. |
| A-45 · Workshop, propuestas, revisión y reversión | Cerrado | Codex real por IPC creó, editó, archivó, restauró y revirtió versiones. Rechazo y alta de texto y binario, recurso anidado, parche y consulta histórica. Habilitación aparte. [1](PHASE_A_SKILL_WORKSHOP.md) [2](qa/skill-workshop-codex-ipc-20261116.json) [3](qa/fase-a-codex-20261226.json) | La habilitación se hizo desde el controlador de QA. La confirmación de biblioteca tiene prueba Swift. |
| A-46 · Cron, automatizaciones, heartbeat y wake | Cerrado | Programación local, heartbeat y persistencia. Codex acreditó continuación, plazo, rearme con aprobación nueva y ejecución única. Gestión de tareas por IPC. [1](PHASE_A_AUTOMATION_CLOSEOUT.md) [2](PHASE_A_AUTOMATION.md) [3](qa/automations-codex-ipc-20261116.json) [4](qa/paso-2-codex-20261226.json) | La presentación de las nuevas tarjetas se sigue en A-60. |
| A-47 · Hooks, webhooks y flujos reanudables | Cerrado | Evento local y webhook autenticado en loopback, rechazo de firma inválida y repetición. Secuencia editada en pausa y reanudada con Codex sin repetir el primer paso. [1](PHASE_A_AUTOMATION_CLOSEOUT.md) [2](PHASE_A_AUTOMATION.md) [3](qa/paso-2-codex-20261226.json) | Las tarjetas de gestión se siguen en A-60. Sin publicación del webhook en Internet. |
| A-48 · Entrada/salida, routing y entrega multicanal | Entorno | Bot real, mensajes y documentos en privado y grupo, lectura con aprobación, entrega única revisada y recepción de voz. WAV local cerrado en A-55. [1](PHASE_A_TELEGRAM_VOICE_MEDIA.md) [2](PHASE_A_TTS.md) | **Verificar message.send_tts con bot real, destino y documento recibido contra la huella del WAV. Comprobar que el rechazo deja el destino intacto.** Requiere el bot de QA y confirmación de envío. La síntesis local ya está probada. |
| A-49 · DM, grupos, menciones, pairing y acciones | Entorno | Emparejamiento, privado y grupo. Codex y el bot editaron, reaccionaron y borraron la misma burbuja de prueba. Separación de temas cubierta con dobles. [1](PHASE_A_TELEGRAM_VOICE_MEDIA.md) | **Acreditar aislamiento de salida entre dos temas distintos de General en un supergrupo de pruebas con el bot.** El grupo disponible carecía de temas. No modificar un grupo para fabricar evidencia. |
| A-50 · A2A, canales entre agentes y conversaciones externas | Cerrado | Dos servicios Jarvis en un Mac intercambiaron pregunta y respuesta con enlace bilateral, aprobación por acción, identidad de agente y turno de origen exacto. Se rechazaron emisor ajeno, repetición, padre o turno incorrecto y respuesta tardía. La revocación impidió el ingreso siguiente. Los historiales y las herramientas no cambiaron. Telegram ya acreditó la ruta privada. [1](PHASE_A_TELEGRAM_VOICE_MEDIA.md) [2](PHASE_A_PRODUCT_COORDINATION.md) [3](PHASE_A_TARGETS.md) [4](../../src/jarvis_core/channel_catalog.py) [5](PHASE_A_AUTHENTICATED_EXCHANGE.md) [6](../../src/jarvis_core/agent_exchange.py) [7](../../src/jarvis_core/agent_messages.py) [8](../../src/jarvis_core/agent_link.py) [9](../../tests/test_agent_exchange_profiles.py) [10](../../tests/test_agent_exchange.py) [11](../../tests/test_agent_link.py) [12](../../native/JarvisDesktop/Tests/DesktopCoreTests/ServiceExchangeTests.swift) [13](../../native/JarvisDesktop/Tests/AppLayoutTests/ServiceExchangeSheetTests.swift) | Mismo usuario de macOS, perfiles aislados y cliente firmado. Texto de prueba, inferencia sintética y buzón en memoria. Sin transporte público ni pruebas en dos equipos. La cita a otro padre en Telegram sigue siendo ambigua. |

### A-51 a A-60

| Familia | Estado | Recorrido acreditado y fuentes | Pendiente o límite |
| --- | --- | --- | --- |
| A-51 · Registro, pairing, capacidades e invocación | Cerrado | Emparejamiento de dos perfiles en un Mac con TLS y huella, capacidades, despacho al nodo correcto y bloqueo tras revocar. [1](PHASE_A_REMOTE_NODES.md) | La red física se sigue solo en A-04. |
| A-52 · Cámara, pantalla, ubicación, avisos y archivos | Entorno | Foto con objetivo cubierto, ventana exacta, archivos en ambos sentidos, rechazo y caducidad sin efecto en el receptor. Bloqueo de ubicación sin permiso. Acuse del aviso por ID con doble. [1](PHASE_A_REMOTE_NODES.md) | **Con permisos del receptor, acreditar una ubicación válida sin publicar coordenadas y un aviso entregado por ID. Revocar cada permiso antes de la siguiente orden.** Un Mac basta para ambos. Si falta Localización, conservar diagnóstico y avanzar el aviso. El clic de A-79 es otro recorrido. |
| A-53 · Sesiones alojadas, pendientes y presencia | Cerrado | Registro y presencia de sesión anunciada, reconexión al mismo destino, tratamiento de trabajo pendiente y bloqueo por revocación en perfiles locales. [1](PHASE_A_REMOTE_NODES.md) | La cola tras pérdida de red física sigue en A-04. No se importó historial personal. |
| A-54 · Micrófono, PTT y activación por voz | Cerrado | Micrófono autorizado, dictado conservando el borrador y frase de activación local con descarte del prefijo. Sin envío automático del borrador. [1](PHASE_A_TELEGRAM_VOICE_MEDIA.md) [2](PHASE_A_TELEGRAM_VOICE_MEDIA_QUALIFICATION.json) | Escucha iniciada expresamente en primer plano. La escucha ambiental queda fuera de lo acreditado. |
| A-55 · STT, TTS, Talk y voz en tiempo real | Cerrado | Transcripción local, conversación de voz con dos respuestas escuchadas y WAV generado con Codex, abierto, escuchado y guardado con la misma huella. [1](PHASE_A_TELEGRAM_VOICE_MEDIA.md) [2](PHASE_A_TELEGRAM_VOICE_MEDIA_QUALIFICATION.json) [3](PHASE_A_TTS.md) | El fin por límite de turnos no demuestra parada manual en ese ensayo. Envío del WAV en A-48. |
| A-56 · Imágenes, PDF, documentos, video y adjuntos | Cerrado | Codex real interpretó PNG, PDF escaneado y muestras de vídeo. PDF de W3C con dos aprobaciones, SHA-256 y cita de página 1. [1](PHASE_A_MEDIA_VISUAL.md) [2](PHASE_A_PUBLIC_PDF.md) [3](qa/media-visual-native-20261107-y/SNAPSHOT.json) | Páginas y fotogramas seleccionados. Sin extrapolar a otros proveedores o formatos. |
| A-57 · Generación de imagen, música y video | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) [2](REA_OC26_MEDIA_CONTRACTS.md) | **Elegir explícitamente modalidades, motor de generación y condiciones de uso.** El análisis de medios y la síntesis del habla tienen otros criterios. |
| A-58 · Reproducción y acceso a recursos de medios | Cerrado | Vista previa y reproducción local, pausa, búsqueda y elección de salida. Desconexión de auriculares y protección frente al salto al altavoz. Guardado de WAV con huella. [1](PHASE_A_TELEGRAM_VOICE_MEDIA.md) [2](PHASE_A_TELEGRAM_VOICE_MEDIA_QUALIFICATION.json) [3](PHASE_A_TTS.md) | Dispositivos y corpus de la prueba en macOS. |
| A-59 · App macOS nativa bajo marca Jarvis | Cerrado | Aplicación SwiftUI en macOS, ventana, menú, atajo y ciclo del servicio. Conversación real, cancelación y recuperación en perfil de prueba. [1](PHASE_A_DISTRIBUTION_RESIDENT.md) [2](PHASE_A_SYSTEM_ASSISTANT.md) | La instalación habitual permanece intacta. La entrega se sigue en A-72. |
| A-60 · Gestión de sesiones, paneles y ajustes | Cerrado | J6 acreditó el aislamiento de chats. Codex real abrió cuatro chats en la misma ventana, enfocó el tercero y sustituyó solo el cuarto. Acuse, foco y revisión tras recuperar la ventana. Selección de portal por ID, 19 vistas del inspector y decisiones con Tab y Espacio en las tarjetas de tarea y flujo. [1](PHASE_A_SCREEN.md) [2](qa/product-background-native-20261107-j6/SNAPSHOT.json) [3](qa/relay-portales-reinicio-20261226.json) [4](qa/paso-2-codex-20261226.json) [5](qa/a60-paneles-20261230.json) | Solo el panel principal admite escritura. Se revisó la selección y el contenido visible de cada vista. Las operaciones internas de cada herramienta conservan su propio alcance. A-14, A-29 y A-64 se evalúan por separado. |

### A-61 a A-70

| Familia | Estado | Recorrido acreditado y fuentes | Pendiente o límite |
| --- | --- | --- | --- |
| A-61 · Widgets, canvas, dashboards y temas | Verificación | Orden, foco, tamaño, movimiento y revisión obsoleta con Codex. Claro, oscuro, rechazo y persistencia en ventana. Copia de widget y temas locales y de extensión por IPC. [1](PHASE_A_PRODUCT_COORDINATION.md) [2](PHASE_A_THEME.md) [3](qa/dashboard-codex-native-20261116.json) [4](qa/theme-codex-native-20261116.json) [5](qa/paso-2-codex-20261226.json) | **Verificar la importación de widgets en la ventana y en Ajustes los temas por selector, extensión y HTTPS público real con huella.** Presentadores dinámicos y paneles remotos quedan fuera del recorrido probado. |
| A-62 · Portales, apps MCP y vistas de plugins | Cerrado | Portal HTTP local abierto en WebKit, aislamiento de gestión, cierre y caducidad. Selección por ID y corte de lectura sin afectar al otro chat. App MCP acotada. [1](PHASE_A_PORTAL.md) [2](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) [3](qa/relay-portales-reinicio-20261226.json) | URL temporal de portador. WebSocket de lectura. Sin acreditar escritura bidireccional ni publicación externa. |
| A-63 · Proyectos, repositorios y worktrees | Cerrado | Repositorio Git de prueba, registro, worktree, cambios, inspección, snapshots y recuperación. Planes con revisión previa y protección de modificaciones ajenas. [1](PHASE_A_PRODUCT_COORDINATION.md) [2](PHASE_A_PRODUCT_COORDINATION_QUALIFICATION.json) | La adopción de una copia vinculada a una PR se sigue en A-64. |
| A-64 · Identidad GitHub, revisión y publicación | Entorno | GitHub y Codex reales, rama, archivo y apertura y edición de la PR #1. En la #2 hubo lectura, rechazo, una subida y descarga idéntica del PNG de 69 bytes. La PR se conservó. CI comprobó el acceso a una tarjeta sintética. [1](PHASE_A_PRODUCT_COORDINATION.md) [2](qa/a64-pr2-adjunto-20261227.json) [3](../../native/JarvisDesktop/Tests/AppLayoutTests/GitHubPublicationReviewTests.swift) | **Recorrer desde «Comprobar destino del adjunto» hasta la tarjeta con destino simulado. Para adopt_workspace y demás transiciones usar otro caso autorizado de QA con permisos mínimos.** La evidencia no identifica a la persona que aprobó ni confirma visibilidad pública. No repetir la subida ni editar la PR #2. Forks fuera de la prueba. |
| A-65 · Workboard, tareas y coordinación durables | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) [2](REA_OC28_PRODUCT_COORDINATION.md) | **Elegir la extensión de tablero y el modelo de asignación durable.** Las tareas programadas existentes tienen otro alcance. |
| A-66 · Reuniones, telefonía, correo y bitácora | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) [2](REA_OC28_PRODUCT_COORDINATION.md) | **Elegir integración, cuenta y permisos antes de incorporar reuniones, telefonía o correo.** El dictado local no autoriza captura ambiental. |
| A-67 · Workers, entornos, cloud sessions y escritorio remoto | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) [2](REA_OC28_PRODUCT_COORDINATION.md) | **Elegir entorno de trabajo remoto y límites de coste antes de crear recursos.** La delegación local ya está cubierta en A-20. |
| A-68 · CLI, TUI, ACP y clientes de automatización | Cerrado | Clientes CLI, TUI y ACP contra el servicio de QA con identidad, ámbitos, eventos y cancelación. Comprobaciones de rechazo en las entradas firmadas. [1](PHASE_A_PRODUCT_COORDINATION.md) [2](PHASE_A_PRODUCT_COORDINATION_QUALIFICATION.json) | Protocolo y operaciones admitidas por Jarvis, sin equivalencia de todos los comandos de OpenClaw. |
| A-69 · Onboarding, asistente de sistema y doctor | Cerrado | Bundle y perfil limpios, carpeta revisada, primera conversación con Codex real y consulta posterior a la cancelación. Doctor diagnosticó el índice y Recuperación preparó una copia íntegra. [1](PHASE_A_SYSTEM_ASSISTANT.md) | La corrección del diagnóstico se verificó con proveedor desconectado. Otras reparaciones requieren su propia evidencia. |
| A-70 · Logs, auditoría, actividad, métricas y límites | Verificación | PR #2, propuesta denegada identificada por run_id y decision_digest, approval_denied, cero publicaciones y limpieza confirmada. El motor local desactiva la telemetría antes de cargarlo. [1](PHASE_A_CORE_CLOSEOUT.md) [2](PHASE_A_PRODUCT_COORDINATION.md) [3](qa/a64-pr2-adjunto-20261227.json) [4](../../tests/test_local_embeddings.py) [5](PHASE_A_MEMORY_QUALIFICATION.json) | **Cotejar la traza saneada de un fallo tras el despacho, la consulta de cambios del asistente y la ausencia de tráfico de telemetría no solicitado en los procesos aplicables.** No atribuir decisiones a una persona a partir de una clave compartida por clientes. |

### A-71 a A-80

| Familia | Estado | Recorrido acreditado y fuentes | Pendiente o límite |
| --- | --- | --- | --- |
| A-71 · Backup, restauración, actualización y rollback | Cerrado | Respaldo y restauración, WAL, journals, archivos y reparación en copias. Propuestas con Codex, actualización local, reversión con arranque y retirada de la versión antigua protegida por revisión. [1](PHASE_A_RECOVERY_NATIVE_CLOSEOUT.json) [2](PHASE_A_RECONCILIATION_CLOSEOUT.json) [3](PHASE_A_REMOTE_NODES.md) [4](qa/a71-propuestas-nativas-20261227.json) [5](qa/a71-retirada-nativa-5c5deeb5.json) | Paquetes locales verificados. La distribución remota firmada es otra vía de entrega. |
| A-72 · Distribución, instalación y firma propias | Cerrado | Bundle autocontenido de CI 29b730c, firma ad hoc, perfil aislado y respuesta «4» con Codex real integrado. Se verificaron residencia, reapertura por atajo y cierre. [1](PHASE_A_DISTRIBUTION_RESIDENT.md) [2](PHASE_A_DISTRIBUTION_RESIDENT_QUALIFICATION.json) [3](PHASE_A_SYSTEM_ASSISTANT.md) | Entregar una versión al Mac habitual y activar Ítems de inicio son decisiones separadas. Distribución pública, actualización firmada, Developer ID y notarización pendientes. |
| A-73 · Defensas de red, contenido, archivos y abuso | Verificación | Contratos de destino y DNS mixto para PDF, límites de WebSocket, identidad de CLI, revocación del nodo, repetición en MCP y rutas de paquetes rechazadas. [1](PHASE_A_MAC_BROWSER_CLOSEOUT.md) [2](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) [3](PHASE_A_REMOTE_NODES.md) [4](PHASE_A_AUTOMATION_CLOSEOUT.md) [5](../../tests/test_pdf_transport.py) [6](../../tests/test_portal_websocket.py) [7](../../tests/test_product_client_service.py) [8](../../tests/test_device_node_model_effects.py) [9](../../tests/test_mcp_server.py) [10](../../tests/test_plugins.py) | **Documentar los casos restantes de contenido externo y abuso junto con sus controles legítimos, incluida la interfaz de plugins. No repetir las negativas enlazadas.** Enlazar pruebas ya existentes antes de cubrir huecos. No implica una certificación de seguridad. |
| A-74 · Clientes y nodos iOS/Android | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) | **iPhone aplazado por el dueño. Android sin seleccionar.** Los perfiles del mismo Mac no acreditan móviles. |
| A-75 · Linux, Windows, headless y hospedaje | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) | **Decidir plataformas, alojamiento y modo sin interfaz si se amplía la entrega.** La CI en Ubuntu no acredita un producto Linux. |
| A-76 · Claws, catálogo de agentes, authoring y add | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) [2](OPENCLAW_TOOL_CROSSWALK.md) | **Decidir si se adopta la incorporación de agentes del catálogo Claws.** Perfiles locales y habilidades no acreditan este catálogo. |
| A-77 · Advisor, autoreview, diffs y asistencia de decisión | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) [2](OPENCLAW_TOOL_CROSSWALK.md) | **Elegir asesor y revisión automática antes de habilitarlos.** La revisión de operaciones ya existente no delega la decisión a otro modelo. |
| A-78 · Importadores y migraciones externas | Sin elegir | Sin integración elegida. [1](PHASE_A_TARGETS.md) [2](REA_COVERAGE.json) | **Elegir formatos y orígenes de migración externa con datos de prueba.** El respaldo y la restauración propios se cerraron en A-71. |
| A-79 · Notificaciones, push, suspensión y reanudación | Entorno | Aviso real de macOS permitido y pulsado. La navegación regresó del chat B al A correcto. Se distinguió la acción del botón interno. [1](PHASE_A_PRODUCT_COORDINATION.md) [2](PHASE_A_PRODUCT_COORDINATION_QUALIFICATION.json) | **Con avisos autorizados, acreditar suspensión y reanudación sin duplicar la entrega ni el efecto, y bloqueo tras revocar el permiso.** El aviso del nodo remoto se valida por su identificador en A-52. |
| A-80 · Conectores individuales del catálogo | Cerrado | Telegram, único conector elegido, con bot real en privado y grupo y acciones acreditadas. El catálogo conserva la disposición de cada entrada. [1](PHASE_A_CONNECTOR_CATALOG.md) [2](PHASE_A_TELEGRAM_VOICE_MEDIA.md) [3](PHASE_A_TARGETS.md) | Las ampliaciones de Telegram se siguen en A-48 y A-49. Los otros 33 canales no se activan por inventariarlos. |

## Alcance de «base completa»

La petición vigente exige primero una variante propia funcional de la base completa de OpenClaw bajo nombre Jarvis y dentro de este repositorio. Mejoras adicionales y herramientas específicas del Jarvis anterior vienen después. Un kernel pequeño, un chat y contratos MCP no bastan.

**Archivos, exec/procesos, navegador, computadora, memoria, automatización, canales, nodos y voz son familias nativas de OpenClaw: su equivalente pertenece a esta base aunque también aparezca en Jarvis histórico.** Una integración particular del producto anterior puede seguir en fase B; la capacidad de referencia no se aplaza automáticamente.

Se construye con código y recursos propios; el clon externo es de lectura y no es dependencia, vendor ni runtime. El cliente solicitado es macOS SwiftUI con ventana, Dock, menú y atajo. Las superficies de referencia necesitan equivalencia funcional en esa app; copiar vistas/recursos o exigir encontrar una pestaña no cierra el requisito.

Conectores opcionales, plataformas y experimentos siguen inventariados. «Opcional de instalación» no equivale a «eliminado», y tampoco autoriza activarlo sin elección. Un hito limitado a macOS + Codex se denomina así: no paridad universal mientras queden entradas sin ensayar o diferencias sin resolver.

## Índice de la referencia por familia

Los estados de `catalogs` corresponden al inventario estático original.
Para evitar contar, por ejemplo, una ruta web de Ajustes como una segunda
app pendiente, este índice agrupa entradas por la función que hay que
contrastar en Jarvis. Es una guía de lectura. La coincidencia temática por sí
sola no acredita que parámetros, permisos, eventos o resultados coincidan.

- **554 métodos RPC.** Hay 527 descriptores repartidos en 121 grupos con
  nombre. Los otros 27 comparten el valor nulo en `handler_family`. Se
  localizan por prefijo, sin inventar un manejador de la referencia.
- **56 rutas.** Las 56 tienen familia de consulta. Las tres últimas se
  identificaron leyendo las vistas en la revisión fijada. Ver el detalle
  de [fuentes complementarias](#fuentes-complementarias-del-corte).
- **177 plugins.** Las 74 entradas incluidas, 100 oficiales externas y
  3 de solo fuente son del catálogo fijado. Se señalan 46 por afinidad
  con trabajos concretos. El resto conserva su disposición individual.
  Las 50 habilidades incluidas son referencias para A-44/A-45.
  Jarvis no importa en bloque esos paquetes.
- **34 canales.** Telegram es el único seleccionado. Los otros 33 siguen
  inventariados en A-80. El [lote OC-43](PHASE_A_AUTHENTICATED_EXCHANGE.md) estudia `a2a` para A-50 sin ejecutar la extensión.

<details>
<summary>Localizar las 554 entradas RPC y las rutas por sus identificadores en el JSON</summary>

| Familia candidata | Grupos de métodos | RPC | Rutas de la interfaz de referencia |
| --- | --- | ---: | --- |
| A-01, A-02, A-03, A-04, A-06 | `health`, `connect`, `attach`, `restart` | 8 | `connection`, `infrastructure` |
| A-02, A-11, A-70 | `commands`, `tools-catalog`, `tools-effective`, `tools-invoke` | 4 | — |
| A-05, A-28 | `config`, `storage` | 9 | `settings`, `config`, `advanced`, `labs` |
| A-06, A-69, A-70 | `doctor`, `wizard`, `system-agent`, `system-changes` | 22 | `systems`, `custodian` |
| A-10, A-30, A-38 | `exec-approvals`, `system-agent-approvals` | 6 | `approvals`, `secrets` |
| A-07, A-08, A-09, A-13, A-20 | `agent`, `chat`, `chat-abort`, `chat-send`, `sessions-abort`, `sessions-messaging` | 14 | `chat` |
| A-12, A-16 | `sessions-compact`, `sessions-rewind`, `sessions-recover` | 6 | — |
| A-14, A-16, A-17 | `sessions-read`, `sessions-subscriptions`, `sessions-create`, `sessions-mutations`, `sessions-delete`, `sessions-groups`, `sessions-title` | 28 | `sessions`, `new-session` |
| A-14, A-20, A-30, A-78 | `session-catalog`, `sessions-dispatch` | 9 | — |
| A-15, A-56, A-58 | `sessions-files`, `artifacts` | 9 | — |
| A-17, A-23, A-49, A-61, A-64 | `users` | 32 | `profile` |
| A-17, A-18 | `users-mentionable`, `mentions`, `sessions-sharing`, `session-discussion`, `session-observer-rpc`, `sessions-reactions` | 14 | — |
| A-18, A-20 | `task-suggestions`, `sessions-suggestions`, `session-companion-rpc`, `sessions-goal`, `presence`, `progress-card` | 17 | — |
| A-19, A-29 | `agents`, `agent-identity`, `agents-workspace`, `fs` | 12 | `agents`, `ai-agents` |
| A-21, A-22, A-23 | `models`, `models-auth-status`, `models-probe`, `models-auth-order`, `models-auth-login`, `usage` | 13 | `model-setup`, `model-providers`, `usage` |
| A-25, A-26, A-27, A-78 | `migrations`, `memory-search` | 6 | `memory`, `memory-import` |
| A-30, A-31 | `terminal`, `session-processes` | 9 | `terminal` |
| A-33 | `web-search` | 2 | `search` |
| A-36, A-37 | `computer` | 2 | `device-permissions` |
| A-39, A-40, A-41, A-62 | `mcp-app`, `mcp-auth-login`, `mcp-app-onboarding`, `mcp-app-extensions`, `mcp-events` | 21 | `apps`, `mcp` |
| A-42, A-43, A-62 | `plugins`, `plugins-mutations`, `plugins-control-ui`, `plugin-host-hooks` | 21 | `plugins`, `plugin-settings`, `plugin` |
| A-44, A-45 | `skills` | 42 | `skill-workshop`, `skills`, `skill-settings` |
| A-46, A-47 | `cron`, `hooks-status`, `native-hook-relay` | 14 | `automation`, `cron` |
| A-48, A-49, A-50, A-80 | `channels`, `channel-pairing`, `conversations`, `send`, `web` | 16 | `channels`, `communications` |
| A-51, A-52, A-53, A-74 | `nodes`, `devices`, `device-pair-setup`, `nodes-pending` | 31 | `devices`, `device` |
| A-54, A-55 | `voicewake`, `voicewake-routing`, `talk`, `talk-mode`, `tts` | 31 | `talk` |
| A-59, A-60, A-61, A-64 | `control-ui`, `ui-command` | 8 | `about` |
| A-61, A-62 | `themes`, `canvas`, `portals` | 12 | `dashboard`, `dashboards`, `appearance`, `portals`, `lobsterdex` |
| A-63 | `projects`, `worktrees`, `sessions-diff` | 16 | `worktrees` |
| A-64 | `tools-github`, `sessions-github`, `factory-github-proof` | 13 | — |
| A-65 | `board` | 9 | `workboard` |
| A-66 | `transcripts` | 5 | `meetings` |
| A-67 | `environments` | 15 | `cloud-workers` |
| A-70, A-73 | `diagnostics`, `logs`, `audit`, `session-activity-summary`, `debug-proxy` | 12 | `activity`, `debug`, `logs`, `security` |
| A-01, A-18, A-46 | `system` | 7 | — |
| A-71, A-72 | `backup`, `update`, `update-handoff-sentinel` | 10 | `updates` |
| A-76 | `claws`, `claws-drafts`, `claws-add` | 10 | `claws` |
| A-77 | `sessions-provider-review` | 1 | — |
| A-79 | `push`, `suspend` | 11 | `notifications` |
| A-10, A-30 | Prefijo `exec.approval.` | 7 | — |
| A-10, A-42 | Prefijo `plugin.approval.` | 4 | — |
| A-10, A-13 | Prefijo `approval.` | 3 | — |
| A-18, A-38 | Prefijo `question.` | 5 | — |
| A-38 | Prefijo `secrets.` | 7 | — |
| A-15, A-56, A-58 | Prefijo `assistant.media.` | 1 | — |

</details>

<details>
<summary>Identificadores de plugins relacionados con familias de la matriz</summary>

| Familia candidata | Referencias que conviene cotejar |
| --- | --- |
| A-04 | `bonjour` |
| A-10, A-38, A-73 | `onepassword`, `policy`, `vault` |
| A-11, A-19, A-20 | `agent-guidance`, `agentsapi`, `llm-task` |
| A-17 | `session-share` |
| A-21 | `codex` |
| A-24, A-25, A-26, A-27 | `active-memory`, `memory-core`, `memory-wiki`, `memory-lancedb` |
| A-32 | `code-mode-quickjs` |
| A-33 | `parallel`, `tavily`, `web-readability` |
| A-34, A-35 | `browser` |
| A-36, A-37 | `cua-computer` |
| A-39, A-40, A-41 | `mcp-events`, `mcp-relay` |
| A-50 | `a2a` |
| A-51, A-52, A-53 | `device-pair`, `file-transfer`, `geolocation` |
| A-54, A-55 | `talk-voice` |
| A-56 | `document-extract` |
| A-61, A-62 | `canvas` |
| A-64 | `github` |
| A-65 | `workboard` |
| A-66 | `facetime`, `imap`, `logbook`, `voice-call` |
| A-68 | `acpx`, `admin-http-rpc` |
| A-70 | `diagnostics-otel`, `diagnostics-prometheus` |
| A-75 | `linux-node` |
| A-77 | `advisor`, `autoreview`, `diffs`, `diffs-language-pack` |
| A-78 | `migrate-claude`, `migrate-hermes` |
| A-80 | `telegram` |

La función elegida en A-33 es la búsqueda sin clave con Parallel.
El identificador de Tavily se conserva por los ensayos de la bóveda.
NVIDIA permanece excluido. No se ejecutó ningún paquete de la referencia.

</details>

### Fuentes complementarias del corte

Se verificó la huella de E003 y se leyeron once archivos en el commit
fijado, sin modificar el clon. Los IDs E297–E307 de `evidence` en el
[JSON](OPENCLAW_BASELINE_PARITY.json) conservan ruta, revisión, URL,
blob, SHA-256 y límite de observación. El lote [OC-42](PHASE_A_CONVERSATION_EXPORT.md)
incluye E304, E305 y E307. Ninguna de estas lecturas acredita ejecución.

| Evidencia | Conducta de referencia | Consecuencia para Jarvis |
| --- | --- | --- |
| E297–E298 | `custodian` presenta la configuración y consulta los cambios cuando el servicio lo anuncia. | A-69 cubre el asistente probado. Cotejar la consulta de cambios con A-70 sin repetir el primer chat. |
| E299–E301 | `labs` reúne funciones experimentales y escribe ajustes mediante la configuración vigente. | A-05 orienta el control de cambios. Cada experimento conserva su decisión, incluido el modo de código A-32. |
| E302–E303 | `lobsterdex` es una colección visual ligada al tema y la marca. | A-61 es la familia afín. Registrar la diferencia visual sin importar mascotas ni recursos de OpenClaw. |
| E304–E305 y E307 | El chat completo se lee por páginas bajo permiso de sesión, con controles de rama y vigencia. Se genera Markdown con contenido visible, autor y hora disponibles. | A-15 exige además referencias válidas a adjuntos en Jarvis. Un respaldo de perfil y una lectura paginada por separado no producen ese archivo. |
| E306 | `transcripts.export` pertenece al archivo de reuniones. | A-66 sigue sin seleccionar. No condiciona la exportación de un chat. |

## Catálogos que no se pierden al simplificar

El [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md) identifica los 67 IDs base y los siete de runtime, con evidencia REA, equivalente en Jarvis y límites por entrada.

El JSON conserva individualmente las 554 filas RPC, los IDs core de herramientas, las 56 rutas de interfaz, 177 plugins con distribución/manifest/contratos y 34 canales. El descenso a cada handler/factory y variante está pendiente: un nombre no demuestra parámetros, permiso ni efecto.

Los canales externos necesitan fuente adicional fijada. Se distingue Codex elegido, NVIDIA excluido y proveedores no elegidos. Móviles, Linux/Windows/headless, servicios remotos, plugins opcionales y experimentos siguen visibles aunque falte hardware, cuenta o decisión.

Una diferencia requiere motivo, alcance y decisión explícita. Excluir no vuelve implementada una fila. Un botón deshabilitado que explica dependencia es honesto, pero no equivale a implementar el conector.

## Cierre de fase

- Revisar por partes cada familia, handler, factory y entrada de efecto con fuentes fijadas, hashes, evidencia REA pertinente e incógnitas; reconciliar nuevas capacidades descubiertas.
- Resolver A-01..A-80 y cada entrada aplicable de catálogo con implementación propia y recorrido real observable; ni inventario ni dobles certifican integración.
- Conectar proveedor elegido, herramientas nativas y transportes productivos a autoridad única; comprobar denegación/revocación inmediatamente antes del efecto por todas las entradas.
- Cualificar app nativa, CLI/API, servicio, estado/memoria, plugins/MCP, automatización, canales/nodos y medios con recursos aislados.
- Ensayar cancelación, caída/reinicio, recuperación, aislamiento, temporalidad, límites y efectos inciertos sin fallback oculto.
- Construcción y paquete propios reproducibles; firma/instalación verificadas y conversación E2E con backend propio.
- Capacidad opcional, experimento, cuenta no elegida o plataforma sin ensayo sigue pendiente o lleva diferencia explícita acordada; excluir no equivale a implementar.
- No afirmar paridad universal con entradas pendientes/excluidas. Sólo después de cerrar el alcance completo acordado integrar mejoras adicionales y herramientas históricas específicas de Jarvis.

Por capacidad se registra recorrido **entrada → identidad/ámbito → autorización → efecto → recibo/evento → persistencia → cierre**, separando fuente estática, REA, pruebas sintéticas e integración real. Debe cubrir denegación/revocación, cancelación, cambio de destino, caída/reinicio y efecto incierto cuando apliquen.

Cuenta/hardware o permisos que debe preparar el dueño son bloqueadores explícitos con paso mínimo requerido. El agente no concede esos permisos ni introduce credenciales. Mientras falte la prueba, el estado sigue pendiente.

## Infraestructura y material que no acreditan funciones

| Ámbito | Tratamiento |
| --- | --- |
| test, qa, fixtures y benchmarks | Infraestructura de verificación de referencia; no herramientas disponibles. Crear pruebas propias y caso productivo observable, sin copiar fixtures. |
| scripts, config, .github, deploy, Dockerfile y empaquetado | Construcción/CI/hospedaje; mecanismos propios y decisiones explícitas de plataformas, sin copiar pipeline ni ejecutar clon. |
| docs generados, SDK/codegen, schemas y assets | Fuentes de catálogo/contrato, no prueba runtime. No importar recursos gráficos ni implementación generada; generación propia verificable. |
| contribuciones, ejemplos, skills y extensiones sólo fuente | No inferir distribución/soporte de una carpeta. Manifiesto, dependencias, selección y prueba por entrada pendientes. |

Los inventarios históricos de Jarvis permanecen congelados. Este contrato añade la base OpenClaw: no reemplaza sus capacidades, no reactiva código retirado y no convierte la app instalada en la nueva variante.

## Próxima partición

Seguir el [único punto de reanudación](PHASE_A_BACKLOG.md#punto-de-reanudación)
y actualizar el criterio afectado con la evidencia que cambie su estado.

<details>
<summary>Historia del inventario y de la cualificación anterior al corte. Los recuentos de este apartado son históricos.</summary>

## Cualificación histórica — 4 de noviembre

Seguimiento del 4 de noviembre: la [CI completa de `46c10a1`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41890910372)
terminó **fallida**, con Swift como único paso fallido. Ubuntu aprobó 4062
pruebas Python (47 omitidas) y macOS 4109. Swift ejecutó 725 casos, una omisión
y siete fallos en cuatro métodos (213,929 s). El bundle y los restantes pasos
no convierten esos fallos en una cualificación aprobada.

La [comparación local con REA](qa/native-media-local-comparison-20261104/REA_SUMMARY.json)
conserva exactamente la misma identidad completa de fuentes: las 26 pruebas
reales pasaron en modo host sin Seatbelt, pero el control con Seatbelt volvió a
fallar con ocho afirmaciones. Ambos conservaron fuentes y cerraron grupo/cuota.
La diferencia observada es del aislamiento agregado local: no identifica una
regla concreta ni la causa de CI. Host mantiene cuota, plazo y recibo, pero
**no confina filesystem, red ni XPC**; no se presenta como sandbox.

El rápido de revisión 3 sí reconoció el marcador en la CI nueva, con callback
sin error y con resultados; el preciso devolvió `objc_missing_error` código 0,
con callback sin error ni resultados. Eso difiere del control Seatbelt físico,
donde el rápido devolvió Vision 8 (`VNErrorNotImplemented`). El Mac/SDK local
27.2 y CI macOS 27.0.1/SDK 27.0 difieren; la causa remota sigue sin atribuirse.
El selector optativo `predeterminado`/`27.2` del workflow focal ya tiene once
pruebas aprobadas (ocho nuevas), pero su ejecución remota 27.2 sigue pendiente.
La CI principal y la política OCR del producto no se han cambiado.

Pasaron 146 regresiones focales del supervisor en grupos de 89 y 57; los once
casos del selector se registran por separado, con sus propios árboles y recibos.
Son comprobaciones focales, no una suite completa ni aprobación del SHA futuro.
Se mantienen los fallos previos y la concesión IOSurface retirada por ineficaz.

[H](qa/product-background-native-20261104-h/SNAPSHOT.json) ya se ejecutó como
diagnóstico independiente. Un único run terminó conocido, limpio y sin
herramientas; B quedó vacío. El watcher falló su límite agregado: 263.399 frente
a 262.144 bytes. La UI observó inicialmente B vacío/desactivado durante A, pero
luego mostró A seleccionado sin retorno intencional del root; la causa sigue
sin resolver. El cierre GUI a los 492,207 s fue normal: seis identidades conocidas
ausentes, mismo lease libre y un desmontaje sin fuerza, sin señales/incidencias.
H **no está cualificado**. El metadato de dos cachés no cambió desde después del
arranque y antes del run; no acredita supresión universal al iniciar.

La [plantilla G](qa/product-background-native-20261104-g-template/SNAPSHOT.json)
permanece **NOEXEC**, sin cambios. Las suites completas siguen en CI y el dueño
autorizó el fallback local focal. Faltan la comparación remota 27.2 y la
cualificación completa/nativa. La fase A sigue abierta y B aplazada: **62 familias
parciales, 18 sin implementar y ninguna completa; REA 50 lotes y 216 rutas**.

Pausa de medios del 05/06-11-2026 ([checkpoint](PHASE_A_MEDIA_PAUSE_20261105.md),
[OC-29](REA_OC29_CODEX_CODE_MODE.md)): con Codex 0.163 los modelos del catálogo
imponen el modo de código y `media_inspect` acababa en `exec`. Desde `d937e55`
las herramientas de Jarvis van en el namespace sólo directo `jarvis_direct`, y
desde `67fbd6b` la respuesta del run excluye la narración `commentary`. El caso
nativo V pasó un PNG sintético con aprobación ligada y consumo de píxeles
acreditado. En ese checkpoint A-21 y A-56 seguían parciales y A-32
(modo de código) seguía sin implementar. El [caso Y](PHASE_A_MEDIA_VISUAL.md#caso-nativo-y)
amplía la evidencia visual a dos páginas raster de PDF y tres muestras
de vídeo con Codex oficial sobre la CI completa de `842e20c`. A-56 sigue parcial.

Cierre de A-21 del 06-11-2026 ([plan y recibos](PHASE_A_A21_QUALIFICATION_PLAN.md),
[OC-30](REA_OC30_A21_CODEX_CLOSURE.md)): con G1–G4 implementados y CI completa en verde,
los casos nativos W1, W2a+W2c y W3a+W3c acreditaron login oficial del dueño, catálogo,
herramienta ligada, cierre de sesión, continuidad tras reinicio, versión no admitida, CLI
ausente y desconexión a mitad de turno sin repetición. A-21 pasa a **completa con límites**:
una cuenta y un hogar Codex; la cuenta vencida con elección vigente no se ejerció en nativo
(el negativo fue el cierre de sesión) y el thread ajeno sólo tiene pruebas de contrato. Desde
aquí la matriz queda en **61 familias parciales, 18 sin implementar y una completa (A-21)**.
La fase A sigue abierta y B aplazada.

## Estado inicial y evidencia

El inventario inicial partió del núcleo Python con contratos sintéticos. El avance posterior se registra abajo sin alterar ese punto de partida. Las pruebas locales no certifican paridad productiva, memoria semántica ni TCC; la inferencia autenticada tiene evidencia propia separada.

El censo fijado abarca 59,267 archivos versionados y registra **554 filas RPC core / 122 familias de handler, 67 IDs de tools core, 56 rutas UI, 177 plugins y 34 canales**. Son declaraciones, no funciones verificadas; no agotan métodos/tools dinámicos de plugins/MCP/harness.

El catálogo fija 74 plugins incluidos en core, 100 externos oficiales y 3 sólo de checkout. Conserva distribución y contratos declarativos cuando hay manifiesto. Su presencia/activación por defecto en OpenClaw no habilita nada en Jarvis.

El método es lectura estática de catálogos, manifiestos y contratos fijados. **No se ejecutó OpenClaw ni se afirma revisión semántica de todo el árbol.** E001… son IDs locales de fuente con SHA-256 y blob Git, no Evidence IDs `ev_` de REA. La cobertura REA real permanece en [REA_COVERAGE.json](REA_COVERAGE.json). Cada lote debe ampliar evidencia sin confundir censo con exhaustividad.

La conexión elegida es Codex con ChatGPT por cliente/acceso oficiales. NVIDIA está excluido. Cualquier otro proveedor de inferencia, embedding, voz o generación requiere elección; no existe fallback oculto. No se lee `auth.json`, historial ni datos privados. El dueño escribe contraseñas, concede TCC y aprueba efectos reales.

## Avance parcial posterior al inventario inicial

El [recorrido inicial](BASELINE_VERTICAL_SLICE.md) acreditó conversación autenticada con Codex, cancelación y reinicio. El [avance conectado posterior](PHASE_A_TOOLS_MEMORY_MCP.md) añadió archivos, autoridad por operación, memoria léxica y MCP stdio. La [continuación de gestión](PHASE_A_MANAGEMENT.md) añade procesos aislados, agentes, skills, programador y ramas. La [continuación de canales, voz y web](PHASE_A_CHANNELS_VOICE_WEB.md) añade Telegram privado, vinculación explícita, voz local y lectura HTTPS; su cualificación posterior a los últimos ajustes sigue pendiente. **Ninguna de las 80 familias completas se declara cerrada.** La app anterior instalada no se reemplazó.

El [bloque de recuperación](PHASE_A_RECOVERY.md) registra el checkpoint `b8ce4bc`: 1585 pruebas Python, 162 nativas y CI en Ubuntu/macOS aprobados. Sus recorridos reales usan datos sintéticos y aprobaciones del dueño. REA 16 amplía la investigación de cierre y custodia; no cierra ninguna familia ni inicia la fase B. La [ampliación de activación](PHASE_A_ACTIVATION.md), checkpoint `1d378a6`, pasó 1754 pruebas Python, 175 nativas y CI; el dueño activó y abrió el perfil sintético con un servicio nuevo y cuenta desconectada. Ese checkpoint conservaba pendientes sus negativos y la reconciliación de memoria/canales, acreditados después en sus registros propios sin declarar completa la familia.

| Componente | Evidencia propia y límites |
| --- | --- |
| Estado SQLite y recuperación propios | Persistencia SQLite real con datos sintéticos: sesiones/mensajes/runs/eventos, transacciones, temporales RAM, límites y recuperación interrupted/unknown sin repetir efectos. La memoria semántica elegida tiene su incremento y evidencia separados. Pendiente: PostgreSQL, cifrado integral certificado, sharing/múltiples usuarios y migración de datos del dueño. Ramas/rewind conversacionales acotados se acreditan en el bloque de núcleo; no rewind de repositorios. |
| Servicio y JSON-RPC local por socket Unix | Sockets/procesos locales reales con contenido y proveedor sintéticos; token privado, límites, idempotencia de petición, errores, cancelación y cierre. La identidad firmada local se acredita en el bloque de núcleo. Pendiente: API completa de referencia, atestación Apple y acceso remoto productivo. |
| Adaptador oficial Codex app-server aislado | Acceso oficial e inferencia autenticada del recorrido inicial, reinicio y contexto propios acreditados. DynamicTools conectadas a Runtime único, protocolo/turno/IDs validados y resultados separados; pruebas subprocess propias. No se importan hilos ajenos. Pendiente: No paridad completa del harness, cuentas/uso/renovación completos ni todas las herramientas de referencia. Las herramientas builtin del proveedor permanecen desactivadas. |
| Cliente SwiftUI propio de desarrollo | Ventana/Dock/menú/atajo y conversación oficial reales del recorrido inicial. Nuevos paneles de herramientas, aprobación por operación, memoria/citas, MCP, sesiones, borradores y recibos con contratos de socket/DTO probados. Pendiente: No todas las vistas/funciones de referencia. El checkpoint inicial conservaba Python/Codex externos; el runtime autocontenido pasó después CI en 29b730c y se registra en P-DISTRIBUTION-RESIDENT, con recorrido nativo aprobado y trazable. No sustituye la app instalada ni acredita Developer ID/notarización pública. |
| Transportes y superficies MCP propias | Stdio y HTTP/SSE con selección explícita de protocolo; OAuth PKCE, recursos/prompts/plantillas y validación local de esquemas. Apps WebKit con puente limitado y relay loopback autenticado entran en la autoridad común. El [incremento de MCP/extensiones](PHASE_A_MCP_EXTENSIONS.md) tiene implementación propia y su [incremento elegido está cualificado](PHASE_A_MCP_EXTENSIONS_QUALIFICATION.json). No compatibilidad universal, sampling/tasks/MRTR ni capacidades de Apps no anunciadas. HOME privado no es sandbox OS. |
| Plugins declarativos y skills versionadas | Paquetes propios con hashes, CAS, instalación/actualización deshabilitadas, activación, reversión y retirada; recursos/prompts/skills/hooks conservados sin ejecutar código del paquete. Skills con argumentos, biblioteca de recursos congelados y versiones. Lecturas tardías revalidan ámbito y revisión; retirar agentes exige quitar sus plugins. Incremento elegido cualificado; [registro y límites](PHASE_A_MCP_EXTENSIONS_QUALIFICATION.json). No paquetes OpenClaw compatibles, workshop remoto completo ni soporte automático de los 177 conectores. |
| Programador, hooks y flujos propios | Calendario cron/IANA, heartbeat y wake durable, HMAC loopback y checkpoints con autoridad común. Ocho recorridos nativos elegidos verificados con Codex real, archivos/recibos, cliente HTTP independiente, revocación, suspensión, cancelación y reinicio desarmado. [Registro](PHASE_A_AUTOMATION_QUALIFICATION.json) y [cierre](PHASE_A_AUTOMATION_CLOSEOUT.md). Recorrido mínimo d474 con Codex real, Doctor y cierre verificados; producto idéntico en 1481983, cuya CI exacta 40877800263 pasó completa. Incremento elegido cualificado; familia amplia parcial. No daemon OS, despertar físico, endpoint Internet o paridad universal. |
| Herramientas de workspace y autoridad central | Filesystem real propio: listar/leer/escribir/editar/mkdir, raíz fijada, rutas privadas/enlaces rechazados, compare-and-swap de bytes, leases exactos de un uso y guard antes del efecto. Configuración privada transaccional con lock y merge. Exec/sandbox tiene avance separado de procesos. Parches UTF-8 estrictos y decisiones recordadas se amplían en el bloque Mac/navegador. Pendiente: parches binarios/modos Git, permisos universales y herramientas completas de referencia; no se cierran por estos contratos acotados. |
| Memoria local léxica con procedencia y citas de snapshot | SQLite real propio y temporales RAM, ámbito host por agente/workspace, búsqueda local FTS5 o lexical_scan explícita, revisiones/hashes/citas y generación invalidables; guardar/olvidar pasa por autoridad común. Copia explícita de ámbitos ampliada a imágenes frías WAL/journal compatibles, con revisión sin efectos y apertura autorizada separada. Cualificación acotada del incremento en PHASE_A_RECONCILIATION_CLOSEOUT.md. El [incremento local CPU](PHASE_A_MEMORY_INTELLIGENCE.md) implementa semántica/híbrida, indexación automática de notas aprobadas y recuperación revocable por turno; sus casos nativos autenticados y CI se registran aparte. Pendiente de la familia amplia: flush conversacional automático, motores/wiki opcionales, cifrado integral y migración de datos personales. |
| Telegram privado y vinculación explícita | Vinculación, suma y workspace_write tienen recorridos reales acotados anteriores. Reconciliación local de rutas restauradas ahora usa la autoridad central, recibos e incertidumbre sin replay; conserva sesión/historia y no conecta. Arrancar exige además prueba fresca por nonce/claim sólo en RAM; cambios de conexión/ruta/agente/workspace la invalidan y se descarta el primer segundo parcial de entrada. El cierre local del incremento está en PHASE_A_RECONCILIATION_CLOSEOUT.md. Pendiente: cualificación externa prolongada, grupos, adjuntos y otros canales; la lease local no acredita exclusividad externa. |
| Dictado y lectura locales de macOS | SpeechAnalyzer idioma exacto ya instalado en macOS 26 o posterior, legacy sólo con soporte local real, preparación/captura cancelables y borrador sin autoSend. Una frase es-ES real se añadió preservando BORRADOR BASE; reproducción sintética volvió a idle sin error visible. Pendiente: Resto de idiomas/dispositivos, denegación/revocación TCC real y matriz acústica. Sin wakeword, escucha permanente, llamadas ni voz continua. iPhone aplazado por el dueño. |
| Lectura HTTPS pública y extracción estática por URL | GET HTTPS público con aprobación, IP/DNS fijados y límites; suite Python de 1234 incluye las regresiones de cierre. Un GET real example.com completó HTTP 200 con contenido externo no verificado, sin JS ni seguimiento de enlaces. Búsqueda por motor elegido, JS/navegador y descarga guardada se reconstruyen en el bloque Mac/navegador. Su cierre GUI y servicios externos elegidos tienen evidencia separada; no hay acceso implícito a cuentas/cookies ni cualificación de sitios arbitrarios. |
| Cierre incompleto, propiedad retenida y retry explícito | Regresiones MCP/Codex/Telegram y servicio integradas en 1234 Python; supervisor nativo con dueño retenido, stop compartido, 35 s monotónicos y señales tras identidad/propiedad kernel. 129 nativas incluyen 12 lifecycle y teardown acotado de fixtures. Pendiente: No certifica árboles arbitrarios ni descendientes escapados. Identidad kernel inmediata más señal PID no es primitiva atómica de audit-token. El bloque de núcleo añade recuperación acotada del host propio; no certifica procesos arbitrarios ni recuperación universal. |
| Identidad local firmada y supervisión de caídas | Solicitudes Ed25519 ligadas a perfil/servidor/conexión/secuencia/cuerpo, admisión owner/read y revocación durable con CAS. Custodia flock heredada por hijos controlados; recuperación de socket muerto y supervisión nativa sin repetir runs ni abrir cuentas. GUI propia admitió/revocó cliente read y recuperó caída con Mantenimiento abierto. No es atestación Apple, aislamiento contra malware del mismo usuario ni acceso remoto. |
| Contexto, fork/rewind y operaciones durables | Compactación extractiva conserva petición inicial elegible, decisiones literales, recibos y steering como datos. Fork/rewind conservan origen y crean otra rama sin deshacer efectos ni transferir permisos, runs o hilo. CAS y catálogo de operaciones permiten consultar ACK perdido sin reenviar. GUI sintética compactó, continuó, bifurcó y abrió una rama desde un punto. No incluye proyectos/Git/worktrees, agrupación/colaboración completa ni rewind de repositorios. |
| Objetivos, hijos, presupuestos, cola y corrección | Uno a cuatro hijos por objetivo y un nivel, perfiles/revisiones exactos, sesiones separadas y autoridad independiente por efecto. Padre retenido hasta finalizadores/recibos SQL; cola espera cierre y bloquea predecesor incierto. Corrección oficial ligada a turno exacto sin retry. GUI sintética ejecutó dos hijos con escritura única comprobada por bytes/hash y probó cola/corrección. No acredita swarm distribuido, coste/tokens ni harness universal. |
| Parches, descarga guardada y PTY macOS propia | Código propio con hashes/CAS, rutas/descriptores fijados y recibo incierto ante publicación parcial; descarga nueva hasta 64 KiB. PTY con Seatbelt real, stdin, EOF canónico, resize, señales y custodia. Focal Python de 151 casos solapados. No atomicidad del patch completo, binarios/modos Git, shell arbitrario con fork o ejecución distribuida. [Contrato](PHASE_A_MAC_PATCH_PTY.md). |
| Broker nativo y permisos recordados | Host firmado reclama nonce/digest exactos y reconsulta la lease central antes del efecto. Decisiones por conversación o persistentes limitadas a cliente/agente/workspace/destino/acción, con revocación. Panel nativo y entrega efímera de imágenes al modelo, sin base64 en SQLite/historial. Los contratos no conceden TCC, atestación Apple ni permisos remotos; GUI integrada en el [cierre nuevo](PHASE_A_MAC_BROWSER_CLOSEOUT.md). |
| Observación y control propio del Mac | AX y ventana exacta ligada a PID/lanzamiento y CGWindowID, refs/snapshot, contenido/cursor/geometría y callback central. Frame de ventana JPEG en RAM con regiones protegidas tapadas; no archivo. 22 pruebas de componente/AppKit propio; no input AX entre procesos ni TCC real por ese hecho. Ambigüedad, permisos ausentes o AX incompleto retienen el efecto/frame. [Contrato](PHASE_A_MAC_AUTOMATION.md). |
| Navegador administrado y pestaña adjunta | WebKit no persistente con proxy CONNECT autenticado y destinos/DNS filtrados; mundo aislado, snapshot/ref/origen y lease exactos. Adjunta sólo el WebSocket/target declarados, sin listar otras pestañas o cookies. Búsqueda requiere motor elegido; descargas publican sólo por el workspace guardado. Focal de 13 casos: WebKit/HTTP/proxy reales y CDP de fixture. La red del navegador adjunto conserva su propia política; no adquiere el sandbox administrado. Cualificación Chrome/servicios externos y GUI integrada se registran aparte. |
| Distribución autocontenida y residencia de sesión | [CI exacta 29b730c](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41069453178) aprobada: runtime base completo incluido, pin del manifiesto en Info.plist firmado, traslado, MiniLM CPU, cliente Codex oficial sin cuenta y cierre por EOF. [Registro y límites](PHASE_A_DISTRIBUTION_RESIDENT_QUALIFICATION.json): recorrido nativo aprobado: respuesta real, residencia, reapertura y cierre sin procesos retenidos; no Login Item real, macOS 14, Developer ID/notarización ni actualización pública cualificados. MCP externos pueden requerir programas/runtimes propios. No cierra ninguna familia amplia. |
| Producto, sesiones y coordinación locales | [Contrato](PHASE_A_PRODUCT_COORDINATION.md), [registro por checkpoint](PHASE_A_PRODUCT_COORDINATION_QUALIFICATION.json) y [fuentes OC28](REA_OC28_PRODUCT_COORDINATION.md). [CI exacta `2c8259de`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41842491175) aprobada: 3980 Python Ubuntu (47 omitidas), 4027 macOS y 710 Swift (1 omitida, 0 fallos), 25 casos nuevos del exportador, paquetes y bundle. Se conservan clientes, dos lecturas GitHub sin publicación, diez planes Git, preguntas simultáneas, paneles y sugerencias. La QA de octubre acredita clic OS B→A y aviso revisión 3→4, sin replay. D falló en la admisión de metadatos y cerró por recuperación GUI; E observó A=1/1 y B=0/0 antes/después, pero su único run terminó sin pregunta ni herramientas. E cerró normalmente y desmontó su cuota sin fuerza. F observó B durante A real, pero terminó por el sublímite del proveedor. La CI actual46c10a1 falló en Swift; el host local pasó26 y el control Seatbelt falló, sin atribuir la causa remota. H cerró normalmente pero sigue diagnóstico parcial por el watcher y selección GUI no explicada. G queda NOEXEC intacto. Falta un recorrido completo con cierre normal; el intento original de seis etapas permanece parcial. Ninguna familia amplia se declara completa. |


El incremento de producto conserva los fallos y la custodia de cada intento: 57f3a631 recurrió a fallback tras un hash malformado del harness; el probe 6cef observó Cmd-Q normal, un primer desmontaje false y un segundo normal correcto. El resultado incierto inicial se conserva. La corrección de esquemas y superficie oscura de 6cef y la excepción estricta del helper QA de `4686f25` cuentan ahora con CI exacta aprobada y los positivos nativos acotados descritos arriba. El fallo previo UNErrorDomain1 sigue conservado y su causa no está establecida. El intento de `4686f25` no acreditaba un clic OS; el dueño confirmó después el uso interno de «Ver chat». La nueva QA `1b0a7ead` sí acredita el clic físico del aviso mediante su confirmación y la UI B→A, con un recibo separado. Ese positivo no reescribe los fallos ni acredita las variantes amplias.

La [continuación de recuperación](PHASE_A_RECOVERY_COMPLETION.md) implementa variantes WAL ausente/vacío/cabecera, journals compatibles, archivos/artefactos de workspace, reparaciones FTS/prefijo WAL y actualización/rollback locales. Conserva originales, usa una copia verificada actual y esquemas compatibles para versiones, y publica nuevos destinos para reparación/restauración. Los tests de motor y host usan decisiones sintéticas. Los recorridos GUI autorizados/delegados y la matriz finita de variantes y negativas están acreditados en PHASE_A_RECOVERY_NATIVE_CLOSEOUT.md; quedan la distribución completa y los escenarios adicionales especificados en P-RECOVERY.remaining. A-71 no se declara cerrada.

REA registra **76 lotes estáticos con 322 rutas TS/JS únicas** seleccionadas. OC-32 a OC-35 cubren gateway, superficies, nodos y conectores. OC-36 y OC-37 añaden 17 lotes para el cruce de herramientas. [OC29](REA_OC29_CODEX_CODE_MODE.md) añade el modo de código del arnés Codex, [OC30](REA_OC30_A21_CODEX_CLOSURE.md) su login, cuenta, catálogo, versión y reanudación para cerrar A-21 y [OC31](REA_OC31_A23_CODEX_USAGE_LIMITS.md) uso, límites, errores de cuota y cuenta para A-23. La unión deduplica rutas y excluye manifiestos. [OC28](REA_OC28_PRODUCT_COORDINATION.md) añade tres particiones de cinco fuentes, 15 blobs exactos y 182.916 bytes, con [manifiesto](REA_OC28_SOURCE_MANIFEST.json), hashes y Evidence IDs padre/resumen conservados en [REA_COVERAGE.json](REA_COVERAGE.json). El estado global sigue parcial y ninguna ejecución de OpenClaw fue observada. Los checkpoints históricos conservan sus cifras propias. El snapshot actual reconcilia las 80 filas en **66 familias parciales, 12 sin implementar y dos cualificadas con límites (A-21 y A-23)**. La fase A sigue abierta y B no se inicia.

El [cierre integrado de núcleo y sesiones](PHASE_A_CORE_CLOSEOUT.md) reúne los
contratos de [servicio](PHASE_A_CORE_SERVICE.md), [sesiones](PHASE_A_CORE_SESSIONS.md)
y [coordinación](PHASE_A_CORE_DELEGATION.md), **2540 pruebas Python y 332 Swift**
aprobadas en los controles completos, nueve decisiones nativas delegadas en
un perfil sintético propio y recuperación de caída. Sockets, procesos, SQLite
y archivos son reales; el proveedor de esta cualificación es un peer propio
sintético, sin repetir inferencia autenticada de ChatGPT ni acceder a datos del
dueño. El registro distingue la recuperación automática —sin iniciar SDK ni
repetir acciones— de la reapertura explícita de la app. Este cierre acotado no
reabre los contratos finitos previos de recuperación/activación/memoria/canales
ni cierra sus familias amplias. Fase A sigue abierta y fase B no iniciada.

El [incremento actual Mac/navegador](PHASE_A_MAC_BROWSER_CLOSEOUT.md) reúne
parches/PTY, decisiones recordadas, broker nativo firmado, observación/acciones AX
y navegador WebKit/pestaña adjunta. La implementación y las pruebas de componentes
están separadas de la cualificación GUI, los permisos TCC y los controles globales,
que registra ese cierre. Los focales de 151 Python, 22 Mac y 13 navegador se solapan;
no se suman como un nuevo total integrado ni se presentan como gestos de usuario.
Los fixtures HTTP locales llevan una excepción explícita de prueba. El input CG
sin postcondición releída permanece incierto, y el navegador adjunto no hereda la
política de red del perfil administrado. La búsqueda no elige proveedor oculto.
Los cierres anteriores de núcleo, recuperación, activación, copia y reconciliación
se conservan. La fase A amplia y sus familias siguen abiertas; B no se inicia.

La [continuación de reconciliación](PHASE_A_RECONCILIATION_CLOSEOUT.md) distingue
contratos implementados, regresiones sintéticas y cualificación GUI final:
copia de memoria sobre familias frías íntegras, rutas locales y vinculación fresca
separada del arranque. El núcleo de activación se conserva; sus negativos y el
plazo nativo de las decisiones se amplían sin renovar la autoridad. Ninguna fila
se declara completa por ese cierre acotado ni por un test aislado.

La [decisión de destinos](PHASE_A_TARGETS.md) fija macOS como entrega inicial, aplaza iPhone y elige Telegram como primer canal externo. No acredita plataformas o conectores pendientes.

El checkpoint histórico de las partes REA 10–13 alcanzó trece lotes y 56 rutas TS/JS únicas seleccionadas. Aplicación parcial en las partes 10, 11 y 13; complete sólo dentro del artefacto de la parte 12; semántica unknown en las cuatro. La parte 13 estudió fronteras de respaldo/restauración y propiedad de mantenimiento antes de implementar esas funciones en Jarvis. OC-19/20 añaden lectura de prefijo WAL, archivos y activación de versiones, sin ejecutar ni incorporar el runtime de la referencia. No equivale a revisión global.

El [cierre nativo de recuperación e incidencias](PHASE_A_RECOVERY_NATIVE_CLOSEOUT.md)
completa la matriz finita de variantes y negativas, con modo local de recuperación,
arranque aislado y tarjetas persistentes sin tickets reutilizados tras desconexión.
Los registros distinguen decisiones sintéticas, reales y delegadas; no cierran
la fase A ni la distribución.

</details>
