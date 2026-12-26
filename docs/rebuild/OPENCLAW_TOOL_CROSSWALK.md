# Cruce de herramientas OpenClaw y Jarvis

Referencia fijada: OpenClaw `1e3ff306abaff29f03e7668d53b01c07f10294ac`.
El catálogo E002 define 67 IDs base y siete IDs adicionales de runtime.
Cada fila identifica la entrada de Jarvis, su ámbito y el límite comprobable.
Los nombres de OpenClaw son identificadores de referencia, incluso cuando
Jarvis usa otro nombre o expone la función mediante un control del dueño.

**Disponible** indica que Jarvis tiene un recorrido para el uso seleccionado.
**Parcial** indica que faltan acciones, destinos, variantes o cualificación
de la familia amplia. **Decisión** indica una función opcional o una integración
sin proveedor elegido. **Aplazada** conserva la decisión del dueño sobre móvil.
Una prueba sintética registra su contrato y no sustituye un recorrido con
hardware, cuentas o TCC. Los lotes enlazan fuentes y huellas estáticas en
[REA_COVERAGE.json](REA_COVERAGE.json). Ningún lote ejecutó OpenClaw.

## 67 IDs base

| ID de referencia | REA | Estado | Entrada de Jarvis y límite |
| --- | --- | --- | --- |
| `agents_list` | OC-36B | Disponible | `agents_available` devuelve perfiles, IDs y revisiones para delegación. |
| `agents_wait` | OC-36B, OC-38A, OC-40A | Disponible | El dueño firmado puede esperar un objetivo exacto desde otro turno del mismo chat privado y persistente. Con presupuesto, el mensaje y la tarea de fondo tienen reservas independientes. `agents_delegate` requiere aprobación nueva por el importe exacto. El plazo y la cancelación terminan la espera y conservan el objetivo. Si el consumo queda sin confirmar se bloquean nuevos despachos facturables. [Codex real](PHASE_A_A20_NATIVE.md#presupuesto-y-cesión-al-hijo-con-codex) confirmó el reparto, la relectura sin duplicar al hijo y el bloqueo con uso incierto. [Reparto y límites](PHASE_A_CORE_DELEGATION.md#delegación-en-segundo-plano-con-presupuesto) |
| `apply_patch` | OC-22A, OC-40I | Disponible | `workspace_patch`, diff UTF-8 con huellas, [parches por rango de bytes](PHASE_A_MAC_PATCH_PTY.md) y cambio del permiso de ejecución en una operación independiente. Sin formato Git binario comprimido. |
| `ask_user` | OC-36G | Disponible | `request_user_input` abre una pregunta nativa estructurada; respuesta efímera sin permiso implícito. |
| `automations` | OC-25A/B/C, OC-36G, OC-38B, OC-40B, OC-40L | Disponible | `schedule_continuation` programa un turno único en el mismo chat privado. `next_check` propone rearmar la misma tarea desde su ocurrencia activa. Cada operación exige aprobación nueva y el rearme sólo se guarda al terminar con resultado conocido y limpieza confirmada. [Codex real](PHASE_A_AUTOMATION.md#cualificación-con-codex-real-por-ipc-firmado) acreditó el vencimiento, el rearme y la persistencia. [Gestión del chat](PHASE_A_AUTOMATION.md#gestión-de-tareas-privadas-desde-el-chat) añade consultas e historial, programación periódica, edición, pausa, reactivación, ejecución y retirada. Incluye secuencias privadas de 2 a 16 pasos con pausa y control de revisión. Queda QA real de las acciones nuevas. |
| `browser` | OC-22C, OC-37F, OC-38C, OC-38D, OC-39S, OC-39T, OC-40C | Disponible | Apertura, conexión CDP, observación, navegación, historial, búsqueda y descarga. Carga de un archivo del workspace y lotes de hasta ocho acciones en WebKit y CDP. Respuesta a un diálogo del marco principal en WebKit o en una pestaña Chrome/CDP vinculada, con aprobación nueva del clic, mensaje y decisión. El relay acreditado con Codex real añade navegación del mismo origen y descarga por el proxy. Falta probar estas dos operaciones en Chrome real. |
| `canvas` | OC-37G, OC-38E | Disponible | `canvas` muestra, navega y oculta una ventana WebKit de HTTPS público en un nodo Mac admitido. Cada orden requiere aprobación en el chat y en el nodo. La referencia queda ligada al chat, a la conexión y al ciclo de revisiones de la ventana. La prueba física en dos Macs sigue abierta. |
| `code_execution` | OC-29, OC-36A | Decisión | A-32. Llamadas directas de Jarvis y procesos confinados. El modo compuesto experimental sigue pendiente de elección. |
| `computer` | OC-22B1/B2, OC-37F, OC-38F | Disponible | `desktop_resolve`, `desktop_windows`, `desktop_observe` y `desktop_action` controlan superficies macOS. `desktop_sequence` y `desktop_record_action` registran y reproducen hasta ocho acciones AX verificadas en una ventana. El dueño revisa el plan exacto y el trabajador comprueba destino, foco y estado antes de cada paso. [Codex real](PHASE_A_MAC_AUTOMATION.md#cualificación-de-secuencias-con-codex-real) acreditó grabación, reproducción, rechazo por cambio de ventana o foco y revocación entre pasos. |
| `conversations_list` | OC-36G | Disponible | `conversations_list` enumera rutas activas de Telegram para el dueño que las autorizó, con referencias opacas y tipo de chat. |
| `conversations_send` | OC-36G | Disponible | `conversations_send` envía texto directo a una ruta Telegram activa, con aprobación nueva del destino y del texto exactos. El acuse de Telegram se registra como reporte externo. |
| `conversations_turn` | OC-36G, OC-38G | Disponible | `conversations_turn` envía texto aprobado a una ruta Telegram activa y devuelve al turno de origen la primera respuesta textual que coincide con el mensaje confirmado, el destino y el remitente admitido. Las respuestas tardías y los demás mensajes siguen su recorrido habitual. [Prueba con bot real](PHASE_A_TELEGRAM_VOICE_MEDIA.md#prueba-con-bot-real) |
| `create_goal` | OC-36B | Disponible | `create_goal` crea un objetivo durable para el chat privado del dueño con aprobación nueva. Es independiente de los objetivos de delegación. |
| `dashboard` | OC-36F, OC-38H, OC-40K | Disponible | `publish_panel` publica paneles declarativos y `dashboard_read` devuelve su estructura. `dashboard` crea, ordena y enfoca pestañas y mueve o redimensiona widgets con aprobación nueva y revisión exacta. También importa copias de widgets JSON desde extensiones locales habilitadas tras revisar sus huellas. [Codex real y REA](PHASE_A_PRODUCT_COORDINATION.md#cualificación-del-dashboard-con-codex-real) acreditaron el recorrido del panel nativo. A-61 conserva pendiente la equivalencia productiva amplia. |
| `decision_evaluate` | OC-36F | Decisión | A-77. Revisión explícita mediante preguntas y aprobaciones propias. Evaluador experimental de referencia pendiente. |
| `dismiss_task` | OC-36F | Disponible | `dismiss_task` retira la tarjeta de sugerencias de la ejecución actual con ID y revisión; también existe el botón del dueño. |
| `edit` | OC-22A, OC-37A | Disponible | `workspace_edit` aplica un reemplazo único ligado a la huella del archivo y a la aprobación. |
| `exec` | OC-22A, OC-37B | Disponible | `process_run` usa argv y confinamiento disponible, con límites y recibo. |
| `gateway` | OC-33A/B, OC-37E, OC-38I, OC-38J, OC-40U, OC-40V, OC-40W, OC-40X, OC-40Y, OC-40Z | Parcial | `gateway_config` consulta la configuración pública y su esquema por ruta. `gateway` reinicia el listener TLS de nodos o completa la limpieza de su custodia de red retenida, con aprobación nueva. Los controles firmados del dueño cubren ambos efectos y `gateway.update.review/apply` aplica una versión local con respaldo verificado. `gateway.update.retained` y `gateway.update.retire.review/apply` retiran una copia antigua tras comprobar su procedencia, el perfil y los dos paquetes protegidos. `restart_service` solicita el reinicio completo del hijo local. Tras el cierre del turno el supervisor nativo exige confirmación e identidad del sucesor. `update_local` y `rollback_local` proponen el cambio desde el chat. El dueño selecciona el destino y el respaldo, revisa el paquete y autoriza el efecto por separado. Se verificaron la [retirada y la reversión en macOS](PHASE_A_REMOTE_NODES.md#comprobación-nativa-de-la-retirada). Quedan la distribución remota firmada y las pruebas de reinicio y propuestas con Codex real. |
| `get_goal` | OC-36B | Disponible | `get_goal` consulta el objetivo durable del chat actual. `goals_status` consulta aparte el objetivo de delegación de la ejecución. |
| `github_identity_status` | OC-28C | Disponible | `github_connection` muestra identidad pública y repositorio elegidos, con credencial fuera de la respuesta. |
| `github_publish` | OC-28C, OC-38K, OC-38L, OC-40J, OC-41A | Parcial | `github_publish` abre una PR, crea una rama explícita, publica archivos seleccionados y gestiona PR existentes del mismo repositorio con aprobación nueva. GitHub y Codex reales acreditaron rama, archivo exacto y apertura y edición de una PR. `adopt_workspace` vincula una copia local registrada tras revisión de la PR, rama y commit. [`upload_evidence`](PHASE_A_PRODUCT_COORDINATION.md#subir-un-adjunto-nativo-de-github) permite subir un adjunto con aprobación distinta de la edición. Quedan la prueba real del vínculo, la subida y otras transiciones de PR. [Evidencia](PHASE_A_PRODUCT_COORDINATION.md#verificación-con-github-y-codex-reales) |
| `image_generate` | OC-36I | Decisión | A-57. Falta elegir proveedor de generación. `media_inspect` analiza imágenes adjuntas. |
| `ls` | OC-37A | Disponible | `workspace_list` pagina un directorio; `workspace_glob` busca nombres en el árbol admitido. |
| `memory_get` | OC-23A/C, OC-37H | Disponible | `memory_get` resuelve citas exactas de `memory_recall` en el ámbito activo. Verifica el fragmento local; la lectura por ruta y el corpus wiki quedan fuera de este contrato. |
| `memory_search` | OC-23A/B/C/D | Disponible | `memory_recall` con modos léxico, semántico local e híbrido, sujeto a política de memoria. |
| `message` | OC-26A, OC-36G, OC-38M, OC-38N | Parcial | `message_targets` y `message_history` devuelven referencias acotadas de Telegram. `message` envía texto, respuestas, encuestas anónimas y adjuntos, y opera sobre mensajes conocidos. Codex y un bot real acreditaron edición, reacción y borrado en el privado. Admite temas adicionales de salida revisados por el dueño. Admite `send_tts` para un WAV local verificado. Otros canales requieren elección. [Evidencia](PHASE_A_TELEGRAM_VOICE_MEDIA.md#verificación-de-message-en-telegram-real) |
| `mobile_ui` | OC-34A, OC-37F | Aplazada | A-74. Cliente móvil aplazado; las superficies del Mac tienen su propio recorrido. |
| `music_generate` | OC-36I | Decisión | A-57. La reproducción de audio local cubre adjuntos, generación pendiente de proveedor. |
| `nodes` | OC-32A/B, OC-37E, OC-38O, OC-38P, OC-41B, OC-41C | Parcial | `nodes_status` lista nodos y `node_describe` devuelve destinos opacos para una sesión conectada. `nodes` usa esos destinos para una foto, un fotograma, ubicación y archivos en ambos sentidos. Cada orden exige aprobación en el chat y en el nodo. [`node_notify`](PHASE_A_REMOTE_NODES.md#avisos-del-nodo-mac-y-comprobación-de-entrega) revalida el destino, permiso y orden. El nodo solo informa de entrega si observa el ID exacto. Falta comprobar el aviso real. Dos perfiles de un Mac acreditaron por IPC del anfitrión una foto real y un cuadro de una ventana exacta. Ubicación devolvió un fallo sin coordenadas. El [diagnóstico local](PHASE_A_REMOTE_NODES.md#diagnóstico-de-ubicación-en-el-mac-que-recibe-la-solicitud) distingue el permiso, el plazo, la muestra y el fallo del servicio con un gestor sintético. Quedan la lectura positiva y las pruebas entre dos Macs físicos. [Evidencia](PHASE_A_REMOTE_NODES.md#sensores-nativos-entre-perfiles) |
| `openclaw` | OC-36B, OC-38Q, OC-38R | Parcial | `jarvis_setup` guía al dueño desde el chat al Asistente del sistema de Jarvis. La carpeta de trabajo predeterminada exige aprobación firmada. Doctor y Recuperación diagnostican y preparan una copia reparada con revisión propia. La instalación limpia con una cuenta real y las variantes amplias de A-69 siguen pendientes. |
| `pdf` | OC-26C, OC-36H, OC-38S, OC-38T | Parcial | `pdf` descarga un PDF desde una URL HTTPS pública exacta con aprobación nueva y guarda su identidad en el chat. Con Codex real se cotejaron los bytes y el SHA-256 de un PDF de W3C, y `media_inspect` citó la página 1 tras otra aprobación. Y acredita dos páginas de un adjunto local. Queda el PDF nativo en otros proveedores. [Evidencia](PHASE_A_PUBLIC_PDF.md#verificación-con-un-pdf-público-y-codex-real) |
| `personal_instructions` | OC-36E | Disponible | Instrucciones del agente visibles en Ajustes; `personal_instructions` aplica un reemplazo con revisión exacta y aprobación nueva. |
| `plugins` | OC24E/F, OC-36E, OC-38U, OC-38V | Parcial | El panel de Jarvis acreditó consulta, descarga, instalación, configuración, actualización, reversión y retirada de una extensión declarativa con un catálogo HTTPS público de QA y el transporte de producción. Quedan ClawHub, npm y extensiones ejecutables. [Evidencia](PHASE_A_PLUGIN_CATALOG.md#verificación-con-https-público-y-transporte-de-producción) |
| `portal` | OC24C, OC-36F, OC-38W, OC-38X, OC-40E, OC-40M, OC-40R | Parcial | `portal` y los controles nativos abren, listan y cierran enlaces temporales a un GET de loopback aprobado para la sesión. WebKit y el servicio HTTP de prueba acreditaron el destino exacto, el aislamiento del control firmado, el cierre y la caducidad. Añade una vista estática de hasta ocho recursos CSS, PNG o JPEG y cuatro redirecciones locales aprobadas en orden. Incluye un [flujo WebSocket de texto](PHASE_A_PORTAL.md#texto-en-vivo) de solo lectura. El [listado](PHASE_A_PORTAL.md#portales-con-el-mismo-destino) conserva los identificadores de destinos idénticos. Codex eligió el segundo y el cierre de su emisión conservó la del otro chat. Quedan el canal bidireccional, las aplicaciones dinámicas y los destinos remotos. |
| `presence` | OC-28A, OC-32A | Disponible | `report_presence` informa estado del run con revisión y vencimiento. El registro de nodos tiene presencia propia. |
| `process` | OC-22A, OC-37B | Disponible | `process_poll`, `process_send`, `process_stop`, `process_resize` y `process_signal` en el ámbito del proceso. |
| `progress_card` | OC-28A, OC-36G | Disponible | `report_progress` publica progreso y estado del run; la vista nativa conserva revisiones y terminalidad. |
| `read` | OC-37A | Disponible | `workspace_read` lee UTF-8 de la carpeta admitida con límites de tamaño e identidad. Con `metadata_only` devuelve tamaño, huella y permisos sin exponer el contenido de un binario. |
| `screen` | OC-34A, OC-38Y, OC-38Z, OC-40S | Parcial | `screen` dispone la ventana vinculada al chat. La CI macOS verificó dos paneles apilados, foco, navegación, cierre y acuse del controlador exacto, con rechazo al activar otra ventana. Los cambios exigen aprobación nueva. Se amplía a cuatro paneles con acoplamiento a la derecha o abajo y al inspector completo de 19 superficies con posición revisada y acuse v3. Permite [seleccionar un portal](PHASE_A_SCREEN.md#selección-de-un-portal-del-chat) por su identificador con acuse v4, sin abrirlo. El caso por IPC distingue dos enlaces idénticos en A y conserva la emisión de B. Codex real seleccionó el enlace por IPC con un receptor sintético. Queda combinarlo con la ventana nativa. [Cualificación](PHASE_A_SCREEN.md#cualificación-de-la-ventana-nativa) |
| `secrets` | OC-36E, OC-39A, OC-39B | Parcial | Almacén cifrado con referencias opacas para GitHub, Telegram y Tavily. La CI acreditó el campo de desbloqueo, reinicio bloqueado, revocación antes del siguiente despacho de Tavily y recibos sin secretos. Quedan los recorridos con cuentas reales, otros orígenes y la cualificación amplia de A-38. [Cualificación](PHASE_A_SECRETS.md#cualificación-de-la-bóveda-local) |
| `session_status` | OC-36C | Disponible | `session_status` muestra el estado y la revisión del agente del chat actual, y metadatos acotados de hijas admisibles. |
| `sessions` | OC-36D, OC-39C, OC-39D, OC-40D, OC-40O, OC-40P, OC-40Q | Parcial | `sessions` lista metadatos propios, fija o agrupa hasta ocho sesiones en un lote atómico y asigna responsables. Codex real por IPC firmado confirmó lote, asignación sin acceso al historial, persistencia y rechazo de revisiones obsoletas. Añade orden explícito, política de fijación, adhesión revisada y creación de chat vacío en una carpeta propia o árbol Git registrado. El dueño puede [previsualizar el contexto](PHASE_A_CORE_SESSIONS.md#vista-previa-del-contexto) y [revisar una síntesis](PHASE_A_CORE_SESSIONS.md#síntesis-opcional-y-presupuesto-del-turno) mediante IPC nativo, sin ofrecer esas acciones al modelo. Se verificó con Codex la síntesis tras reiniciar el servicio por IPC firmado. Quedan otros campos, las nuevas operaciones de grupo y la comprobación en la interfaz. [Cualificación](PHASE_A_SESSIONS.md#cualificación-con-codex-real-por-ipc-firmado) |
| `sessions_create` | OC-36D | Disponible | `sessions_create` crea una hija vacía en el mismo ámbito con aprobación nueva, sin copiar historial ni miembros. |
| `sessions_history` | OC-36C | Disponible | `sessions_history` pagina texto de la conversación actual y recorta cada fragmento. |
| `sessions_list` | OC-36C | Disponible | `sessions_list` enumera el chat actual y metadatos de hijas con audiencia compatible. |
| `sessions_search` | OC-36C | Disponible | `sessions_search` busca texto literal entre los 100 mensajes más recientes del chat actual. |
| `sessions_send` | OC-36D, OC-39E, OC-39F | Parcial | `sessions_send` inicia, guía o continúa un turno privado con aprobación nueva. La CI comprobó las tres operaciones, la reanudación única y los resultados correlacionados después de reabrir el perfil. Quedan la pausa del proveedor, Codex real y destinos externos. `agent_message_send` mantiene el buzón local. [Cualificación](PHASE_A_SESSIONS_SEND.md#cualificación-entre-dos-chats-de-prueba) |
| `sessions_spawn` | OC-36D, OC-39L | Disponible | `agents_delegate` ejecuta tareas hijas locales con identidad, presupuesto y recibo. Los hijos elegibles pueden delegar de forma síncrona a una segunda generación con aprobación y presupuesto del padre. Los trabajadores remotos requieren otro alcance. |
| `sessions_yield` | OC-36D, OC-39G, OC-39H, OC-40N | Parcial | La CI comprobó el cierre confirmado, el contexto conservado y la continuación única en el origen desde el chat autorizado. Otro chat recibió un rechazo y el resultado persistió al reabrir el perfil. Añade reanudación única por un hijo de fondo concreto. La cancelación del objetivo invalida la aprobación pendiente del hijo. Codex real acreditó la cesión entre chats y la [continuación por hijo](PHASE_A_A20_NATIVE.md#cesión-y-cancelación). Quedan otros destinos y la pausa del mismo turno remoto. [Cualificación](PHASE_A_SESSIONS_YIELD.md#cualificación-de-la-cesión-entre-chats) |
| `show_widget` | OC-28A, OC-36F | Disponible | `publish_panel` admite widgets nativos tipados con ID y fuentes internas. |
| `skill_workshop` | OC24G, OC-36E, OC-39I, OC-39J, OC-40T, OC-41D | Parcial | Codex real por IPC firmado comprobó el ciclo local con recursos UTF-8 y reversión por el dueño. La confirmación independiente de biblioteca pasó en Swift y el manifiesto entró al contexto tras habilitarlo. El taller admite binarios inertes hasta 8 KiB con SHA-256 y reversión. Incluye [parches literales y consulta de versiones](PHASE_A_SKILL_WORKSHOP.md#parches-de-texto-y-consulta-de-versiones) en manifiestos y recursos declarados. El [alta de rutas](PHASE_A_SKILL_WORKSHOP.md#alta-de-rutas-desde-el-taller) exige revisar la declaración y los datos juntos. Los [recibos](PHASE_A_SKILL_WORKSHOP.md#recibos-de-recursos-con-rutas-largas) conservan la ruta completa y las huellas. Con [Codex real](PHASE_A_SKILL_WORKSHOP.md#altas-y-parches-con-codex) se verificaron altas, binarios, consultas, parches, rechazo y reversión. Quedan las bibliotecas externas. [Cualificación](PHASE_A_SKILL_WORKSHOP.md#cualificación-con-codex-real-por-ipc-firmado) |
| `skills_read` | OC-36E | Disponible | `skills_read` devuelve el manifiesto habilitado del agente actual, con revisión y huella exactas. |
| `skills_search` | OC-36E | Disponible | `skills_search` consulta metadatos de habilidades habilitadas para el agente actual. |
| `subagents` | OC-21C, OC-36B, OC-39K, OC-39L | Parcial | `subagents` lista, espera, dirige o solicita cancelar hijos directos de un objetivo propio con aprobación nueva. La [integración firmada](PHASE_A_SUBAGENTS.md#cualificación-de-la-delegación-recursiva-local) comprobó los dos niveles locales, las aprobaciones desde la raíz, la persistencia de los recibos y la cancelación en cascada. Quedan abiertos los trabajadores externos y la cualificación con Codex real. |
| `suggest_task` | OC-28A, OC-36F | Disponible | `suggest_next_actions` publica borradores; seleccionar uno no ejecuta la tarea. |
| `terminal` | OC-22A, OC-37B | Disponible | El dueño abre un programa confinado en el panel de procesos del chat. El modelo puede listar, leer, enviar entrada, redimensionar y cerrar esa PTY dentro del mismo ámbito. |
| `theme` | OC-36F, OC-39M, OC-39N, OC-40H | Parcial | Codex real importó un tema de perfil. Su revisión y cambios a claro u oscuro se observaron en ventana nativa. Se comprobó la persistencia y el rechazo sin cambios. Ajustes importa JSON local, por HTTPS público o de una extensión habilitada con revisión de las dos paletas. Pendientes otros formatos y comprobación manual de estas tres fuentes. [Temas](PHASE_A_THEME.md#cualificación-con-codex-real-y-ventana-nativa) |
| `transcripts` | OC-36C | Decisión | A-66. `media_inspect` transcribe audio adjunto autorizado. El ciclo de captura e importación de reuniones requiere una integración elegida. |
| `tts` | OC-26B/D, OC-36H, OC-39O, OC-39P | Parcial | Codex real solicitó la síntesis local de un WAV. Se comprobaron el adjunto, la vista previa, la escucha completa por el dueño y el guardado con la misma huella. Entrega a Telegram del WAV como documento con otra aprobación vía `message.send_tts`. Quedan el bot real y otros proveedores. [Síntesis](PHASE_A_TTS.md#cualificación-del-wav-con-codex-real) |
| `update_goal` | OC-36B | Disponible | `update_goal` cambia el estado del objetivo del chat con aprobación y revisión exacta. El presupuesto anotado no se descuenta del consumo del proveedor. |
| `video_generate` | OC-36I | Decisión | A-57. Análisis y reproducción de vídeo ya tienen un recorrido. Falta elegir proveedor de generación. |
| `view_image` | OC-26D, OC-36H | Disponible | `media_inspect` y previsualización nativa de imágenes adjuntas con huella, selección y aprobación. |
| `web_fetch` | OC-22C, OC-36H | Disponible | `web_fetch` hace una lectura pública HTTPS aprobada con límites, guardas SSRF y contenido externo marcado. |
| `web_search` | OC-22C, OC-36H, OC-39Q, OC-39R | Disponible | Parallel Search devolvió fuentes estructuradas sin clave con Codex real tras aprobar la consulta. Jarvis conservó el recibo completo y abrió en Chrome la URL de IANA desde el enlace del recibo. [Prueba nativa](PHASE_A_WEB_SEARCH.md#cualificación-nativa-con-codex-real) |
| `write` | OC-22A, OC-37A | Disponible | `workspace_write` crea o sustituye bytes en una ruta admitida con precondiciones y aprobación. |
| `x_search` | OC-36A, OC-36H | Decisión | Búsqueda específica de X sin proveedor ni credencial elegidos. |

## Siete IDs de runtime

| ID de referencia | REA | Estado | Entrada de Jarvis y límite |
| --- | --- | --- | --- |
| `search` | OC-37A | Disponible | `workspace_grep`, búsqueda literal de contenido en la carpeta admitida. |
| `find` | OC-37A | Disponible | `workspace_glob`, búsqueda de rutas con patrón y profundidad acotada. |
| `grep` | OC-37A | Disponible | `workspace_grep` devuelve archivo, línea y fragmento, con opción de mayúsculas; sin ejecutar shell. |
| `glob` | OC-37A | Disponible | `workspace_glob` admite patrones por segmento y `**` con recorrido confinado. |
| `tool_search` | OC-37C | Disponible | Busca los nombres que el run tiene ofrecidos y que siguen visibles. Los resultados son descripciones, sin autorización adicional. |
| `tool_describe` | OC-37C | Disponible | Describe una herramienta elegible con su esquema acotado y su requisito de aprobación. |
| `structured_output` | OC-37D | Disponible | Sólo para un hijo delegado con esquema. Valida datos, admite un reintento y registra el resultado al cerrar la ejecución. |

El conjunto ofrecido cambia según la sesión, el canal y las autorizaciones.
Al alcanzar el límite de la solicitud a Codex, Jarvis preserva las herramientas
preexistentes y MCP, y omite primero las entradas nuevas de consulta que se solapan.
Si eso no basta, también omite esquemas MCP de mayor tamaño hasta ajustar el turno.
`tool_search` y `tool_describe` sólo anuncian herramientas ofrecidas a ese turno.

## Pruebas asociadas al incremento

- [Búsqueda de workspace](../../tests/test_workspace_discovery.py) y
  [pruebas de integración de producto](../../tests/test_product_service.py).
  Comprueban rutas privadas, sustituciones, presupuestos, aislamiento, creación
  aprobada de una hija y revisión de una habilidad.
- [Delegación y catálogo](../../tests/test_delegation.py). Comprueba herramientas
  ocultas, esquema del hijo, reintento y resultado en el recibo.
- [Citas de memoria](../../tests/test_memory_tools.py). Comprueba la lectura
  exacta, revisión obsoleta, ámbito ajeno y límite de bytes.
- [Nodos para el modelo](../../tests/test_device_model_tools.py). Comprueba destino
  exacto, revocación, aprobación del chat y del nodo, incertidumbre y oferta por IPC.
- [Credenciales](../../tests/test_secure_credentials.py) y
  [rutas Telegram](../../tests/test_telegram_conversation_tools.py).
  Comprueban aislamiento, revocación y alcance del adaptador o ruta exactos.
- [Terminal del dueño](../../tests/test_owner_terminal.py) y
  [objetivos del chat](../../tests/test_session_goal_tools.py).
  Comprueban la autoridad por conversación y el control exacto de las transiciones.
- [Cualificación previa de medios](PHASE_A_MEDIA_VISUAL.md#caso-nativo-y),
  [PDF desde URL pública](PHASE_A_PUBLIC_PDF.md),
  [catálogo remoto y ciclo de extensiones](PHASE_A_PLUGIN_CATALOG.md),
  [portales locales por sesión](PHASE_A_PORTAL.md),
  [producto y GitHub](PHASE_A_PRODUCT_COORDINATION.md), y
  [acceso remoto y nodos](PHASE_A_REMOTE_NODES.md). Conservan sus casos y límites
  propios. La revisión de una familia amplia requiere verificar los recorridos
  aplicables que todavía figuran como parciales.
