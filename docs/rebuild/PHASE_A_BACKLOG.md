# Jarvis — pendientes y continuidad de la fase A

Este documento conserva el inventario de la comparación con OpenClaw y el
punto de reanudación. La fase A busca equivalencia funcional con código propio
de Jarvis. El alcance inicial elegido es macOS Apple Silicon, el cliente
oficial Codex con ChatGPT y Telegram como primer canal externo. Las mejoras
propias de la fase B esperan el cierre del alcance acordado de la fase A.
[Decisiones de alcance](PHASE_A_TARGETS.md) · [Reglas del repositorio](../../AGENTS.md)

## Punto de reanudación

**A-61 · Importación en la ventana de Jarvis.** Comprobar la importación de
un widget en el [panel](PHASE_A_PRODUCT_COORDINATION.md) y la de
[temas](PHASE_A_THEME.md) desde el selector de archivos, una extensión y
una URL HTTPS pública de QA con huella. Conservar la evidencia previa
de orden, tamaño, persistencia y rechazo. No repetir la prueba de A-60.

**A-60 · Recorrido cerrado con límites.** En [cuatro paneles](PHASE_A_SCREEN.md#cuatro-paneles-y-teclado-en-macos),
Codex real enfocó C y sustituyó D por E. Se comprobó la recuperación del foco,
el recorrido de las 19 vistas del inspector y las dos decisiones por teclado.
Conservar los [recibos de la ventana y del servicio](qa/a60-paneles-20261230.json), la [CI de c2b4fe7e](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52680274862)
y la selección anterior de un portal por ID.

**A-35 · Recorrido cerrado con límites.** La [acción individual del relay](PHASE_A_BROWSER_AUTOMATION.md#acción-individual-con-una-referencia-obsoleta)
con Codex real recibió `browser_snapshot_stale` antes de escribir.
La página de destino y la pestaña de control conservaron el valor inicial.
Conservar los [tres recibos](qa/a35-accion-chrome-20261230.json), la [CI de 2467e507](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52664974155)
y el [lote y la descarga anteriores](qa/relay-portales-reinicio-20261226.json).

**A-29 · Recorrido cerrado con límites.** La [ventana nativa](PHASE_A_MAC_PATCH_PTY.md#revisión-nativa-en-macos)
mostró los bytes, las huellas y los permisos del parche. El cambio de modo
se autorizó aparte. La retirada rechazada dejó intacto el archivo.
Conservar los [recibos](qa/a29-parches-20261230.json), la [CI de 94fe4aee](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52654055618)
y la [prueba previa con Codex por IPC](qa/paso-2-codex-20261226.json).

**A-19 · Recorrido cerrado con límites.** La [prueba de dos agentes](PHASE_A_AGENT_ISOLATION.md)
comprobó el acceso propio y el rechazo cruzado para archivos, notas y
credenciales sintéticas en carpetas distintas del mismo dueño.
Conservar los [recibos](qa/a19-agentes-20261229.json) y la [CI de c291784f](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52454902324).

**A-17 · Recorrido cerrado con límites.** La [prueba de colaboración](PHASE_A_COLLABORATION.md)
cotejó en la ventana el solicitante y el aprobador de una operación con
los [recibos por IPC firmado](qa/a17-colaboracion-20261229.json). La retirada de la membresía
quitó el chat abierto de la vista del colaborador. Conservar la
[CI de 558a0b9b](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52441404100) y la [prueba de lotes](qa/sessions-codex-ipc-20261114.json).

**A-14 · Recorrido cerrado con límites.** El [catálogo de sesiones](PHASE_A_SESSION_CATALOG.md)
quedó comprobado en la ventana de Jarvis. Los [recibos](qa/a14-catalogo-20261229.json) incluyen
el reinicio y los fallos de escritura. Conservar la [CI de 5f404640](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52433315953)
y los [lotes previos](qa/sessions-codex-ipc-20261114.json). La búsqueda
es local al catálogo visible. La etiqueta Git identifica el árbol registrado.

**A-12 · Síntesis acreditada, umbral de rechazo pendiente.** La
[ventana y la medición con Codex](PHASE_A_CONTEXT_WINDOW.md) confirmaron
la aplicación de la síntesis y la recuperación de los tres marcadores y
del nombre del archivo. Los tres recibos se conservaron sin repetir
la escritura. El turno de diagnóstico terminó con 527.541
tokens frente a 475.000 anunciados. No permite fijar el límite duro.
Conservar los [recibos](qa/a12-codex-20261229.json) y no repetir la
prueba de la ventana. La única petición grande autorizada ya se consumió.
Para cerrar A-12 falta un rechazo terminal real en un perfil de prueba.
Aprovechar una incidencia verificable o acordar otro presupuesto antes
de una nueva prueba de carga. [CI del ajuste](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52414269902).

**A-11 cerrada con límites.** El [acta de descubrimiento](PHASE_A_TOOL_DISCOVERY.md)
y los [seis turnos con Codex](qa/a11-codex-20261228.json) acreditan una sola
llamada aprobada en el mismo chat. Tras retirar el servidor MCP, la búsqueda
quedó vacía y las dos consultas por ID devolvieron `tool_not_offered`.
La [CI de `81c51122`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52383057960)
cubre también la propuesta directa forzada con el nombre retirado. Reabrir
solo si cambia el contrato o aparece una regresión.

**A-10 cerrada en las rutas de autorización.** El [acta de aprobaciones](PHASE_A_APPROVAL_AUTHORITY.md)
vincula OC-47 con los casos de argumentos modificados, decisión repetida y
revocación antes del efecto en API, ejecución, ACP, MCP y nodos. Conservar
el control positivo por operación y el rechazo documentado de la subida
en la PR #2. La [CI inicial completa](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52360633340)
pasó en ambos sistemas. El [cruce adicional de permisos recordados](PHASE_A_APPROVAL_AUTHORITY.md#permisos-recordados-entre-clientes-y-conversaciones)
cubre la retirada antes de escribir, las revisiones obsoletas, la aprobación
entre clientes y el aislamiento del otro chat. Se cuenta una sola vez dentro
de A-10. La [CI de `aa5f64c6`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52369702036)
pasó en ambas plataformas. Reabrir solo si cambia el contrato o falla la integración.

**A-05 cerrada para la carpeta predeterminada.** El [acta de recarga](PHASE_A_CONFIG_RELOAD.md)
vincula OC-45 y OC-46 con dos clientes firmados y un proceso nuevo. La
[CI inicial de A-05](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52297864996)
acredita la conservación del valor ante un fallo confirmado. Si la publicación
es incierta, conservar el recibo y bloquear el uso de la carpeta anterior
hasta recargar el último documento válido al reiniciar. La [CI de `2e6d82aa`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52348794796)
pasó en Ubuntu y macOS con esa recuperación. Conservar también
los casos de caducidad, bóveda y edición posterior sin repetir la escritura.
Reabrir si cambia el contrato o falla su prueba de integración en CI.

**A-02 cerrada en IPC local.** El [acta de orden y errores](PHASE_A_IPC_ORDER.md)
vincula OC-44 con el catálogo, la escritura única entre dos conexiones,
el orden por turno y los rechazos visibles. Si el servicio acepta el turno
y falla la respuesta, consultar el ID original desde otra conexión. El
cliente bloquea el reenvío y ACP conserva la sesión pendiente. El rechazo de
una trama local antes de enviarla sigue siendo definitivo. Python y Swift
comprueban el estado y el resultado del turno antes de leer sus eventos.
Conservar los casos válidos de fallo y cancelación con resultado conocido
o incierto. Reabrir A-02 si cambia el
contrato o falla la CI.

**A-50 cerrada en el mismo Mac.** El [acta de intercambio entre servicios](PHASE_A_AUTHENTICATED_EXCHANGE.md)
recoge OC-43 y la prueba con dos procesos y perfiles aislados. Cada lado
aprobó su enlace. La respuesta llegó una vez a la pregunta y al turno de
origen. Un rechazo y la revocación posterior evitaron nuevas entradas.
Conservar el resultado de Telegram y su límite sobre la cita ambigua.

**A-15 cerrada en su alcance.** [Exportación Markdown](PHASE_A_CONVERSATION_EXPORT.md)
desde Conversación o Gestionar. Un perfil aislado comprobó el documento,
las referencias y la huella con archivos reales. La ventana nativa de macOS
comprobó revisión, rechazo y guardado. El cliente ajeno, el cambio de chat,
la ruta no admitida y el adjunto retirado no autorizan una copia. Conservar
estos resultados salvo regresión o cambio de contrato.

## Auditoría de cierre · 30 de diciembre de 2026 UTC

La [matriz legible](OPENCLAW_BASELINE_PARITY.md) registra cada fuente y
límite. En el [JSON](OPENCLAW_BASELINE_PARITY.json) manda `delivery_review`
sobre los pendientes de actas anteriores. Las 80 filas conservan sus criterios
originales y las 68 de base mantienen su alcance. La fase A sigue abierta.

| Disposición de la entrega | Familias | Qué hacer |
| --- | ---: | --- |
| Recorridos cerrados | 56 | Conservar 54 recorridos acreditados y dos cualificaciones formales, A-21 y A-23. |
| Desarrollo identificado | 0 | Registrar las nuevas brechas que se demuestren al verificar. |
| Verificación | 4 | Buscar primero la evidencia que falta en el índice y comprobar solo la diferencia. |
| Entorno | 8 | Avanzar los tramos autónomos y reservar los demás para el recurso disponible. |
| Sin selección o aplazadas | 12 | Mantener el inventario sin activarlas ni contarlas como entregadas. |

**Base probatoria.** La [CI de A-50 `05da07ee`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52190580513) pasó en Ubuntu y macOS.
La [CI inicial de A-02 `8cc0a876`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52204859707)
y la [CI del acuse perdido `fa63e085`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52217731454)
pasaron en ambas plataformas. El [acta de IPC](PHASE_A_IPC_ORDER.md#coherencia-del-recibo-antes-de-leer-eventos)
detalla el control adicional de los recibos, validado en [`abfc3c24`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52223949489).
El [acta de A-15](PHASE_A_CONVERSATION_EXPORT.md#validación) incluye el
alcance y los recuentos. El corte anterior de [`3502350f`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52073438633)
se conserva como antecedente. Cada acta acredita su propia revisión.

### Verificaciones que se pueden preparar con un Mac

Las filas siguientes son las 4 familias de verificación. Una falta de
trazabilidad se resuelve enlazando el caso existente cuando cubre el criterio.

| Familias | Evidencia que falta reunir |
| --- | --- |
| A-70, A-73 | Cotejar un fallo posterior al despacho, la consulta de cambios del asistente, el tráfico con telemetría desactivada y las defensas usando las pruebas enlazadas. |
| A-12 | Acreditar un rechazo real de Codex por agotamiento de contexto. No repetir el diagnóstico grande sin nueva autorización. [Evidencia](PHASE_A_CONTEXT_WINDOW.md) |
| A-61 | Importación visual de widgets y de temas por selector, extensión y HTTPS real. Conservar la evidencia de diseño y persistencia. |

### Casos condicionados por el entorno

| Familia | Parte que sigue abierta y condición |
| --- | --- |
| A-04 | Solo con dos Macs disponibles, comprobar Bonjour, permiso de red local, IP privada, corte y recuperación de la LAN, cola y revocación en el destino físico. Incluir canvas y nodos en ese mismo recorrido. |
| A-37 | Cambio o desconexión de pantalla física con el destino seleccionado. La parada al cambiar de ventana ya pasó. |
| A-38 | Alta, uso, rotación y revocación desde la app con una referencia a una cuenta de QA elegida. El dueño introduce la credencial. No hace falta Tavily. |
| A-48 | Envío del WAV como documento por `message.send_tts` con bot de QA y aprobación real. Comprobar destino y huella. |
| A-49 | Dos temas distintos de General en un supergrupo de prueba. «Prueba Jarvis» carecía de temas. Las acciones privadas ya pasaron. |
| A-52 | Dos perfiles de un Mac y permisos del receptor. Posición válida sin publicar coordenadas y aviso confirmado por ID. Verificar cada revocación. Si Localización no está disponible, avanzar solo el aviso. |
| A-64 | Sin credenciales, recorrer el panel desde «Comprobar destino del adjunto…» con destino simulado. Para `adopt_workspace` y las transiciones de PR aún sin evidencia, preparar otro caso autorizado de QA. Conservar intacta la PR #2. |
| A-79 | Permiso de avisos y suspensión real del Mac. Verificar recuperación sin duplicados y bloqueo tras revocar. Ya se comprobó el clic en la notificación. |

### Criterio de salida

Conciliar las entradas aplicables de los catálogos y las diferencias con el
[contrato de cierre](OPENCLAW_BASELINE_PARITY.md#cierre-de-fase). Los
[161 lotes REA](REA_COVERAGE.json) sobre OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac` identifican 768 rutas TS/JS
únicas. La referencia solo se estudió estáticamente. Quedan por conciliar los
métodos, rutas, extensiones y variantes aplicables del
[índice de referencia](OPENCLAW_BASELINE_PARITY.md#índice-de-la-referencia-por-familia)
que carezcan de evidencia o de una diferencia aceptada. Las 56 rutas web
ya tienen familia de consulta. Comparar su función cuando sea aplicable.
Registrar cualquier nueva brecha bajo su familia con la fuente que la
justifica antes de abrir trabajo.

La [distribución local A-72](PHASE_A_DISTRIBUTION_RESIDENT.md) ya acreditó
un bundle autocontenido de QA, firma ad hoc y conversación con Codex.
Para entregar una versión personal, identificar el artefacto final y cotejar
su propia CI, firma e instalación. Reemplazar la app habitual y registrar
Ítems de inicio requieren decisión del dueño. Si se elige distribución
pública, siguen pendientes el canal de actualización y el instalador firmados,
Developer ID, notarización y aceptación en otro Mac. La fase B conserva su
[inventario separado](../V1_PENDIENTES.md#fase-b--después-de-acreditar-a).

## Reconciliación de los 25 puntos con la matriz

Los 25 puntos tienen implementación y pruebas. El [cruce de 74 herramientas](OPENCLAW_TOOL_CROSSWALK.md)
conserva **67 IDs base y 7 de runtime**. En el uso seleccionado hay 60
disponibles, 6 parciales, 7 sujetas a decisión y una aplazada. Los siete de
runtime están disponibles. Una herramienta puede abarcar parte de una familia.

De los 25 puntos, **19 tienen recorrido disponible**. Al cotejar actas se
reconocieron 11 recorridos antes parciales junto a los 8 ya disponibles.
Son los de `gateway` local, `openclaw` (Asistente y Doctor), `pdf`,
`plugins` declarativos, `portal` local, `sessions` por IPC, `sessions_send`,
`sessions_yield`, `skill_workshop`, `subagents` y `tts` local.
Los **6 parciales** son `github_publish`, `message`, `nodes`, `screen`,
`secrets` y `theme`. Las ampliaciones y condiciones de cada uno se detallan
abajo. Esta reclasificación refleja evidencia existente y conserva todos los
límites del recorrido.

### Núcleo, navegador y gateway

| # y herramienta | Familias de la matriz | Implementado | Variantes y límites | Evidencia y verificaciones pendientes |
| --- | --- | --- | --- | --- |
| 1 `agents_wait` | A-20 Subagentes y objetivos | Espera acotada del objetivo exacto en el mismo chat privado. Reserva parcial del mensaje y asignación independiente de fondo con aprobación. [Contrato](PHASE_A_CORE_DELEGATION.md#delegación-en-segundo-plano-con-presupuesto) | Con Codex real, la relectura recuperó el informe sin volver a cargar al hijo. El consumo incierto bloqueó otra petición facturable. [Presupuesto](PHASE_A_A20_NATIVE.md#presupuesto-y-cesión-al-hijo-con-codex) | Sin reparto, Codex real agotó un plazo de un segundo y cancelar una espera de 25 segundos dejó al hijo pendiente. Una consulta posterior recuperó el resultado y se verificó el archivo. [Cualificación nativa](PHASE_A_A20_NATIVE.md) |
| 2 `automations` | A-46 Automatizaciones, A-47 Flujos | Continuación única y rearme de la ocurrencia activa con aprobación y limpieza confirmada. Desde el chat permite consultar, programar, editar, pausar, reactivar, ejecutar y retirar tareas privadas. [Automatización](PHASE_A_AUTOMATION.md#continuaciones-y-rearme-desde-el-chat) | Incluye control de secuencias de hasta 16 pasos, con edición en pausa. | Con [Codex por IPC](qa/paso-2-codex-20261226.json) pasaron el control de tareas, la ejecución anticipada, la edición en pausa y la reanudación sin repetir el primer paso. Falta revisar las tarjetas nativas. Codex real acreditó la continuación al vencer el plazo, el rearme con aprobación nueva, la persistencia tras reiniciar y la ejecución única al reactivar el programador. [Evidencia](PHASE_A_AUTOMATION.md#cualificación-con-codex-real-por-ipc-firmado) |
| 3 `browser` | A-34 Navegador administrado, A-35 Navegador existente | Cargas, diálogos principales y lotes revisados en WebKit y CDP. Relay de Chrome con invitación de un uso, una pestaña y un chat. La versión 0.2.0 añade navegación del mismo origen y descarga limitada. [Relay](PHASE_A_BROWSER_AUTOMATION.md#enlace-de-una-pestaña-con-la-extensión-de-chrome) | Fuera del relay actual: otras pestañas o perfiles, grupos, otros orígenes y diálogos de otros marcos. | Chrome aislado con la 0.2.0 confirmó la [huella de descarga en CI](PHASE_A_BROWSER_AUTOMATION.md#chrome-aislado-en-ci). La [prueba con Codex y la extensión 0.2.0](PHASE_A_BROWSER_AUTOMATION.md#relay-020-con-codex-y-escritura-en-el-espacio-de-trabajo) verificó la navegación, el rechazo del lote obsoleto, la denegación sin tráfico y una sola escritura con huella correcta. La [acción individual con Codex](PHASE_A_BROWSER_AUTOMATION.md#acción-individual-con-una-referencia-obsoleta) rechazó la instantánea anterior sin alterar el destino ni la pestaña de control. Codex real comprobó WebKit, Chrome por CDP directo y Chrome por extensión. En el relay, la segunda pestaña no recibió efectos y se rechazó la referencia desde otro chat y después de revocar. [Evidencia del relay](PHASE_A_BROWSER_AUTOMATION.md#cualificación-del-relay-con-codex-real) |
| 4 `canvas` | A-52 Superficies del nodo, A-62 Portales y vistas, A-61 relacionada | Mostrar, navegar y ocultar HTTPS público en WebKit aislado, con doble revisión. [Canvas remoto](PHASE_A_REMOTE_NODES.md#canvas-remoto) | El recorrido elegido está completo en código. Queda abierta la variante de canvas interactivo con contenido propio y otros destinos. | El nodo nativo abrió dos páginas, mantuvo la identidad de la ventana al navegar y la cerró por orden y al revocar. En dos equipos físicos queda repetirlo por LAN y confirmar la ventana y el cierre en el Mac de destino. [Evidencia](PHASE_A_REMOTE_NODES.md#dos-perfiles-en-un-mac) |
| 5 `computer` | A-36 Escritorio, A-37 Superficies | Registro y reproducción de hasta ocho acciones AX verificadas en una ventana. La corrección comprueba el foco antes de cada despacho. [Secuencias](PHASE_A_MAC_AUTOMATION.md#secuencias-de-interacción) | Grabación global y reproducción entre ventanas quedan fuera del contrato. | Codex real acreditó grabación, reproducción, parada por reemplazo y revocación entre pasos. El binario corregido detuvo la secuencia al cambiar el foco y completó una reproducción válida con Jarvis en primer plano. [Evidencia](PHASE_A_MAC_AUTOMATION.md#cualificación-de-secuencias-con-codex-real) |
| 6 `conversations_turn` | A-50 Conversaciones externas y A2A | Envío aprobado por Telegram y retorno de la respuesta directa al turno exacto desde el acuse. [Intercambios](PHASE_A_TELEGRAM_VOICE_MEDIA.md#intercambios-correlacionados) | El [intercambio entre servicios](PHASE_A_AUTHENTICATED_EXCHANGE.md) usa dos perfiles del mismo Mac. | Codex y un bot real acreditaron en una ruta privada la correlación, el descarte de un mensaje sin cita durante la espera y el de una cita exacta tras el vencimiento. La cita a un padre distinto quedó ambigua en real. Destinos adicionales y otros equipos quedan fuera de esa prueba. [Evidencia](PHASE_A_TELEGRAM_VOICE_MEDIA.md#prueba-con-bot-real) |
| 7 `dashboard` | A-61 Widgets y dashboards | Crea, ordena y enfoca pestañas y mueve o redimensiona widgets. [Dashboard](PHASE_A_PRODUCT_COORDINATION.md#pestañas-y-distribución-del-panel) | Admite una copia aprobada de widgets JSON desde plugins habilitados. [Codex por IPC](qa/paso-2-codex-20261226.json) confirmó el rechazo de duplicados y la persistencia de la copia tras desactivar y reiniciar. Quedan la importación en la ventana nativa, los presentadores dinámicos y los paneles remotos. | Codex real completó las cinco mutaciones. Se confirmó la persistencia tras reiniciar y el rechazo de una revisión obsoleta. REA observó el orden, el foco y el tamaño recuperados en la app nativa. [Evidencia](PHASE_A_PRODUCT_COORDINATION.md#cualificación-del-dashboard-con-codex-real) |
| 8 `gateway` | A-04 Acceso remoto, A-05 Configuración, A-71 Actualización, A-01/A-02/A-06/A-72 relacionadas | Consulta de configuración pública y esquema por ruta, reinicio y limpieza del listener TLS, actualización local revisada con respaldo y [retirada de una copia antigua](PHASE_A_REMOTE_NODES.md#retirada-revisada-de-una-versión-local). [Gateway](PHASE_A_REMOTE_NODES.md#consultas-y-mantenimiento-del-gateway) | El supervisor gestiona el [reinicio completo del servicio local](PHASE_A_REMOTE_NODES.md#reinicio-del-servicio-local-desde-el-chat) solicitado por el chat. El chat admite [propuestas de actualización y reversión](PHASE_A_REMOTE_NODES.md#propuestas-de-versión-local-desde-el-chat) con selección del dueño y revisión separada. Falta la distribución remota firmada. | En loopback pasaron el enlace del nodo nativo, el rechazo de huella incorrecta, la reconexión al mismo endpoint tras reiniciar y el bloqueo tras revocar. En dos equipos físicos siguen pendientes Bonjour y permiso de red local, conexión por IPv4 privada y recuperación tras perder la LAN. Pasaron la actualización y reversión local y la [retirada de v1 con arranque de v2](PHASE_A_REMOTE_NODES.md#comprobación-nativa-de-la-retirada). Codex real y la app verificaron descarte, dos reinicios y bloqueo con un portal activo. Pasaron las [propuestas de ambas versiones con Codex real](PHASE_A_REMOTE_NODES.md#actualización-y-reversión-con-codex-real) y el arranque de v1 tras la reversión. [Evidencia](PHASE_A_REMOTE_NODES.md#dos-perfiles-en-un-mac) |

### Publicación, canales e integraciones

| # y herramienta | Familias de la matriz | Implementado | Variantes y límites | Evidencia y verificaciones pendientes |
| --- | --- | --- | --- | --- |
| 9 `github_publish` | A-64 Publicación GitHub, A-63 Proyectos relacionada | Crea ramas, publica archivos seleccionados y opera sobre PR del mismo repo. [Publicación](PHASE_A_PRODUCT_COORDINATION.md#publicación-local-y-pr-existentes) | Vincula una copia local registrada a una PR tras revisión explícita. [`upload_evidence`](PHASE_A_PRODUCT_COORDINATION.md#subir-un-adjunto-nativo-de-github) sube imágenes y vídeos con aprobación independiente de la edición. Falta probar el vínculo con una copia local registrada. La publicación entre forks es una variante. | Codex real creó la rama de QA, publicó un archivo exacto y abrió y editó la PR #1. GitHub confirmó los bytes, la revisión de la PR y la conservación de `main`. En la [PR #2](PHASE_A_PRODUCT_COORDINATION.md#adjunto-de-la-pr-2-con-github-y-codex-reales) se rechazó una propuesta y se subió una sola vez el PNG de 69 bytes. Se verificó la descarga. La [CI del corte](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52073438633) comprobó «Ver solicitud en el chat» con una tarjeta sintética ya creada. Falta el recorrido desde el botón de consulta con destino simulado y otras transiciones de PR. El recibo no identifica quién aprobó ni prueba acceso público al PNG. [Evidencia](PHASE_A_PRODUCT_COORDINATION.md#verificación-con-github-y-codex-reales) |
| 10 `message` | A-48 Entrega y rutas, A-49 Telegram, A-50/A-80 relacionadas | Envío, respuesta, adjuntos, encuestas y acciones sobre mensajes admitidos. Los temas adicionales son destinos de sólo salida. La QA previa ya acreditó privado, grupo y adjuntos. [Telegram](PHASE_A_TELEGRAM_VOICE_MEDIA.md) | Las variantes de otros canales requieren elección. Las acciones fuera de destinos admitidos quedan fuera del contrato actual. | Codex y un bot real acreditaron edición, reacción y borrado de la misma burbuja privada de prueba. El historial local volvió a su estado inicial. El envío de WAV como documento se sigue en A-48. El grupo de pruebas carece de temas, así que el aislamiento conserva cobertura sintética y queda pendiente en un supergrupo real con dos temas. [Evidencia](PHASE_A_TELEGRAM_VOICE_MEDIA.md#verificación-de-message-en-telegram-real) |
| 11 `nodes` | A-51 Emparejamiento, A-52 Dispositivos y archivos, A-53 Presencia y pendientes, A-04/A-37 relacionadas | Emparejamiento, presencia, cola, foto, fotograma, ubicación, avisos y transferencia acotada en ambos sentidos. [Nodos Mac](PHASE_A_REMOTE_NODES.md#cámara-pantalla-ubicación-y-archivos-desde-el-chat) | Quedan clips, captura continua, PTZ, directorios e invocación genérica fuera del contrato elegido. Los nodos móviles siguen aplazados. | En un Mac pasaron la foto, la captura de una ventana sintética, el aislamiento de los recibos y las transferencias. El fallo inicial de ubicación fue genérico y el segundo fue de permiso. Se probaron con dobles el diagnóstico de ubicación y el [acuse de aviso por identificador](PHASE_A_REMOTE_NODES.md#avisos-del-nodo-mac-y-comprobación-de-entrega). Se acreditaron rechazo y caducidad en el nodo. Quedan ubicación y aviso positivos con revocación. El corte de LAN se sigue en A-04. [Evidencia](PHASE_A_REMOTE_NODES.md#sensores-nativos-entre-perfiles) |
| 12 `openclaw` | A-69 Asistente y Doctor, A-71/A-72 relacionadas | `jarvis_setup` orienta al dueño. El asistente revisa la carpeta predeterminada y Doctor remite a Recuperación. | El recorrido de Jarvis está implementado. Quedan otras reparaciones y asistentes de plataformas o proveedores por elegir. | En un bundle autocontenido y un perfil limpio pasaron el acceso oficial, el primer turno de Codex, la cancelación sin escritura y un nuevo turno. Se comprobó la revisión de carpeta en el bundle corregido y la restauración desarmada de una copia reparada. El informe de Doctor identificó la memoria dañada en un ensayo nativo adicional. [Evidencia](PHASE_A_SYSTEM_ASSISTANT.md#prueba-en-un-perfil-limpio-con-codex-real) |
| 13 `pdf` | A-56 Documentos, A-58 Acceso a medios | Descarga HTTPS directa con URL y huella, y aprobación separada para inspeccionar. El caso Y ya acreditó PDF raster local y vídeo con Codex real. [PDF público](PHASE_A_PUBLIC_PDF.md) | El envío nativo a otros proveedores requiere elegirlos. | Con Codex real, la descarga de W3C conservó URL, bytes y SHA-256 y quedó aislada del otro chat. Otra aprobación autorizó la inspección de ese adjunto y la respuesta citó `page:1`. [Evidencia](PHASE_A_PUBLIC_PDF.md#verificación-con-un-pdf-público-y-codex-real) |
| 14 `plugins` | A-42 Ciclo de vida, A-43 Catálogo e instalación | Catálogo HTTPS y paquetes declarativos con huellas. Instalación, actualización, configuración, reversión y retirada revisadas. [Catálogo](PHASE_A_PLUGIN_CATALOG.md) | ClawHub, npm y extensiones ejecutables requieren un contrato de admisión y una fuente elegida. | Pasaron en macOS las cinco operaciones con catálogo HTTPS público de QA y transporte de producción. Se confirmaron las huellas, la configuración conservada y la retirada de acceso al historial y al recurso. [Evidencia](PHASE_A_PLUGIN_CATALOG.md#verificación-con-https-público-y-transporte-de-producción) |
| 15 `portal` | A-62 Portales y vistas | WebKit y un servicio HTTP de prueba acreditaron el GET exacto, el aislamiento por IPC firmado, el cierre y la caducidad a los 15 s. El cierre en curso corta los sockets sin detener el origen ni el portal del otro chat. [Portales](PHASE_A_PORTAL.md#cualificación-del-portal-local-con-navegador) | Admite hasta ocho rutas estáticas previamente aprobadas del mismo origen. Admite hasta cuatro redirecciones en el orden aprobado. Añade [texto en vivo](PHASE_A_PORTAL.md#texto-en-vivo) por WebSocket de solo lectura. Quedan las aplicaciones dinámicas y el canal bidireccional. LAN, ingress y nodos remotos requieren definir el alcance. | El recorrido local pedido está comprobado con navegador real y recursos de QA. La CI de 8e03ec23 aprobó WebKit con redirecciones, CSS e imagen. La [prueba local](PHASE_A_PORTAL.md#portales-con-el-mismo-destino) incluye tres enlaces al mismo servicio. Codex seleccionó el segundo por ID en la ventana nativa. Se cotejó la marca visible. El cierre conservó la emisión de B en el lector local. |
| 16 `screen` | A-60 Sesiones y paneles, A-37 Superficies relacionada | La ventana nativa de QA acreditó dos paneles apilados, foco, navegación entre chats, cierre y acuse de la ventana exacta mediante IPC firmado. El secundario conserva sólo lectura. [Pantallas](PHASE_A_SCREEN.md#cualificación-de-la-ventana-nativa) | Se amplía a cuatro paneles y a las 19 vistas del inspector, con posición revisada. [Selección por ID](PHASE_A_SCREEN.md#selección-de-un-portal-del-chat) en Portales con acuse v4. | La CI de 8e03ec23 acreditó cuatro transcripciones en la ventana exacta. Codex real seleccionó el segundo enlace en la ventana nativa con acuse v4. [A-60](PHASE_A_SCREEN.md#cuatro-paneles-y-teclado-en-macos) acreditó cuatro chats con Codex, el foco al recuperar la ventana, la navegación y el teclado. |
| 17 `secrets` | A-38 Secretos | La prueba nativa acreditó el campo de desbloqueo protegido y el reinicio bloqueado. El ensayo con el adaptador de Tavily y datos de prueba comprobó la revocación antes del siguiente despacho y los recibos sin valores secretos. [Bóveda](PHASE_A_SECRETS.md#cualificación-de-la-bóveda-local) · [Búsqueda actual sin clave](PHASE_A_WEB_SEARCH.md) | Quedan el Llavero de macOS, los orígenes `env`, `file` y `exec`, y la salida genérica. | Quedan por comprobar el alta, la rotación en la app y el uso de referencias con cuentas reales. El dueño escribe la frase de paso y las credenciales de esas cuentas. La revocación en el emisor es independiente. |

### Sesiones, herramientas del perfil y resultados

| # y herramienta | Familias de la matriz | Implementado | Variantes y límites | Evidencia y verificaciones pendientes |
| --- | --- | --- | --- | --- |
| 18 `sessions` | A-14 Catálogo de sesiones, A-17 Propiedad y colaboración | Codex real fijó y agrupó dos chats y asignó un responsable sin concederle acceso al historial. El grupo, la asignación y los recibos persistieron al reabrir. El lote y la asignación sobre una revisión obsoleta se rechazaron sin cambios parciales. [Prueba por IPC firmado](PHASE_A_SESSIONS.md#cualificación-con-codex-real-por-ipc-firmado) | Orden, fijación, carpeta y árbol Git existente por grupo implementados. No crea ramas ni traslada chats. | [Codex por IPC](qa/paso-2-codex-20261226.json) comprobó el orden, los valores por defecto, la adhesión revisada, las carpetas y la apertura en el grupo. Cambiar HEAD invalidó la revisión y una nueva permitió crear el chat vacío. El [catálogo en la ventana](PHASE_A_SESSION_CATALOG.md) confirma grupo y árbol. La [prueba de A-17](PHASE_A_COLLABORATION.md) confirma la atribución y la retirada de membresía. |
| 19 `sessions_send` | A-20 Coordinación, A-09/A-50 relacionadas | Inicio, guía de turno activo y continuación de un envío entre dos chats privados con recibos ligados a las ejecuciones. La integración sintética también acreditó la recuperación tras reabrir el perfil. [Envío entre sesiones](PHASE_A_SESSIONS_SEND.md#cualificación-entre-dos-chats-de-prueba) | Falta pausar el mismo turno del proveedor, condicionado a su soporte oficial. Los destinos externos tienen alcance propio. | Codex real inició un turno en B, lo reanudó una vez y rechazó la repetición. Los recibos de A y B confirmaron la aceptación de la guía para el turno activo exacto. Ese turno terminó con limpieza confirmada y devolvió el marcador indicado. [Cualificación nativa](PHASE_A_A20_NATIVE.md) |
| 20 `sessions_yield` | A-20 Coordinación, A-08/A-12 relacionadas | La integración acreditó cierre confirmado, contexto de A, autorización de B, rechazo desde C y reanudación única tras reabrir el perfil. [Cesión](PHASE_A_SESSIONS_YIELD.md#cualificación-de-la-cesión-entre-chats) | Codex real acreditó la [cesión al hijo](PHASE_A_A20_NATIVE.md#cesión-y-cancelación) y la cancelación sin archivo ni sucesor. El rechazo de la tarjeta invalidada se comprobó con proveedor sintético. Retomar el mismo turno remoto depende de soporte oficial. | Codex real confirmó el cierre de A y la continuación única desde B. El sucesor recuperó el marcador de A y el punto de continuación. Se rechazaron el intento de C y la repetición de B. [Cualificación nativa](PHASE_A_A20_NATIVE.md) |
| 21 `skill_workshop` | A-45 Taller y versiones, A-44 Biblioteca relacionada | Codex real creó, editó, archivó y restauró una habilidad por IPC firmado. La reversión recuperó los bytes de la primera versión. Sólo una solicitud separada del dueño habilitó el manifiesto para un chat nuevo. Swift verificó la confirmación de biblioteca. [Prueba](PHASE_A_SKILL_WORKSHOP.md#cualificación-con-codex-real-por-ipc-firmado) | Binarios inertes de hasta 8 KiB, [parches únicos y lectura de versiones](PHASE_A_SKILL_WORKSHOP.md#parches-de-texto-y-consulta-de-versiones) en rutas declaradas, incluidas subcarpetas. El [alta de rutas nuevas](PHASE_A_SKILL_WORKSHOP.md#alta-de-rutas-desde-el-taller) crea el recurso y modifica el manifiesto en una sola revisión. El [recibo del taller](PHASE_A_SKILL_WORKSHOP.md#recibos-de-recursos-con-rutas-largas) conserva rutas de 512 bytes. Quedan otros catálogos. | [Con Codex](PHASE_A_SKILL_WORKSHOP.md#altas-y-parches-con-codex) se comprobaron rechazo y alta de texto y binario, rutas de 512 bytes, parche, consulta histórica y reversión. La habilitación se hizo por separado desde el controlador de QA. |
| 22 `subagents` | A-20 Subagentes y objetivos, A-67 Workers remotos opcional | La integración firmada comprobó las dos generaciones locales, las aprobaciones desde el chat raíz, los recibos correlacionados tras reabrir y la cancelación en cascada. [Subagentes](PHASE_A_SUBAGENTS.md#cualificación-de-la-delegación-recursiva-local) | Workers externos y swarm distribuido requieren elegir otro alcance. | Codex real delegó hasta el nieto con aprobaciones desde la raíz. Se verificaron los bytes y la huella del archivo aprobado. `list` y `wait` consultaron el hijo exacto y `stop` canceló al hijo y al nieto. El archivo del efecto cancelado quedó ausente. [Cualificación nativa](PHASE_A_A20_NATIVE.md) |
| 23 `theme` | A-61 Temas y dashboards | Codex real importó las dos paletas. Una ventana de Jarvis recuperó el modo oscuro, mostró ambas revisiones, aplicó claro y oscuro y conservó la configuración tras rechazar otra importación. [Temas](PHASE_A_THEME.md#cualificación-con-codex-real-y-ventana-nativa) | Importación desde JSON local, HTTPS público y extensiones habilitadas con revisión de huella y paletas. Quedan otros formatos. | Se comprobó por IPC la copia local y la invalidación de la propuesta al desactivar la extensión. [Codex](qa/paso-2-codex-20261226.json) consultó la selección en claro y oscuro y tras reiniciar. Pendientes el selector, la URL real y el uso de la extensión en la ventana de Ajustes. |
| 24 `tts` | A-55 TTS y voz, A-58 Reproducción relacionada | Codex real generó el WAV en el chat. Jarvis abrió la vista previa y guardó una copia idéntica. El dueño confirmó que escuchó la frase completa. [Síntesis](PHASE_A_TTS.md#cualificación-del-wav-con-codex-real) | Entrega revisada del WAV como documento por Telegram. Otros canales y motores remotos requieren elección. | Recorrido local verificado. Falta el envío mediante el bot real. |
| 25 `web_search` | A-33 Búsqueda y referencias | Codex real obtuvo tres fuentes con Parallel Search sin clave. Jarvis conservó el recibo completo y su enlace abrió en Chrome la URL exacta de IANA. [Prueba nativa](PHASE_A_WEB_SEARCH.md#cualificación-nativa-con-codex-real) | Proveedor único, consulta aprobada y resultados externos sujetos a la cuota de acceso sin clave. | El recorrido solicitado quedó verificado en un Mac. |

## Herramientas sujetas a decisión o aplazadas

| Herramienta | Estado y condición |
| --- | --- |
| `code_execution` | Decisión sobre el modo experimental para componer herramientas en un programa controlado (A-32). |
| `decision_evaluate` | Decisión sobre evaluación, revisión y asistencia automatizadas (A-77). |
| `image_generate` | Elección de proveedor de generación de imágenes (A-57). |
| `music_generate` | Elección de proveedor de generación de música (A-57). |
| `video_generate` | Elección de proveedor de generación de vídeo (A-57). |
| `transcripts` | Elección de integración para capturar e importar reuniones. Jarvis ya transcribe audio adjunto autorizado (A-66). |
| `x_search` | Elección de proveedor y credencial para la búsqueda en X. |
| `mobile_ui` | Aplazada. El dueño dejó iPhone para otra ocasión y Android sigue pendiente de decisión (A-74). |

## Las 12 familias sin seleccionar o aplazadas

La matriz clasifica nueve como opcionales o experimentales, A-22 como proveedor
adicional por elegir y A-74/A-75 como plataformas pendientes. Ninguna pertenece a
la categoría `base_nativa_openclaw` de la matriz. Se conservan para la
comparación completa. Adoptarlas requiere ampliar el alcance.

| Familia | Capacidad |
| --- | --- |
| A-22 | Proveedores de IA alternativos y selección de modelo entre ellos. |
| A-27 | Motores opcionales de memoria, wiki y migración de corpus. |
| A-32 | Modo de código y llamadas compuestas. |
| A-57 | Generación de imágenes, música y vídeo. |
| A-65 | Tablero de trabajo con tareas y coordinación persistente. |
| A-66 | Reuniones, telefonía, correo y bitácora. |
| A-67 | Trabajadores remotos, entornos, sesiones en la nube y escritorio remoto. |
| A-74 | Clientes y nodos iOS y Android. |
| A-75 | Distribuciones para Linux y Windows, modo sin interfaz y alojamiento. |
| A-76 | Claws y catálogo, creación e incorporación de agentes. |
| A-77 | Asesoría, revisión automática de cambios y asistencia de decisión. |
| A-78 | Importadores y migración desde sistemas externos. |

## Participación del dueño

Las credenciales, los permisos de macOS y la aprobación de efectos reales
corresponden al dueño. Pedirlos
solo al llegar a la operación concreta. Reutilizar un mismo perfil de QA
vigente cuando sea compatible con el aislamiento de la prueba.

Las variantes amplias se conservan en la última columna de la matriz y en
las actas. Por ejemplo, la PTY [limita la ejecución a un proceso](PHASE_A_MAC_PATCH_PTY.md).
La escucha ambiental, el guardado automático de conversaciones, el cifrado
integral, otros orígenes de secretos y los plugins ejecutables no se han
acreditado. No debilitar las restricciones actuales para ensayar esas variantes.

## Cómo retomar el trabajo

1. Leer este punto de reanudación, [las reglas del repositorio](../../AGENTS.md),
   [el cruce](OPENCLAW_TOOL_CROSSWALK.md), [la matriz](OPENCLAW_BASELINE_PARITY.json)
   y la evidencia enlazada del punto activo. Verificar el commit actual y
   distinguir el estado vigente de los hitos históricos.
2. Seguir el [punto de reanudación](#punto-de-reanudación). Si está bloqueado,
   elegir un criterio abierto de la tabla de verificación y registrar por qué.
   Reabrir un recorrido cerrado solo ante una regresión, evidencia contradictoria
   o un cambio que afecte a ese resultado. Una ampliación tiene su propio caso.
   La antigüedad de un acta por sí sola no justifica repetir la operación.
3. Antes de cambiar código, anotar el ID, la conducta observable que falta, el
   flujo de Jarvis que se ampliará, la fuente de OpenClaw fijada y el criterio
   de aceptación. Si la evidencia disponible deja una duda, revisar esa parte
   de la referencia con REA. Registrar fuente, huella, ID de evidencia y
   qué sigue sin confirmarse.
4. Implementar ese criterio con código propio y reutilizar los contratos de
   Jarvis. Mantener la revisión de efectos y permisos del dueño. Para los
   efectos que se amplíen, comprobar el caso permitido y los casos aplicables
   de denegación, cancelación, revocación o resultado incierto. Los
   proveedores, canales, plataformas y experimentos por elegir siguen en sus
   apartados hasta que haya una decisión explícita.
5. Registrar por separado **implementación**, **prueba sintética en CI** y
   **comprobación real** cuando se requiera una cuenta, TCC o hardware. La CI
   de producto corresponde al SHA probado. Usar los controles del repositorio
   y publicar desde `main`. Las suites completas se ejecutan en GitHub Actions.
6. Actualizar el cruce, la matriz y el punto de reanudación según la evidencia.
   Cerrar sólo el criterio observado. Conservar las variantes restantes, las
   omisiones y los fallos relevantes. La fase B se retoma cuando el alcance
   acordado de la fase A esté acreditado.

## Historial de comprobaciones

<details>
<summary>Actas, intentos y prioridades anteriores al corte. Para continuar rige el punto de reanudación de arriba.</summary>

1. **Comprobado por IPC con Codex real.** Los puntos 1 y 20 de A-20
   cubren el [reparto de presupuesto, la relectura, la cesión al hijo y la cancelación](PHASE_A_A20_NATIVE.md#presupuesto-y-cesión-al-hijo-con-codex).
   La pausa de un turno remoto sigue dependiendo del proveedor.
2. **Nueve recorridos comprobados por IPC con Codex real.** El
   [acta de Codex](qa/paso-2-codex-20261226.json) amplía el
   [ensayo con proveedor sintético](qa/paso-2-20261226.json) de tareas,
   flujos, paneles, sesiones, temas y parches. La CI de macOS confirmó la
   descarga en Chrome. El [recorrido con Codex y la app](qa/relay-portales-reinicio-20261226.json)
   comprobó la navegación del relay 0.2.0, el lote obsoleto, el aislamiento,
   la descarga de 28 bytes, la huella en disco y la revocación.
   Reservar GitHub y la entrega del WAV por Telegram para sus cuentas y
   destinos de prueba autorizados.
3. **Síntesis comprobada en la ventana y por IPC.** En [A-12](PHASE_A_CONTEXT_WINDOW.md)
   la propuesta y la síntesis conservada tienen la misma huella. Tras reiniciar,
   se recuperaron las referencias sin repetir acciones. El proveedor aceptó el
   diagnóstico por encima de la ventana anunciada. Falta su rechazo real.
4. **Comprobado con Codex y la ventana nativa.** En los puntos 15 y 16
   se seleccionó el [segundo portal por ID](PHASE_A_PORTAL.md#portales-con-el-mismo-destino).
   La ventana mostró una sola marca y confirmó el destino antes de
   establecer conexiones. Dos lectores locales verificaron el corte
   de esa emisión y la continuidad del otro chat.
5. **Comprobado con Codex real.** En [A-45](PHASE_A_SKILL_WORKSHOP.md#altas-y-parches-con-codex)
   se sustituyó una coincidencia en un recurso anidado. Leer la versión
   anterior y rechazar un parche obsoleto preservaron la versión actual.
6. [Retirada local comprobada en la app](PHASE_A_REMOTE_NODES.md#comprobación-nativa-de-la-retirada)
   del punto 8 (A-71). Se observaron el rechazo y la retirada de v1,
   la protección de v3 y v2, la interrupción en otra carpeta y el arranque
   de la versión recuperada. El acta distingue el defecto de presentación
   del resultado en disco. El paso 8 sigue siendo independiente.
7. **Comprobado con Codex y el supervisor nativo.** En A-01/A-02 se
   separó la solicitud del [reinicio del servicio](PHASE_A_REMOTE_NODES.md#reinicio-del-servicio-local-desde-el-chat).
   Se descartó una, se confirmaron dos reinicios y se comprobó el borrador
   en el segundo. Otra quedó sin confirmar. Con un portal activo en B,
   el servicio rechazó el reinicio de A y mantuvo el enlace.
8. **Comprobado con Codex y la app en macOS.** En A-71 se probaron
   `update_local` y `rollback_local` con cuatro propuestas, una copia
   posterior a cada turno y dos chats. Los rechazos por IPC conservaron
   la selección. La ventana nativa permitió aplicar v2 y volver a v1.
   El [acta](qa/a71-propuestas-nativas-20261227.json) distingue la
   comprobación en disco, el arranque real y la corrección de la interfaz.
9. **Transporte comprobado con GitHub y Codex reales.** En A-64 se
   comprobó el destino de la PR #2 por IPC firmado. Tras un rechazo
   explícito sin publicación, el servicio registró otra decisión y una
   única subida. Los 69 bytes descargados coincidieron y la PR quedó
   intacta. El [acta](qa/a64-pr2-adjunto-20261227.json) distingue el
   registro de la decisión de la visibilidad de la tarjeta.
10. Para el punto 11, A-52, usar el bundle de CI con dos perfiles en el
    mismo Mac. Comprobar el permiso en Dispositivo Mac antes de la orden.
    Obtener una posición autorizada, revocar y verificar que el recibo de
    la siguiente orden quede sin coordenadas. Conservar solo el diagnóstico
    si falla y nunca publicar una posición en el acta.
11. En A-52, con dos perfiles de la misma revisión de CI, hacer que
    el dueño permita los avisos en el receptor. Aprobar un aviso de prueba,
    comprobar su entrega en ese Mac y cotejar el recibo. Revocar el permiso
    antes del siguiente envío y verificar que no se muestre otro aviso.
12. **Comprobado por IPC con Codex real.** En el punto 21, A-45, se
    rechazaron y aprobaron altas independientes de texto y binario inerte.
    Se verificaron ruta, tamaño, huella, reversión y deshabilitación.
    Una petición de gestión separada habilitó el manifiesto de prueba y
    otra lo deshabilitó.

**Prioridad histórica con el dueño disponible.** Paso 10, A-52, en dos perfiles de la misma revisión
en un Mac. Comprobar primero la disponibilidad del permiso de ubicación.
Si no se puede conceder, conservar el diagnóstico sin coordenadas y pasar
al paso 11 de avisos. Los permisos reales de macOS los concede el dueño.

**A-64, punto 9.** Conservar la [PR privada #2](https://github.com/GuillerJr/jarvis-qa-publicacion/pull/2)
en borrador. La #1 ya se fusionó. La prueba de `10df5155` solo acreditó
la preparación y dos lecturas caducadas. El [recorrido de `36a61d88`](PHASE_A_PRODUCT_COORDINATION.md#adjunto-de-la-pr-2-con-github-y-codex-reales)
acreditó la lectura, el rechazo explícito, la subida y los bytes remotos.
El recibo mantiene sin verificar la visibilidad del archivo. No repetir
la subida ni editar la PR. La edición requiere otra aprobación.

El dueño informó que no veía la tarjeta. La clave de cliente del perfil
no identifica quién pulsó el botón. La [prueba de ventana de CI](../../native/JarvisDesktop/Tests/AppLayoutTests/GitHubPublicationReviewTests.swift)
comprueba «Ver solicitud en el chat» con una tarjeta sintética. Para
acreditar el recorrido manual desde «Comprobar destino del adjunto…»,
usar el destino simulado sin otro token real. Siguen pendientes la
prueba externa de `adopt_workspace` y otras transiciones de PR.

**Avance de A-52.** En dos perfiles con `27655871` pasaron el enlace,
el [rechazo de ubicación y avisos y la caducidad del aviso](PHASE_A_REMOTE_NODES.md#rechazo-y-vencimiento-en-el-receptor-nativo).
Los tres recibos quedaron sin efecto y sin datos. En la copia corregida
`aee62ab2` se verificó que la solicitud de ubicación sin permiso permite
pedirlo y bloquea «Autorizar en este Mac», incluso con otra operación
seleccionada. Se repitió la caducidad del aviso. Faltan los tramos positivos y la
revocación de los pasos 10 y 11. Los permisos los concede el dueño.

**Vigésima cuarta tanda.** El [recorrido de A-71](PHASE_A_REMOTE_NODES.md#actualización-y-reversión-con-codex-real)
usó los artefactos de `2fde21fc` y `cefd623c`. La instalación pasó
por v1, v2 y v1 con sus 173 archivos cotejados por versión. El perfil
se conservó y el servicio obtuvo otra identidad. Se retiró el volumen
después de cerrar la app recuperada desde su menú. La distribución
remota firmada continúa pendiente.

La repetición de la ventana con `e5ad244a` usó un proveedor sintético.
Pasaron el aviso de propuesta revisada y la caducidad real de la tarjeta
con 28 segundos restantes, sin alterar v2. El apartado `native_regression`
del acta distingue este resultado de los cuatro turnos con Codex. La
supervisión de trabajos concurrentes se corrigió después de observar que
el cambio de chat requería actualizar el estado manualmente.

**Criterio de admisión de A-71.** REA confirmó en OC-40Y y OC-40Z de
`1e3ff306` las fuentes de vigencia y confirmación del resultado. Al
solicitar aprobación en Recuperación, la tarjeta debe respetar lo que
queda de los 120 segundos de revisión. Comprobar una solicitud tardía,
el vencimiento sin publicación y la decisión válida dentro del plazo.
Registrar la propuesta del chat, la decisión de mantenimiento y la versión
realmente elegida por separado.

**Criterio visual de A-71.** En Recuperación, REA observó que la pantalla
de éxito de v2 también decía «La versión local sigue igual». Tras validar
una revisión, su propuesta se consume. Distinguir ese estado de una
consulta pendiente, incluso al descartar la revisión. Un cambio de turno o
chat no debe heredar el aviso ni bloquear una propuesta diferente. Comprobar
ambas acciones sin deducir el resultado del texto del modelo.

**Criterio de supervisión de A-71.** En la comprobación nativa de
`e5ad244a`, la app mantuvo bloqueado el cambio de conversación después
de terminar la actualización y las lecturas del servicio, hasta pulsar
«Actualizar estado». Conforme a la separación de intento y resultado
revisada en OC-40Z, Recuperación debe consultar el estado hasta el cierre
de los trabajos que detectó, dentro del límite de consultas. No debe
apropiarse de operaciones, resultados ni permisos de otro cliente.

**Criterios para el paso 2.** Se retomaron las selecciones de OpenClaw
`1e3ff306` con REA sin ejecutar la referencia.

- A-46/A-47, OC-40L. Los recibos de `automations` deben conservar en
  JSON la identidad y la revisión de la secuencia o tarea, incluso al
  superar 512 bytes. Para una secuencia comprobar estado, cursor y
  número de pasos. Excluir títulos e instrucciones de la vista durable.
  Cotejar evento, recibo y huella de la respuesta íntegra del modelo.
  Verificar edición en pausa, rechazo obsoleto y persistencia.
- A-35, OC-40C. En una pestaña aislada con la extensión 0.2.0, comprobar
  que la navegación cambia el documento, invalida las referencias viejas
  y permite descargar solo los bytes revisados del mismo origen de QA.
  Mantener separado el uso de Chrome real del uso de Codex real.

**Vigésima tercera tanda.** Se usaron los artefactos de [CI de
`2fde21fc`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52020134748).
El [acta de Chrome, portales y reinicio](qa/relay-portales-reinicio-20261226.json)
distingue siete turnos de navegador, tres de selección y cinco solicitudes
del servicio. Se conservan los límites de las pruebas y los intentos sin
confirmación. El máximo temporal medido dentro del volumen fue de 72,8 MiB.
Se retiró el volumen. La regresión en CI de la acción individual de Chrome
usa un proveedor sintético. En el recorrido con Codex se utilizó un lote.

**Criterios del recorrido nativo.** Sobre OpenClaw `1e3ff306`, REA
volvió a contrastar el documento de Chrome (OC-40C), la selección de
portales (OC-40R/S) y el relevo de procesos (OC-40W/X).

- A-35. El host firmado debe distinguir el rechazo de una acción individual
  con referencia caducada de la pérdida del acuse tras el despacho. Exigir
  cero peticiones al denegar y una sola publicación con aprobación nueva.
- A-60/A-62. Verificar la etiqueta visible y el ID del segundo portal en la
  ventana con Codex. Cerrar su emisión sin cortar la de B.
- A-01/A-02. Separar solicitud, descarte y reinicio efectivo. Comprobar
  identidad, historial y borrador tras el relevo. Con un portal activo
  impedir el cierre. El aviso debe distinguir la pausa de la app del
  cierre de la cuenta del proveedor.

**Vigésima segunda tanda.** En `0d30b121` se completaron nueve casos
con Codex oficial por IPC firmado. En los 73 turnos de control hubo 45
aprobaciones y ocho denegaciones. Se comprobaron siete reinicios del
servicio y del proveedor. Los dos pasos del flujo y la ocurrencia
anticipada se contabilizaron aparte. Se excluyeron tres intentos en los
que Codex terminó un turno sin recibo de la herramienta. Se repitieron
en escenarios nuevos. El [acta](qa/paso-2-codex-20261226.json) registra
ambos resultados, la cuota y la retirada del volumen. Las importaciones
de temas usaron el protocolo de Ajustes y Codex consultó la selección.
Quedan las comprobaciones visuales y la descarga real de un tema HTTPS.
La [CI del mismo código](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52015665956)
comprobó Chrome real por separado.

**Vigésima primera tanda.** Se reexaminaron ocho selecciones REA ya
inventariadas, con 41 fuentes distintas y todas las huellas coincidentes.
Se corrigieron los recibos de tareas, secuencias, paneles y temas que
quedaban cortados al superar 512 bytes. La [primera CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52010888091)
corresponde a `9cfa158d`. Las comprobaciones posteriores de integración
usaron el servicio real con un proveedor sintético. Se verificaron
73 turnos de control con 53 decisiones, ocho de ellas negativas. Las
pruebas locales usaron volúmenes con cuota y cierre confirmado.
El [acta](qa/paso-2-20261226.json) distingue la CI inicial, las selecciones
focales, el ensayo y el acceso que quedó pendiente. Se conservan los
estados parciales de la matriz.

**Vigésima tanda.** El acceso oficial se completó en un perfil nuevo.
El [acta de Codex](qa/fase-a-codex-20261226.json) de `f37787b6` reúne los
pasos 1, 3, 5 y 12 y la parte por IPC del paso 4. Incluye los casos
rechazados, las reservas de consumo y el reinicio de Jarvis y Codex.
El pico temporal del volumen fue de 27,8 MiB y su retirada quedó confirmada.
La [CI de la revisión](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52001556977)
terminó después de la comprobación local. Pasaron 5.633 pruebas Python
en Ubuntu (48 omitidas), 5.680 en macOS (una omitida), 11 del relay
y 1.023 de Swift. También pasaron el bundle y la instalación aislada.

**Decimonovena tanda.** Se reprodujo el corte de `portal_list` en el
byte 512. Tras la corrección pasaron 78 casos focales con cierre y
limpieza confirmados. El [acta](qa/a60-a62-portales-20261226.json)
distingue el servicio y las conexiones locales reales del modelo y el
receptor de ventana sintéticos. La prueba de AppKit en CI ahora exige
dos destinos WebSocket idénticos y la marca del segundo ID.

**Criterio local de A-60/A-62, puntos 15 y 16.** En el paso 4, dos
portales de A y otro de B deben poder compartir etiqueta, ruta y puerto.
El listado de A debe conservar ambos identificadores sin filtrar el de B
ni la URL privada. Destacar el segundo por su ID con acuse de ventana
debe dejar el origen sin conexiones. Abrirlo y cerrarlo durante la emisión
debe conservar el primero y el flujo de B. La selección por Codex real
requiere la cuenta. Se revisaron con REA las selecciones OC-40R y OC-40S
de OpenClaw `1e3ff306abaff29f03e7668d53b01c07f10294ac`.

**Decimoctava tanda.** El acceso oficial de A-20 caducó sin conexión
confirmada y se retiró el perfil aislado. Se avanzó en los pasos 5 y 12
de A-45 al detectar que los recibos de alta podían quedar incompletos.
Se reprodujeron dos fallos de JSON con rutas válidas. Tras la corrección
pasaron los 65 casos de la selección supervisada, con siete regresiones
nuevas y limpieza confirmada. Las familias y sus comprobaciones con
cuenta real siguen abiertas.

**Criterios de la tanda del 26 de diciembre**

La referencia sigue fijada en OpenClaw `1e3ff306abaff29f03e7668d53b01c07f10294ac`.
Se volvieron a analizar con REA cuatro selecciones ya inventariadas. Las
huellas coinciden con [el registro](REA_COVERAGE.json). La lectura estática
no acredita ejecución de OpenClaw. [Identidades de la revisión](qa/a20-a45-20261226.json)

- **A-20, puntos 1 y 20**. OC-40A y OC-40N. Desde un chat con presupuesto,
  volver a consultar el resultado con el saldo restante debe contar una sola
  ejecución del hijo. Si se cancela la espera sin consumo confirmado, el hijo
  debe terminar y su resultado seguir disponible por IPC. Una nueva consulta
  facturable debe quedar bloqueada. Al ceder el turno, el padre debe cerrar
  aunque el hijo espere autorización para escribir. Sólo el hijo autorizado
  puede iniciar la continuación. Cancelar el objetivo debe invalidar la
  tarjeta y dejar el archivo y el sucesor ausentes.
- **A-45, punto 21**. OC-40T y OC-41D. Al añadir y consultar desde el taller
  un recurso de texto o binario, el recibo de la ejecución y el del evento
  deben conservar la ruta de hasta 512 bytes, la revisión y las dos huellas
  en JSON legible. La vista de auditoría debe excluir los textos del
  manifiesto y los datos del recurso. El límite genérico de 512 bytes
  puede cortar incluso una ruta válida antes de terminar el objeto.

**Decimoséptima tanda.** La [CI del taller](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/51909174036)
aprobó ambos trabajos. Con su app se comprobó el paso 6 en macOS.
El [acta de A-71](qa/a71-retirada-nativa-5c5deeb5.json) recoge el
selector, las huellas y los recibos. El cambio posterior descarta los
resultados anteriores de Recuperación e incorpora pruebas de regresión
Swift e integración por IPC. La [CI del cambio](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/51913976290)
aprobó 5.624 pruebas Python en Ubuntu con 48 omisiones, 5.671 en macOS
con una omisión, 1.023 Swift y 11 del relay. Pasaron la compilación
autocontenida y la instalación sin red. El [segundo recorrido](qa/a71-regresion-nativa-70680698.json)
confirmó el cambio de plan y el diagnóstico del respaldo anterior.
Las observaciones de REA sobre Jarvis mantienen el recuento de 150 lotes
y 650 rutas de OpenClaw.

**Decimosexta tanda.** OC-41D lleva la cobertura a 150 lotes y 650 rutas
TS/JS únicas. El taller incorpora `add_file` y `add_binary`. Pasaron
147 casos Python en dos selecciones con limpieza confirmada. El límite
de 100 casos por selección se mantuvo. Se añadieron tres pruebas nativas
de aprobación para CI. La [ejecución de avisos](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/51908531781)
ya pudo iniciar ambos trabajos. Verificar la CI del commit que incorpora
el taller para comprobar los dos incrementos juntos.

**Decimoquinta tanda.** OC-41C lleva la cobertura a 149 lotes y 649 rutas
TS/JS únicas. [Avisos del nodo Mac](PHASE_A_REMOTE_NODES.md#avisos-del-nodo-mac-y-comprobación-de-entrega)
añade la comprobación firmada y distingue la aceptación de la entrega por
identificador. Pasaron 136 casos Python con una omisión y 40 casos nativos.
Las selecciones fueron focales. Queda la prueba con avisos de macOS.
La [CI de partida](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49071509608)
estaba bloqueada por facturación. Verificar la revisión que se vaya a usar.

**Decimocuarta tanda.** OC-41B lleva la cobertura a 148 lotes y 646 rutas
TS/JS únicas. El [diagnóstico de ubicación](PHASE_A_REMOTE_NODES.md#diagnóstico-de-ubicación-en-el-mac-que-recibe-la-solicitud)
ya distingue permiso, servicio, plazo y muestra. Pasaron 61 casos Python
y 39 nativos en selecciones focales con limpieza confirmada. Estos últimos
incluyen los 14 de aprobación de la tanda anterior. La [CI de A-64](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49070837451)
no arrancó por facturación. Verificar la CI de la revisión que se utilice
antes de las pruebas con cuentas y sensores reales.

**Decimotercera tanda.** OC-41A lleva la cobertura a 147 lotes y 644 rutas
TS/JS únicas. A-64 admite dos orígenes para adjuntos nativos y bloquea el
uso de una credencial de bóveda limitada a la API. Con GitHub simulado
pasaron 195 casos Python en tres selecciones, con dos omitidos, y 14 casos
nativos de aprobación. Se confirmó la limpieza de los cuatro volúmenes.
La [CI anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49069241317)
quedó bloqueada por facturación antes de iniciar los trabajos. Comprobar la
ejecución del SHA vigente antes de la prueba con cuentas reales.

**Duodécima tanda.** OC-40Y y OC-40Z llevan la cobertura a 146 lotes y
639 rutas TS/JS únicas. A-71 admite la propuesta desde el chat y la
revisión local de actualización o reversión por el dueño. El recibo
de la propuesta no acredita un cambio de versión. También se corrigió
el respaldo cuando la primera notificación estaba desactivada. Pasaron
63 casos focales de propuestas, mantenimiento y recuperación del producto
con proveedor sintético y limpieza confirmada. La [CI del commit de partida](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49028419081)
quedó bloqueada antes de ejecutar los trabajos por la facturación de GitHub.
Comprobar la ejecución del SHA vigente antes del recorrido real.

**Undécima tanda.** OC-40W y OC-40X elevan la cobertura a 144 lotes de REA
y 631 rutas TS/JS únicas. Se añade la solicitud revisada de reinicio del
servicio local. También se protege la clave de una versión apartada tras
interrupción y se incluye la reconciliación de Telegram en la declaración
de mantenimiento que extrae el empaquetador. La selección complementaria de
98 casos de actualización y retirada pasó con limpieza confirmada.
También pasaron 88 casos de la selección de reinicio, incluido el relevo
de dos procesos del núcleo con proveedor simulado. Ambas selecciones se
solapan. La [CI de la retirada inicial](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49025966179)
pasó en macOS y Ubuntu para `af559e49`.

Una prueba con los avisos activos reprodujo la pérdida de la solicitud
al tramitar su propio aviso de fin de turno. El turno que la programa
omite ese aviso y conserva su recibo. Pasaron 22 casos focales de reinicio
y avisos con limpieza confirmada, incluidos el control de avisos ordinarios
y el relevo de procesos con las funciones de producto activadas.

**Décima tanda.** OC-40U y OC-40V completan 142 lotes de REA con 624 rutas
TS/JS únicas. A-71 incorpora el inventario y la retirada de una copia antigua
por el dueño. Las pruebas de fallo abarcan el cambio de identidad, la
cancelación parcial y la recuperación con la pareja protegida. Pasaron 94
pruebas focales de Python bajo supervisión, con un máximo de 16,27 MiB
temporales y limpieza confirmada. Incluyen el rechazo de permisos de solo
lectura por IPC firmado, una negativa explícita, la comprobación del plan de
arranque y la reversión tras un fallo parcial. La
[CI del incremento anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49023222185)
aprobó `fc6ff5f5` con 5.510 casos Python en macOS, 5.463 en Ubuntu, 961 en
Swift y 11 del relay. Esa ejecución precede a la retirada.

**Novena tanda.** OC-40T completa 140 lotes REA con 616 rutas TS/JS
únicas. A-45 añade `versions`, `view` de una revisión anterior y `patch`
para un único fragmento. Se preservan las rutas declaradas y la aprobación
separada para activar la habilidad. La selección supervisada de Python
pasó 65 casos de almacenamiento, IPC, catálogo y cruce, con 4,49 MiB
temporales como máximo y limpieza confirmada.

**Octava tanda.** OC-40R y OC-40S llevan el registro a 139 lotes REA
y 615 rutas TS/JS únicas. A-62 añade texto local en vivo con límites
por conexión y por enlace. A-60 permite destacar un portal concreto en
la ventana de origen. La selección del panel, la apertura del enlace
y el contenido que entregue el servicio son tres hechos independientes.
Las cuatro selecciones focales de Python pasaron 244 casos (66, 69, 32
y 77), con un pico temporal inferior a 4 MiB por selección y limpieza
confirmada. Para probar el cierre antes de que la ventana reclame la
operación se renovó la revisión tras la aprobación que cambia la generación
del perfil. La CI de [cb2bb09d](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49005547690)
validó la tanda anterior de A-12. La [primera ejecución de portales](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/49021576582)
pasó los dos casos de WebKit y falló en la prueba de la ventana nativa.
La corrección comprueba la etiqueta visible en la ventana activa. Consultar
la CI del SHA posterior para el resultado conjunto con A-45.

**Séptima tanda.** A-12 añade un límite conjunto con reserva para la
entrada pendiente, estimación por hilo si Codex informa su ventana y
síntesis opcional con confirmaciones independientes. OC-40Q eleva el
registro a 137 lotes REA y 612 rutas TS/JS únicas. La primera selección
ampliada pasó 92 casos de Python. Tras revisar el rechazo previo al envío,
el saldo, la limpieza y el corte entre dos compactaciones, pasaron 99
casos focales con proveedor sintético y limpieza confirmada. Las selecciones
se solapan.
Verificar las suites completas y la compilación en la CI del SHA exacto.
La prueba con cuenta real sigue abierta.

**Sexta tanda.** La revisión OC-40P eleva el registro a 136 lotes REA
con 608 rutas TS/JS únicas. Pasaron 151 casos de Python bajo supervisión
en tres selecciones (48, 81 y 22). El perfil de prueba de contexto usa
el temporal asignado por el supervisor. Consultar la CI del SHA exacto
para verificar las suites completas, el bundle nativo y los paquetes.

- A-12. Revisión previa en bytes con el recuento de omisiones y recibos,
  límite de mensajes, identidad de operación y huella del contexto.
- A-20 y A-46/A-47. Exigir una decisión de un uso en turnos guiados y en
  tareas programadas. Impedir que se guarde permiso para otro turno.
- A-29 y A-63. Calcular el modo Git según el bit de ejecución del dueño.
  Para binarios y publicación se mantiene el rechazo si hay cualquier
  permiso de ejecución.
- A-45 y A-61. Escribir los mismos bytes de un recurso importado conserva
  la versión de la habilidad y su estado de activación. El selector de
  temas de extensiones requiere un recurso declarado como JSON.

**Quinta tanda implementada.** El registro reúne 135 lotes REA con 602
rutas TS/JS únicas. Las selecciones supervisadas de Python pasaron
49 y 25 casos. La [CI de 8e03ec23](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48999799495)
aprobó 5.324 pruebas Python en Ubuntu y 5.371 en macOS, 925 Swift y 11
del relay. Confirmó la compilación del bundle y las dos correcciones
nativas de A-29 y A-60.

- 18, A-14 y A-17. OC-40O y [carpeta del grupo](PHASE_A_SESSIONS.md#carpeta-al-iniciar-un-chat).
  El dueño puede elegir una carpeta admitida con revisión de un árbol
  Git existente y aprobar por separado la creación de un chat privado
  vacío. La migración a v4 conserva los metadatos anteriores. Ante una
  revocación solo se descarta el alta vacía sin vínculo.
- 2 y 20. Comprobar el recibo del turno que encoló la secuencia, pedir
  permisos de un uso e invalidar continuaciones de hijos si se retira
  la autorización antes de reanudar.
- A-29 y A-60. Mostrar las unidades de los bytes insertados. Medir las
  cuatro transcripciones desde SwiftUI en la ventana activa. Ajustar el
  inspector desde su borde visible y mantener accesible el chat al reducir
  la ventana.

**Cuarta tanda implementada**. Referencia OpenClaw `1e3ff306`. Las tres
selecciones locales supervisadas pasaron 66, 45 y 81 casos. La
[CI de 820b801b](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48998016209)
aprobó Python en Ubuntu (5.300) y macOS (5.347) y detectó dos fallos
entre los 919 casos Swift. La quinta tanda corrige las unidades del
parche y la medición de las regiones de conversación. Las comprobaciones
manuales con Codex siguen abiertas.

- 2, A-47. Controlar desde `automations` una secuencia de pasos del chat
  privado. Se exige revisión para crear, editar o reanudar entre 2 y 16
  pasos. Un chat ajeno no puede leer ni cambiar el flujo.
- 15, A-62. Permitir redirecciones HTTP locales únicamente por una ruta
  previamente revisada, en el mismo origen, con límites de saltos, plazo y
  bytes. Comprobar destino no aprobado, bucle, cierre y caducidad.
- 16, A-60. Extender `screen` al inspector de Jarvis con los destinos
  nativos del selector. Aplicar el acoplamiento a la derecha, abajo o
  ampliado de OC-38Z. Exigir aprobación y acuse de destino y posición
  sin entregar el contenido ni cerrar una app MCP activa.
- 20, A-20. Permitir al padre que cede el turno pedir una única reanudación
  al terminar el hijo identificado. Verificar que no se duplique el turno ni
  se recupere con permisos revocados o con un destino cambiado.

**Tercera tanda implementada**. Pasaron 141 casos focales de Python en dos
selecciones supervisadas. La [CI de 56bc8566](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48996847378)
aprobó Ubuntu con 5.230 casos Python y 11 del relay. Compiló la app de
macOS. La prueba del parche usó un nombre de propiedad que colisionaba con
`XCTestCase.name`, corregido en la cuarta tanda. Quedan la prueba con Codex
en chats aislados y una PR de QA con cuenta autorizada.

- A-29. [Parches por rango de bytes](PHASE_A_MAC_PATCH_PTY.md) y cambios de
  modo Git independientes con huellas, límites y verificación del resultado.
- 9, A-63/A-64. Vincular una copia local elegible a la PR del repositorio
  conectado tras revisar la rama y la revisión. Evitar adoptar otro destino.
- 7 y 23, A-61. Admitir recursos declarativos de extensiones locales
  habilitadas como fuente de widgets y temas. Comprobar permiso, identidad,
  huella y rechazo si la extensión cambia o se deshabilita.

**Segunda tanda implementada**. Pasaron 65 casos focales de Python
con cuota, incluidos TLS de prueba, IPC firmado, revocación, rechazo
y revisiones obsoletas. La [CI de ca9e87e3](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48995406349)
aprobó Ubuntu. En macOS falló la detección por tamaños de las cuatro
transcripciones. La tercera tanda usa las áreas visibles identificadas
por panel y vuelve a comprobar el caso con el resto de la suite.

- 15, A-62. Servir subrecursos locales elegidos del mismo origen, con
  autorización, límites compartidos, caducidad y aislamiento entre chats.
- 16, A-60. Extender la ventana nativa a más de dos paneles con foco,
  navegación, cierre y acuse de la ventana exacta.
- 21, A-45. Admitir recursos binarios inertes en una habilidad, con huella,
  límites, versión y reversión exacta, sin habilitarla.
- 23, A-61. Importar temas desde archivos elegidos por el dueño o JSON HTTPS
  público, con revisión previa de la descarga. Validar ambas paletas antes
  de aplicar con revisión explícita y huella del contenido exacto.

**Primera tanda implementada**. Pasaron 55 casos Python focales en volumen
con cuota para tareas, sesiones, recuperación y entrega de voz. La
[CI de b661058b](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48993923593)
aprobó las suites completas, el relay y el bundle. Pendientes las
pruebas con las cuentas y aplicaciones reales de estas ampliaciones.
Se contrastaron los contratos con fuentes de OpenClaw `1e3ff306` mediante
REA. Siguen abiertas las pruebas externas que requieren al dueño.

- 2, A-46/A-47. Desde `automations`, consultar y controlar tareas del chat
  por identidad y revisión, con aprobación y sin duplicar ejecuciones.
- 3, A-35. Ampliar el relay de Chrome con navegación y acciones sobre
  destinos autorizados, sin perder la vinculación de pestaña y conversación.
- 18, A-14/A-17. Definir y recuperar el orden de sesiones y los valores de
  grupo sin conceder permisos y sin aplicar parcialmente revisiones antiguas.
- 24, A-55/A-49. Entregar el audio sintetizado en la ruta exacta de Telegram
  previa revisión del destino y de los bytes, con bloqueo de reenvío incierto.

**A-20 · Punto 1, delegación con presupuesto de chat**. El 12 de diciembre
de 2026 se incorporó la reserva opcional del siguiente mensaje manual.
En un chat privado persistente, `agents_delegate` permite un objetivo de
fondo con su propia asignación y aprobación exacta. `agents_wait` puede
recuperar el resultado con ambos identificadores. REA OC-40A contrastó
la admisión y espera en cinco fuentes de OpenClaw `1e3ff306`.
Pasaron 98 pruebas Python y 29 Swift focales con datos sintéticos. Incluyen
exceso, revisión obsoleta, revocación, limpieza en curso y cierre justo en
el límite. [CI de `2b1ed683`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/48942795767) aprobada en Ubuntu y macOS.
[Evidencia y prueba reproducible](PHASE_A_CORE_DELEGATION.md#delegación-en-segundo-plano-con-presupuesto)

**Siguiente comprobación**. En un perfil de prueba con Codex real, verificar
el reparto desde el formulario, la aprobación separada del objetivo y la
espera posterior con saldo. Cotejar las reservas y el único recibo del hijo.
Ese recorrido requiere una conexión del dueño.

**A-34/A-35, navegador comprobado con Codex real**. Dos chats de prueba
completaron confirmación, diálogo de texto, carga y lote con aprobación
nativa. El servidor local confirmó ambos diálogos, el SHA-256 de cada
carga y el orden del lote en WebKit y Chrome aislados. El relay por
extensión también pasó: una pestaña compartida, una pestaña de control
sin efectos, rechazo de otro chat y cierre del acceso al revocar desde Chrome.
Las variantes de grupo y otros perfiles siguen fuera del contrato actual.
[Evidencia](PHASE_A_BROWSER_AUTOMATION.md#cualificación-del-relay-con-codex-real)

**A-62, portal local comprobado**. WebKit abrió el destino aprobado y
el IPC firmado rechazó desde B recuperar o cerrar el enlace de A.
El cierre y la caducidad real cortaron nuevas navegaciones, y B siguió
operativo. El cierre en vuelo se verificó por separado. La familia
A-62 sigue parcial para aplicaciones completas y destinos remotos.
[Evidencia del portal](PHASE_A_PORTAL.md#cualificación-del-portal-local-con-navegador)

**A-60, dos paneles comprobados**. La prueba nativa verificó la división
vertical, el foco de panel, la navegación entre chats y el acuse de la
ventana exacta. El trabajador rechazó el cambio con otra ventana activa
y mantuvo la revisión de la original. La familia sigue parcial para
disposiciones más amplias.
[Evidencia de `screen`](PHASE_A_SCREEN.md#cualificación-de-la-ventana-nativa)

**A-38, bóveda local comprobada**. La ventana nativa mostró el campo
seguro y el bloqueo tras reiniciar el mismo perfil. La integración
firmada de Tavily acreditó la revocación antes del siguiente despacho y
los recibos sin secretos. La familia sigue parcial para los recorridos
con cuentas reales y las variantes de almacenamiento y resolución.
[Evidencia de `secrets`](PHASE_A_SECRETS.md#cualificación-de-la-bóveda-local)

**A-14 y A-17, administración de sesiones comprobada con Codex real**.
El lote, el grupo y el responsable persistieron al reabrir el perfil
aislado. El responsable siguió sin acceso al historial. El servicio
rechazó el lote y la asignación que usaban una revisión obsoleta de B,
y preservó el cambio concurrente de B.
[Evidencia de `sessions`](PHASE_A_SESSIONS.md#cualificación-con-codex-real-por-ipc-firmado)

**A-20, coordinación comprobada con Codex real en un Mac**. El plazo y
la cancelación de `agents_wait` dejaron el trabajo delegado activo.
`sessions_send` acreditó el inicio, una reanudación y la guía del turno
exacto, que terminó con el marcador indicado. `sessions_yield` cerró el
turno y permitió una sola continuación en el chat de origen con su
contexto. `subagents` acreditó la
delegación hasta el nieto, las consultas y la cancelación en cascada.
La familia amplia conserva sus variantes abiertas.
[Evidencia nativa de A-20](PHASE_A_A20_NATIVE.md)

**A-45, `skill_workshop` comprobado con Codex real**. El taller creó,
editó, archivó y restauró una habilidad de prueba. La reversión recuperó
la primera versión del recurso. La habilidad sólo entró al contexto de
Codex tras habilitarla por separado. Swift comprobó la confirmación de
la biblioteca, incluido el rechazo sin enviar cambios.
[Evidencia de `skill_workshop`](PHASE_A_SKILL_WORKSHOP.md#cualificación-con-codex-real-por-ipc-firmado)

**A-61, `theme` comprobado con Codex real**. El tema importado se
recuperó en oscuro tras reiniciar. La misma ventana mostró las
revisiones y cambió a claro y a oscuro. Rechazar otra importación
conservó la revisión y los bytes guardados.
[Evidencia de `theme`](PHASE_A_THEME.md#cualificación-con-codex-real-y-ventana-nativa)

**A-61, `dashboard` comprobado con Codex real**. La pestaña «Notas»
quedó primera y enfocada, con su widget trasladado y redimensionado. Las dos
reaperturas conservaron la distribución. Una propuesta obsoleta dejó
intacta la edición más reciente y REA verificó el resultado en Jarvis.
[Evidencia de `dashboard`](PHASE_A_PRODUCT_COORDINATION.md#cualificación-del-dashboard-con-codex-real)

**A-55 y A-58, `tts` comprobado con Codex real**. Jarvis generó el
WAV desde el chat, abrió su vista previa y lo guardó con bytes
idénticos. El dueño oyó la frase completa desde el reproductor nativo.
[Evidencia de `tts`](PHASE_A_TTS.md#cualificación-del-wav-con-codex-real)

**A-69, asistente y Doctor**. El primer turno con Codex funcionó desde
un perfil limpio. Se confirmó la cancelación, el siguiente turno, la
revisión de carpeta, el diagnóstico de memoria y la restauración de una
copia sin activar el perfil restaurado.
[Evidencia de A-69](PHASE_A_SYSTEM_ASSISTANT.md#prueba-en-un-perfil-limpio-con-codex-real)

**A-33, `web_search` comprobado con Codex real**. Parallel Search
devolvió tres fuentes sin clave. Jarvis conservó el recibo íntegro y
abrió en Chrome la URL exacta de IANA desde su enlace.
[Evidencia](PHASE_A_WEB_SEARCH.md#cualificación-nativa-con-codex-real)

**A-46/A-47, `automations` comprobado con Codex real**. El turno
programado retomó el chat de origen y propuso el rearme con una
aprobación nueva. El segundo vencimiento persistió tras reiniciar y
se ejecutó una sola vez al reactivar el programador.
[Evidencia](PHASE_A_AUTOMATION.md#cualificación-con-codex-real-por-ipc-firmado)

**A-36/A-37, `computer` comprobado con Codex real**. Se grabaron y
reprodujeron dos pasos, se bloqueó una ventana reemplazada y se
detuvo la segunda escritura al revocar. La copia corregida bloqueó
el cambio de foco y completó la reproducción con Jarvis delante.
[Evidencia](PHASE_A_MAC_AUTOMATION.md#cualificación-de-secuencias-con-codex-real)

**A-50, recorrido privado de `conversations_turn` comprobado**. El bot
real entregó la respuesta exacta a Codex. Un mensaje ajeno durante la
espera y una respuesta a la pregunta después del vencimiento quedaron
fuera del turno. [Evidencia](PHASE_A_TELEGRAM_VOICE_MEDIA.md#prueba-con-bot-real)

**A-64, recorrido de publicación comprobado**. Jarvis creó una rama,
publicó el archivo de prueba y editó una PR existente con Codex real.
[Evidencia](PHASE_A_PRODUCT_COORDINATION.md#verificación-con-github-y-codex-reales)

**A-48/A-49, acciones privadas de `message` comprobadas**. Codex y un
bot real editaron, reaccionaron y borraron el mismo mensaje de prueba.
El dueño confirmó que «Prueba Jarvis» carece de temas. Retomar el aislamiento
con un supergrupo de QA que tenga dos temas y el bot admitido.
[Evidencia](PHASE_A_TELEGRAM_VOICE_MEDIA.md#verificación-de-message-en-telegram-real)

**A-51/A-52/A-53, cámara y pantalla de `nodes` comprobadas en un Mac**.
Pasaron los dos JPEG y el aislamiento de los recibos. Para retomar ubicación,
confirmar el permiso en el bundle de prueba y distinguir el rechazo del
permiso de la indisponibilidad o falta de muestra válida de Core Location.
Queda obtener una lectura positiva. La LAN entre equipos físicos sigue
pendiente. [Evidencia](PHASE_A_REMOTE_NODES.md#sensores-nativos-entre-perfiles)

**A-56/A-58, PDF público comprobado con Codex real**. El adjunto de W3C
coincidió byte a byte y por SHA-256 con la descarga independiente. Otra
aprobación autorizó la inspección y Codex citó correctamente `page:1`.
[Evidencia](PHASE_A_PUBLIC_PDF.md#verificación-con-un-pdf-público-y-codex-real)

**A-42/A-43, ciclo de `plugins` comprobado con HTTPS público**. El catálogo
de QA y el transporte de producción acreditaron instalación, configuración,
actualización, reversión y retirada. La equivalencia con ClawHub, npm y
extensiones ejecutables conserva su alcance pendiente. La fase B permanece
aplazada. [Evidencia](PHASE_A_PLUGIN_CATALOG.md#verificación-con-https-público-y-transporte-de-producción)

</details>

## Historial de los 25 incrementos

Los estados de esta sección corresponden al commit de cada incremento.
La tabla de reconciliación conserva el estado vigente y los límites de
cada recorrido.

- **Cerrado**. `agents_wait`, punto 1. El turno del dueño en el mismo chat
  privado y persistente espera un objetivo admitido y recupera su resultado
  correlacionado. La consulta no vuelve a iniciar la tarea.
- **Referencia**. OC-38A analizó dos fuentes TypeScript fijadas. REA observó
  la estructura del colector, la selección por identidad y la espera acotada.
  Las relaciones con módulos externos a esa selección y el comportamiento del
  runtime de OpenClaw quedan fuera de la evidencia.
  [Registro REA](REA_COVERAGE.json)
- **Implementación y aceptación**. `agents_delegate` admite `background: true`
  bajo aprobación exacta y con un objetivo de segundo plano por chat.
  El incremento inicial cubrió chats sin presupuesto. OC-40A amplió el
  recorrido a chats con saldo reservado por separado.
  `agents_wait` consulta o espera el par exacto `parent_run_id` y `goal_id`
  hasta 25 segundos. El resultado se conserva en el registro de la delegación.
  El plazo, la cancelación y una consulta rechazada conservan la ejecución
  del objetivo.
  [Casos de integración](../../tests/test_agents_wait.py)
- **Validación**. CI de `164f2993df2517d67e492601d43c9c36de80a2ef` aprobada.
  Python registró 4.318 casos aprobados y 48 omitidos en Ubuntu, y 4.365
  aprobados y uno omitido en macOS. Swift registró 748 casos, uno omitido y
  cero fallos. También pasaron el bundle autocontenido de macOS y la
  instalación aislada de wheel y sdist. Los casos nuevos usan perfiles
  sintéticos y un proveedor simulado.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42625307740)
- **Cerrado**. `automations`, punto 2 (A-46). Contrato fijado de OpenClaw
  `1e3ff30`, selección OC-38B. Ampliar el programador existente para que
  el dueño pueda aprobar una continuación de una sola vez en el chat
  privado de origen. Aceptación: la ocurrencia retoma ese chat y su agente
  y carpeta. Sólo la ocurrencia activa puede proponer `next_check` con
  una aprobación nueva. El rearme conserva la tarea y el recibo anterior,
  y abre otro vencimiento tras un cierre limpio y conocido. La denegación,
  la revocación, el conflicto de revisión y el cierre incierto impiden
  publicar ese vencimiento.
  [Alcance y referencia](PHASE_A_AUTOMATION.md#continuaciones-y-rearme-desde-el-chat)
  · [Casos de integración](../../tests/test_model_automations.py)
- **Validación de `automations`**. CI de `9e18243c310778a75e93c1545d6ee8c7563f1fba`
  aprobada. Python registró 4.339 casos aprobados y 48 omitidos en Ubuntu,
  y 4.386 aprobados y uno omitido en macOS. Swift registró 749 casos, uno
  omitido y cero fallos. También pasaron el bundle autocontenido y la
  instalación aislada del paquete Python. Los casos nuevos usaron perfiles
  sintéticos y un proveedor simulado. La matriz conserva A-46 como parcial.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42630299813)
- **Cualificación con Codex real**. En `9f6f622f` se verificaron por IPC
  firmado el vencimiento de la primera continuación, su rearme con
  aprobación nueva y la reapertura en la misma sesión. Se conservaron
  los recibos y el segundo vencimiento hasta reactivar el programador.
  [Evidencia](PHASE_A_AUTOMATION.md#cualificación-con-codex-real-por-ipc-firmado)
- **Cerrado**. `browser`, punto 3 (A-34 y A-35), referencia `1e3ff30`,
  selecciones REA OC-38C/D. Ampliar el trabajador nativo con una carga
  de archivo del workspace ligada a huella, formulario y campo exactos,
  una respuesta a diálogo WebKit ligada al clic que lo abre y un lote
  ordenado de acciones sobre la misma observación. Aceptación: la aprobación
  es nueva y se comprueba antes de cada efecto. Un cambio de archivo,
  destino, documento o permiso impide el siguiente efecto. El lote conserva
  los pasos confirmados y se detiene ante una respuesta incierta.
  [Alcance y referencia](PHASE_A_BROWSER_AUTOMATION.md#archivos-diálogos-y-lotes-revisados)
- **Validación de `browser`**. CI de `6eaa2d6a3ae9234b63bb6e3fd6a265b40f63bd48`
  aprobada. Python registró 4.365 aprobados y 48 omitidos en Ubuntu, y 4.412
  aprobados y uno omitido en macOS. Swift registró 755 casos, uno omitido y
  cero fallos. También pasaron el bundle autocontenido y la instalación
  aislada del paquete. Los casos nuevos usan páginas sintéticas en WebKit
  real, un transporte CDP simulado y decisiones sintéticas. Las familias
  A-34 y A-35 conservan sus límites de equivalencia amplia.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42645705677)
- **Intento anterior**. En `66660b4` falló la confirmación de WebKit.
  `6eaa2d6` ajustó el orden de admisión y la comparación Unicode. La prueba
  corregida acredita confirmación, mensaje diferente y revocación.
  [Diagnóstico anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42643151242/job/129249463703)
- **Cerrado**. `canvas`, punto 4 (A-52 y A-62). OpenClaw `1e3ff30`,
  selección REA OC-38E. Jarvis muestra, navega y oculta una ventana WebKit
  aislada en la sesión de un nodo admitido. El chat y el nodo aprueban
  cada orden. La referencia liga dueño, chat, destino y conexión, y el
  nodo exige la revisión vigente. La revocación durante una carga
  impide mostrarla, y el cierre sigue disponible cuando el trabajador
  alcanza su límite de cargas.
  [Alcance y evidencia REA](PHASE_A_REMOTE_NODES.md#canvas-remoto)
- **Validación de `canvas`**. CI de `4e2dc489b3a86a2c9ffac5e505bcf4dd5830a121`
  aprobada en Ubuntu y macOS. Pasaron las suites Python y Swift, el bundle
  autocontenido y la instalación aislada de wheel y sdist. Los casos
  nuevos verifican el transporte TLS firmado en loopback, el renderizado
  en WebKit real con páginas sintéticas, el aislamiento entre chats, la
  caducidad, la revocación y la ampliación revisada del emparejamiento.
  A-52 y A-62 siguen parciales. La comprobación en dos Macs físicos
  permanece abierta.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42656133473)
- **Intento anterior**. La prueba de Ubuntu sobre `c99f3df` detectó que
  el cliente Python bloqueaba el nuevo método firmado `check` antes de
  enviarlo. `4e2dc48` añadió el método al cliente y pasó el mismo recorrido.
  [Diagnóstico anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42654034803/job/129287883334)
- **Cerrado**. `computer`, punto 5 (A-36 y A-37). OpenClaw `1e3ff30`,
  selección estática REA OC-38F. Jarvis registra hasta ocho acciones AX
  verificadas en una ventana. El plan en memoria queda ligado al chat y
  caduca a los tres minutos del inicio. La reproducción requiere aprobar
  el plan exacto y volver a comprobar ventana, estado y autoridad antes
  de cada efecto. La cancelación o un resultado incierto detienen los
  pasos siguientes y conservan el tramo ya confirmado.
  [Alcance y evidencia REA](PHASE_A_MAC_AUTOMATION.md#secuencias-de-interacción)
- **Validación de `computer`**. CI de `4b28955e0b2f79d2da3fc112dfa9e2849f23e419`
  aprobada. Python registró 4.418 aprobados y 48 omitidos en Ubuntu,
  y 4.465 aprobados y uno omitido en macOS. Swift registró 768 casos,
  uno omitido y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada de wheel y sdist. Los casos nuevos verifican la
  revisión renderizada, un campo AppKit con controlador sintético y
  el protocolo firmado. A-36 y A-37 siguen parciales. La comprobación
  física con permisos de Accesibilidad de una app externa permanece abierta.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42663981737)
- **Cualificación con Codex real**. En `ed00cad2`, la app externa
  confirmó dos acciones grabadas y reproducidas, cero efectos al
  reemplazar la ventana y una sola escritura al revocar durante
  el primer paso. El cambio de foco sin cerrar la ventana reveló
  escrituras en la original y motivó una comprobación antes de
  cada paso. En `02692896`, Codex real confirmó cero despachos con el
  foco cambiado y dos pasos al aprobar con Jarvis delante.
  [Evidencia y corrección](PHASE_A_MAC_AUTOMATION.md#cualificación-de-secuencias-con-codex-real)
- **Intento anterior**. La CI de `2e3ccbc` encontró un error de visibilidad
  en métodos Swift que reciben o devuelven tipos privados. `4b28955`
  declaró esos métodos privados y pasó la compilación y las pruebas.
  [Diagnóstico anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42663278779/job/129320155493)
- **Cerrado**. `conversations_turn`, punto 6 (A-50). OpenClaw `1e3ff30`,
  selección estática REA OC-38G. Jarvis revisa destino, texto y plazo en
  una ruta Telegram admitida y correlaciona una respuesta directa con
  el identificador confirmado por Telegram, el mismo chat y el tema.
  El texto vuelve al turno de origen como contenido externo. Las
  respuestas ajenas o tardías conservan el recorrido normal del canal.
  El recibo distingue el envío confirmado del incierto.
  [Alcance y evidencia REA](PHASE_A_TELEGRAM_VOICE_MEDIA.md#intercambios-correlacionados)
- **Validación de `conversations_turn`**. CI de `16e63dc07a1706d926f8d5fb43cf976f3773c45a`
  aprobada en Ubuntu y macOS.
  Ubuntu registró 4.437 aprobados y 48 omitidos. macOS registró 4.484
  aprobados y uno omitido en Python, y 770 casos Swift con una omisión
  y cero fallos. Pasaron el bundle autocontenido y la instalación aislada
  de wheel y sdist. Las pruebas usan transporte sintético y un cliente
  local firmado. Verifican la respuesta antes del acuse, el aislamiento,
  la deduplicación, la caducidad y la cancelación o revocación tras el envío.
  En ese corte faltaban el bot real y el intercambio entre servicios.
  El estado vigente figura en la matriz de A-50.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42675597188)
- **Bot real, `conversations_turn`**. Dos envíos confirmados en una ruta
  privada. En el segundo, la caducidad de la tarjeta acortó la espera y la
  respuesta citada siguió la ruta normal. La corrección aplica el plazo
  aprobado desde el acuse y conserva la revocación y el envío de un solo uso.
  [Hallazgo y estado](PHASE_A_TELEGRAM_VOICE_MEDIA.md#prueba-con-bot-real)
- **Correlación con bot real**. La respuesta directa posterior coincidió
  con el ID confirmado, llegó al turno exacto y produjo un único asiento
  en el diario. Se comprobó en pruebas separadas que el mensaje ajeno y
  la respuesta tardía a la pregunta exacta abren turnos ordinarios, y que
  el resultado del turno vencido queda intacto.
  [Evidencia](PHASE_A_TELEGRAM_VOICE_MEDIA.md#prueba-con-bot-real)
- **Intento anterior**. La primera ejecución terminó sin trabajos y su
  relanzamiento creó sólo el trabajo de macOS, que aprobó. Una ejecución
  manual del mismo SHA validó los dos sistemas con el workflow existente.
  [Ejecución anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42672096491)
- **Cerrado**. `dashboard`, punto 7 (A-61). OpenClaw `1e3ff30`, selección
  estática REA OC-38H de seis fuentes. El panel nativo permite crear,
  ordenar y enfocar pestañas y mover o redimensionar widgets. Jarvis
  guarda el foco por panel y conserva identidad y contenido. El modelo
  consulta la distribución con `dashboard_read` y cada mutación con
  `dashboard` exige aprobación nueva y revisión exacta. El IPC firmado
  conserva el aislamiento por chat y ejecución.
  [Alcance y evidencia REA](PHASE_A_PRODUCT_COORDINATION.md#pestañas-y-distribución-del-panel)
- **Validación de `dashboard`**. CI de `3e7125e69ed50888e97636dca5963970efc9cce0`
  aprobada. Python registró 4.468 aprobados y 48 omitidos en Ubuntu y
  4.515 aprobados y uno omitido en macOS. Swift registró 775 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. Las pruebas sintéticas incluyen IPC firmado,
  permisos, revisiones obsoletas, persistencia, aislamiento y renderizado
  en dos anchos de inspector. A-61 sigue parcial para la equivalencia
  productiva amplia de dashboards y widgets de plugins.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42680161456)
- **Cualificación con Codex real**. En `4e40784c` se observaron las cinco
  mutaciones aprobadas, el rechazo de la revisión anterior y la
  persistencia de la última distribución. REA verificó el orden, el
  foco y el tamaño recuperados en la ventana nativa de prueba.
  [Recibos y observación nativa](PHASE_A_PRODUCT_COORDINATION.md#cualificación-del-dashboard-con-codex-real)
- **Cerrado para el alcance local**. `gateway`, punto 8. OpenClaw `1e3ff30`,
  selecciones REA OC-38I y OC-38J de siete fuentes. `gateway_config`
  conserva la consulta por sección y añade valores públicos y esquema
  por ruta. `gateway` y los controles del dueño reinician el listener TLS
  o cierran recursos de red retenidos con revisión exacta. Recuperación
  revisa y aplica un paquete local seleccionado por el dueño con el perfil
  inactivo, respaldo verificado y aprobación. La equivalencia amplia del
  gateway sigue parcial. OC-40U/V documentan la retirada de copias
  antiguas y OC-40Y/Z añaden las propuestas desde el modelo.
  [Alcance y evidencia REA](PHASE_A_REMOTE_NODES.md#consultas-y-mantenimiento-del-gateway)
- **Validación de `gateway`**. CI de `3914cb9502fa97f9e2fb6782bc89cfa01a2d0467`
  aprobada. Python registró 4.490 aprobados y 48 omitidos en Ubuntu y
  4.537 aprobados y uno omitido en macOS. Swift registró 776 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. Los casos sintéticos cubren TLS local, IPC
  firmado, denegación, revocación, custodia, bloqueo por mantenimiento
  y selección de una versión con recibo durable.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42688491882)
- **Ajustes de CI**. `8324087` reveló que la prueba de inventario del
  coordinador necesitaba incluir los nuevos RPC de actualización.
  `acca288` añadió esa cobertura y comprobó que ambos RPC se detienen
  ante un corte activo. La suite de `acca288` reveló una carrera en una
  prueba Swift de delegación que leía el estado antes del refresco.
  `3914cb9` esperó el estado exacto con plazo mientras el fixture retenía
  la limpieza. Ambas correcciones pasaron en la CI final.
  [Primer intento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42684971657) ·
  [Diagnóstico Swift](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42686196353/job/129393751973)
- **Cerrado para el repositorio admitido**. `github_publish`, punto 9
  (A-64). OpenClaw `1e3ff30`, selecciones REA OC-38K y OC-38L de once
  fuentes. Jarvis crea ramas y publica archivos seleccionados con HEAD
  local, manifiesto y destino remoto exactos. Puede continuar una PR del
  mismo repositorio, cambiar o incorporar su base, editarla, pedir revisión,
  enlazar evidencia de un commit, marcarla lista, cerrarla o fusionarla.
  Cada efecto exige aprobación nueva. La recepción HTTP 202 y un efecto
  incierto quedan diferenciados del resultado confirmado.
  [Alcance y evidencia REA](PHASE_A_PRODUCT_COORDINATION.md#publicación-local-y-pr-existentes)
- **Validación de `github_publish`**. CI de `a6e155a929b9a824d81d36577e37c757fa1b9f73`
  aprobada. Python registró 4.525 aprobados y 48 omitidos en Ubuntu y
  4.572 aprobados y uno omitido en macOS. Swift registró 778 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. Las escrituras se probaron con GitHub sintético.
  Git real verificó selección, exclusión de ignorados y conservación del
  índice y HEAD. A-64 conserva pendiente la cualificación real de las
  acciones nuevas, la adopción automática, los forks y los adjuntos nativos.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42710087009)
- **GitHub real, `github_publish`**. La ruta privada de QA acreditó rama,
  archivo exacto y edición de título y cuerpo de una PR abierta. Las
  lecturas de GitHub confirmaron los recibos y `main` quedó en su SHA inicial.
  [Evidencia](PHASE_A_PRODUCT_COORDINATION.md#verificación-con-github-y-codex-reales)
- **Ajuste de CI**. Ubuntu detectó en `c18e16e` que `git check-ignore`
  rechaza `--literal-pathspecs`. `a6e155a` usa una ruta relativa explícita
  y verifica también que un archivo ignorado se rechace con Git real.
  [Primer intento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42708199917/job/129470504465)
- **Cerrado para destinos admitidos de Telegram**. `message`, punto 10.
  OpenClaw `1e3ff30`, selecciones estáticas REA OC-38M y OC-38N de once
  fuentes. Jarvis lista destinos y mensajes observados con referencias
  opacas. El dueño puede revisar hasta ocho temas adicionales de sólo
  salida por ruta de supergrupo con tema. `message` permite enviar texto
  y adjuntos, responder, publicar encuestas anónimas, editar, borrar,
  reaccionar, fijar y desfijar. Cada acción requiere aprobación nueva y
  revalida bot, ruta, tema y los argumentos revisados antes del efecto.
  Los acuses son externos y el canal se pausa si un efecto queda incierto.
  [Alcance y evidencia REA](PHASE_A_TELEGRAM_VOICE_MEDIA.md#acciones-y-destinos-de-message)
- **Validación de `message`**. CI de `034cfd927bfdf5db0bca92b1dd6c8ce01b1604ea`
  aprobada. Python registró 4.575 aprobados y 48 omitidos en Ubuntu y
  4.622 aprobados y uno omitido en macOS. Swift registró 782 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. La selección local supervisada pasó 76 casos
  con un pico de 3,7 MiB y limpieza confirmada. Los perfiles sintéticos
  cubren enlace del supergrupo, aislamiento de temas, aprobación exacta,
  cambio de adjunto tras aprobar y acuse incierto.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42715228684)
- **Verificación privada de `message`**. Con Codex real y el bot de QA,
  se observó el envío, la edición, la reacción y el borrado del mismo
  mensaje. Cada acción tuvo su propia aprobación. El aislamiento entre
  temas queda pendiente porque «Prueba Jarvis» carece de temas.
  [Evidencia](PHASE_A_TELEGRAM_VOICE_MEDIA.md#verificación-de-message-en-telegram-real)
- **Cerrado para nodos Mac vinculados**. `nodes`, punto 11. OpenClaw
  `1e3ff30`, selecciones estáticas REA OC-38O/P con 14 lecturas de fuentes.
  `node_describe.device_targets` publica destinos por comando ligados al
  chat y a la conexión. `nodes` habilita una foto, un cuadro de pantalla,
  una lectura de ubicación y el envío y la recepción de un archivo de
  hasta 96 KiB. El chat y el nodo aprueban por separado. La comprobación
  firmada posterior a ambas decisiones entrega los bytes salientes,
  verifica la huella y conserva los archivos existentes. Las imágenes
  entran como adjuntos del chat. El dueño puede guardar el archivo
  recibido desde el recibo del nodo.
  [Alcance y evidencia REA](PHASE_A_REMOTE_NODES.md#cámara-pantalla-ubicación-y-archivos-desde-el-chat)
- **Validación de `nodes`**. CI de `17bf1c5b277e48444722ace602863d4f9b66a3e7`
  aprobada. Python registró 4.598 aprobados y 48 omitidos en Ubuntu y
  4.645 aprobados y uno omitido en macOS. Swift registró 787 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. La selección focal supervisada pasó 59 casos
  con un pico de 3,8 MiB y limpieza confirmada. La prueba sintética usó
  IPC firmado y TLS con huella fijada para comprobar ambas decisiones,
  revocación, caducidad, aislamiento y custodia. A-51/A-52/A-53 conservan
  pendiente la comprobación de TCC y efectos físicos entre dos Macs.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42720462855)
- **Cerrado para el asistente propio**. `openclaw`, punto 12 del cruce.
  OpenClaw `1e3ff30`, selecciones estáticas REA OC-38Q/R con 12 lecturas
  de fuentes. `jarvis_setup` orienta desde el chat local del dueño.
  En Mantenimiento, el asistente revisa y cambia la carpeta
  predeterminada con aprobación del cliente firmante y comprobación de
  la identidad física y la revisión de configuración. El diagnóstico
  usa Doctor y guía hacia las reparaciones de Recuperación. Cada
  reparación admitida genera una copia nueva y conserva el original.
  [Alcance y evidencia REA](PHASE_A_SYSTEM_ASSISTANT.md)
- **Validación del asistente**. CI de `14d22054022e6bf072d5c0904cc98dbc68c07912`
  aprobada. Python registró 4.613 aprobados y 48 omitidos en Ubuntu y
  4.660 aprobados y uno omitido en macOS. Swift registró 792 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. La selección focal de la revisión final
  pasó 73 casos con un pico de 9,7 MiB y limpieza confirmada. Los
  perfiles sintéticos comprobaron rechazo, caducidad, revocación,
  sustitución de carpeta, cambio concurrente de configuración,
  publicación incierta sin reintento y verificación de la copia reparada.
  En ese checkpoint aún faltaba la prueba de primera instalación con cuenta real.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42729219951)
- **Ajuste de CI**. En `7a3a0fb` las cinco pruebas Swift del asistente
  pasaron y la prueba de actualización y rollback falló. El fixture
  incluyó una aprobación temporal en el manifiesto de recibos
  durables. `14d2205` usa el catálogo del journal durable y añade
  una prueba de exclusión de la aprobación temporal.
  [Diagnóstico del primer intento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42727443941/job/129536599168)
- **Cerrado para un PDF de URL pública directa**. `pdf`, punto 13.
  OpenClaw `1e3ff30`, selecciones estáticas REA OC-38S/T con 11 lecturas
  de fuentes. `pdf` descarga hasta 16 MiB mediante un GET HTTPS con
  DNS público y TLS fijado a la dirección admitida y al nombre revisado.
  Rechaza consultas, redirecciones, respuestas parciales y MIME ajeno.
  El adjunto conserva la URL aprobada y el SHA-256 en el chat de origen.
  `media_inspect` exige otra aprobación para leer texto o preparar las
  vistas de páginas. Los resultados conservan su condición de externos.
  [Alcance y evidencia REA](PHASE_A_PUBLIC_PDF.md)
- **Validación de `pdf`**. CI de `d1e1e8dd3aeecf4416c4157a91406a39a18b2108`
  aprobada. Python registró 4.658 aprobados y 48 omitidos en Ubuntu y
  4.705 aprobados y uno omitido en macOS. Swift registró 796 casos,
  una omisión y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada de wheel y sdist. La selección focal supervisada
  pasó 61 casos con un pico de 3,7 MiB y limpieza confirmada. Los
  fixtures cubren TLS local, direcciones privadas, redirección,
  procedencia, aislamiento, cancelación, revocación y la inspección
  firmada por separado.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42734361058)
- **Verificación con un PDF público real**. Codex descargó el PDF de W3C y
  citó la página 1 del mismo adjunto tras una aprobación distinta. Pasó el
  cotejo de los bytes y el SHA-256. Queda la lectura nativa de PDF con otros
  proveedores. [Evidencia](PHASE_A_PUBLIC_PDF.md#verificación-con-un-pdf-público-y-codex-real)
- **Cerrado para el catálogo y las extensiones declarativas de Jarvis**.
  `plugins`, punto 14. OpenClaw `1e3ff30`, lotes estáticos REA OC-38U/V.
  Jarvis pide revisiones separadas para consultar el catálogo público,
  descargar una versión ZIP o TAR del mismo origen y aplicarla. Fija el
  SHA-256 del catálogo y del archivo, conserva su procedencia y permite
  instalar, actualizar, configurar por agente, revertir y retirar. Las
  habilidades, prompts, hooks y descriptores MCP se pueden desactivar por
  separado. Los servidores MCP autorizados aparte conservan su propia
  revocación. [Alcance y evidencia REA](PHASE_A_PLUGIN_CATALOG.md)
- **Validación de `plugins`**. CI de `8d3c29b8ddce57a60551bfab02945068ebce5a23`
  aprobada. Python registró 4.719 aprobados y 48 omitidos en Ubuntu y
  4.766 aprobados y uno omitido en macOS. Swift registró 799 casos,
  una omisión y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada de wheel y sdist. Las selecciones focales iniciales
  pasaron 90 y 31 casos. La selección posterior al ajuste TAR pasó 72,
  con un pico de 4,0 MiB y limpieza confirmada. La primera ejecución
  detectó que Python 3.11.18 en Ubuntu evitaba el filtro de cabeceras
  extendidas. El ajuste comprueba el tipo antes de invocar el lector TAR
  y añade casos con la cabecera extendida después de una entrada regular.
  [CI aprobada](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42742618074) ·
  [Diagnóstico del primer intento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42741315046/job/129582773444)
- **Verificación nativa de `plugins`**. El perfil aislado completó las
  cinco operaciones desde la app. El servidor TLS local observó cuatro GET
  y el IPC firmado confirmó la procedencia y la configuración tras actualizar
  y revertir.
  [Evidencia](PHASE_A_PLUGIN_CATALOG.md#verificación-nativa-con-catálogo-de-qa)
- **Verificación pública de `plugins`**. Otro perfil completó el ciclo con
  un catálogo HTTPS público de QA y el transporte de producción. Se validaron
  ambos ZIP, las cinco revisiones y el rechazo de acceso tras retirar.
  El túnel temporal quedó cerrado.
  [Evidencia](PHASE_A_PLUGIN_CATALOG.md#verificación-con-https-público-y-transporte-de-producción)
- **Cerrado para enlaces HTTP locales por chat**. `portal`, punto 15.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-38W/X. Jarvis abre,
  lista y cierra enlaces temporales a un puerto y una ruta exactos
  de `127.0.0.1`. La apertura y el cierre requieren revisión.
  El panel nativo recupera la URL privada sólo por acción explícita
  del dueño en el chat de origen. El plazo de 15 a 900 segundos,
  la revocación, el archivado y el borrado cierran las conexiones
  de ese enlace. El servicio de origen y los otros enlaces siguen
  funcionando. [Alcance y evidencia REA](PHASE_A_PORTAL.md)
- **Validación de `portal`**. CI de `1c0b827e4df36e66b3ee6282516acf1b8909662d`
  aprobada. Python registró 4.783 aprobados y 48 omitidos en Ubuntu y
  4.830 aprobados y uno omitido en macOS. Swift registró 805 casos,
  una omisión y cero fallos, con los seis casos de portales aprobados.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 73 casos, con un pico de 3,6 MiB
  y limpieza confirmada. Los fixtures usaron sockets de loopback,
  IPC firmado, sesiones y servicios sintéticos.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42746045261)
- **Cualificación posterior de `portal`**. La CI de `56dda52e` verificó el
  portal local con WebKit, IPC firmado y un servicio HTTP de prueba.
  Siguen abiertas la cualificación amplia de A-62 y las variantes con
  WebSocket, subrecursos, LAN, ingress o nodos remotos.
  [Resultados](PHASE_A_PORTAL.md#cualificación-del-portal-local-con-navegador)
- **Cerrado para dos paneles y superficies nativas**. `screen`, punto 16.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-38Y/Z. Jarvis puede dividir
  a la derecha o abajo, enfocar ambos paneles, cerrar el secundario y
  navegar a sesiones admitidas. El secundario es de lectura. El principal
  conserva el compositor y deja las ejecuciones anteriores en su chat.
  La barra de sesiones, Procesos, navegador, escritorio y Portales se
  pueden mostrar u ocultar. El trabajador firmado exige la ventana
  activa, la sesión de origen, la revisión exacta y aprobación de un uso.
  El acuse comprueba el estado del controlador nativo.
  [Alcance y evidencia REA](PHASE_A_SCREEN.md)
- **Validación de `screen`**. CI de `11855d945ac79a70c3e792ffb8520a55fca8426a`
  aprobada. Python registró 4.807 aprobados y 48 omitidos en Ubuntu y
  4.854 aprobados y uno omitido en macOS. Swift registró 814 casos,
  una omisión y cero fallos, con los nueve casos nuevos aprobados.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. El focal final pasó 35 casos con un pico de 3,4 MiB y limpieza
  confirmada. En la primera CI falló un caso de Telegram que intentaba
  observar el enlace dentro de 120 ms. El ajuste de prueba avanza
  el reloj monotónico tras observar el estado y conserva las
  comprobaciones de expiración.
  [CI aprobada](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42751979577) ·
  [Diagnóstico de la primera ejecución](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42749709513/job/129610281499)
- **Cualificación posterior de `screen`**. La CI de `4e01dca2` ejecutó
  el caso de dos ventanas AppKit con chats sintéticos e IPC firmado.
  La división, el foco y la navegación conservaron la identidad de la
  ventana vinculada. El cambio con la otra ventana activa se rechazó.
  La [prueba posterior de A-60](PHASE_A_SCREEN.md#cuatro-paneles-y-teclado-en-macos)
  amplió el recorrido a cuatro paneles con Codex real.
  [Resultados](PHASE_A_SCREEN.md#cualificación-de-la-ventana-nativa)
- **Cerrado para la bóveda local y dos adaptadores**. `secrets`, punto 17.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39A/B. Jarvis guarda
  credenciales cifradas por perfil, comienza bloqueado y separa la
  revisión de escritura de la revisión para conectar. El modelo recibe
  referencias opacas y metadatos. GitHub y Telegram resuelven cada
  referencia dentro del adaptador para el repositorio o bot revisado.
  Bloquear, rotar y revocar invalidan las autorizaciones asociadas.
  [Alcance y evidencia REA](PHASE_A_SECRETS.md)
- **Validación de `secrets`**. CI de `c0be625493d4046a355582294b6c92a8fda008ed`
  aprobada. Python registró 4.839 aprobados y 48 omitidos en Ubuntu y
  4.886 aprobados y uno omitido en macOS. Swift registró 822 casos,
  una omisión y cero fallos, con los ocho casos de la bóveda aprobados.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 41 casos con un pico de 3,5 MiB y
  limpieza confirmada. Se verificaron el reinicio bloqueado, el rechazo
  de destinos y la revocación antes del despacho.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42758351599)
- **Cualificación posterior de `secrets`**. La CI de `74314d59` comprobó
  el campo seguro y el bloqueo al reiniciar el perfil de prueba. Se
  verificaron la revocación antes del siguiente despacho de Tavily, los
  recibos sin valores secretos y el rechazo de etiquetas que contienen
  la credencial. Quedan abiertos el uso con cuentas reales y la
  equivalencia productiva amplia de A-38.
  [Resultados](PHASE_A_SECRETS.md#cualificación-de-la-bóveda-local)
- **Cerrado para fijación y grupos en lote y asignación de responsabilidad**.
  `sessions`, punto 18. OpenClaw `1e3ff30`, lotes estáticos REA OC-39C/D.
  Desde un chat privado durable del dueño, Jarvis pide aprobación nueva
  para consultar metadatos del mismo espacio y aplicar cambios a hasta
  ocho chats inactivos. El lote comprueba títulos y revisiones exactos y
  se confirma en una transacción. El catálogo permite crear, renombrar
  y eliminar grupos sin borrar sesiones. La responsabilidad se puede
  asignar a un cliente local admitido o a un agente configurado. El
  acceso y la membresía conservan sus permisos.
  [Alcance y evidencia REA](PHASE_A_SESSIONS.md)
- **Validación de `sessions`**. CI de `4b98ce67c6978fdf5b4ee58f3c3204dc06ceaed0`
  aprobada. Python registró 4.863 aprobados y 48 omitidos en Ubuntu y
  4.910 aprobados y uno omitido en macOS. Swift registró 829 casos,
  una omisión y cero fallos, con las siete revisiones nuevas aprobadas.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 86 casos, con un pico de 14,4 MiB y
  limpieza confirmada. Cubrió rechazo, cancelación, cambios concurrentes,
  aislamiento y recuperación inerte con respaldos de coordinación v1/v2.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42823735525)
- **Cualificación posterior de `sessions`**. La CI de `4a2ac55b` comprobó
  el lote, la asignación y la persistencia de los recibos al reabrir el
  mismo perfil. Una revisión obsoleta dejó intactos los cambios válidos y
  el responsable siguió sin acceso al historial. En `68c879d8` se repitió
  el recorrido con Codex real por IPC firmado. Quedan las variantes
  más amplias del catálogo y la configuración.
  [Resultados](PHASE_A_SESSIONS.md#cualificación-con-codex-real-por-ipc-firmado)
- **Cerrado para turnos vinculados entre chats privados**. `sessions_send`,
  punto 19. OpenClaw `1e3ff30`, lotes estáticos REA OC-39E/F. Jarvis
  inicia un turno sin herramientas, guía un turno activo exacto o abre
  un sucesor de un envío ya asentado. La reanudación consume ese
  antecedente una vez. Cada llamada exige aprobación nueva. El registro
  vincula el envío con origen, destino y ejecución, separa el acuse de
  guía de la respuesta y conserva los resultados inciertos sin repetirlos.
  El plazo de hasta 30 segundos permite cancelar el turno iniciado por
  el envío. Un turno preexistente conserva su control independiente.
  [Alcance y evidencia REA](PHASE_A_SESSIONS_SEND.md)
- **Validación de `sessions_send`**. CI de `6f4f59960cce89df1aa02d3bb6a8ae9714493120`
  aprobada. Python registró 4.882 aprobados y 48 omitidos en Ubuntu y
  4.929 aprobados y uno omitido en macOS. Swift registró 834 casos,
  una omisión y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada de wheel y sdist. La selección focal pasó 50 casos
  con un pico de 5 MiB y limpieza confirmada. Cubrió aislamiento,
  rechazo, destino obsoleto, reanudación única, cancelación, plazo y
  revocación mientras la escritura al proveedor esperaba.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42829585609)
- **Cualificación posterior de `sessions_send`**. La CI de `68665850`
  acreditó el inicio, la guía de un turno activo y la reanudación única
  en dos chats de prueba. Tras reabrir el perfil, los recibos y cada
  resultado conservaron su vínculo y se rechazó la repetición. Quedan
  la pausa del proveedor, el recorrido con Codex real y destinos externos.
  [Resultados](PHASE_A_SESSIONS_SEND.md#cualificación-entre-dos-chats-de-prueba)
- **Cerrado para la cesión y continuación entre chats privados**.
  `sessions_yield`, punto 20. OpenClaw `1e3ff30`, lotes estáticos REA
  OC-39G/H. Jarvis congela el contexto textual del chat, la entrada
  original, las correcciones aceptadas y los metadatos de efectos.
  Termina el turno cuando el proveedor confirma la interrupción exacta.
  El recibo nativo identifica la cesión y el chat autorizado. Ese chat
  puede consumirla una vez, tras aprobación nueva, y abrir un sucesor
  sin herramientas en el chat que cedió. Se conserva el resultado de la
  ejecución exacta. El origen y el controlador se revalidan junto con el
  plazo y el corte de contexto. [Alcance y evidencia REA](PHASE_A_SESSIONS_YIELD.md)
- **Validación de `sessions_yield`**. CI de `113b6f1bd80cd5b6767e11efc255bfe93c90fe26`
  aprobada. Python registró 4.914 aprobados y 48 omitidos en Ubuntu y
  4.961 aprobados y uno omitido en macOS. Swift registró 838 casos, una
  omisión y cero fallos, con los cuatro casos nuevos aprobados. Pasaron
  el bundle autocontenido y la instalación aislada de wheel y sdist.
  La selección focal pasó 60 casos, con un pico de 4,6 MiB y limpieza
  confirmada. Cubrió cierre exacto, acuse sin cierre, cancelación,
  aislamiento, caducidad, reinicio y consumo único. El cliente oficial
  de Jarvis se probó contra un servidor de protocolo sintético.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42836287552)
- **Cualificación posterior de `sessions_yield`**. La CI de `03b8ccf6`
  comprobó el cierre confirmado, el contexto del origen y el destino
  exacto. La cesión rechazó un intento desde otro chat y sólo abrió un
  sucesor. La respuesta y su recibo persistieron tras reabrir el perfil.
  Quedan la suspensión del mismo turno, el despertar automático por
  tareas hijas y la comprobación con Codex real.
  [Resultados](PHASE_A_SESSIONS_YIELD.md#cualificación-de-la-cesión-entre-chats)
- **Cerrado para el taller local del agente**. `skill_workshop`, punto 21.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39I/J. Jarvis crea y
  restaura habilidades deshabilitadas, archiva sin borrar sus versiones
  y escribe o retira recursos declarados de texto UTF-8. Cada llamada
  del modelo requiere aprobación nueva. La edición fija agente,
  revisión, huella del manifiesto y huella del recurso. Las versiones
  anteriores conservan la reversión. La biblioteca nativa muestra el
  estado archivado y permite cambiarlo con revisión del dueño.
  [Alcance y evidencia REA](PHASE_A_SKILL_WORKSHOP.md)
- **Validación de `skill_workshop`**. CI de `aa9b70b29a7c8cfe13878ef338d08460c5a64ebd`
  aprobada. Python registró 4.931 aprobados y 48 omitidos en Ubuntu y
  4.978 aprobados y uno omitido en macOS. Swift registró 843 casos, una
  omisión y cero fallos, con los cinco casos nuevos aprobados. Pasaron
  el bundle autocontenido y la instalación aislada de wheel y sdist.
  La selección focal pasó 47 casos con un pico de 4 MiB y limpieza
  confirmada. Cubrió huellas obsoletas, aislamiento, revocación en el
  corte de publicación, pérdida del acuse y reversión del recurso.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42842488844)
- **Cualificación posterior de `skill_workshop`**. La CI de `1b05f176`
  acreditó el ciclo completo y la confirmación separada de la
  habilitación en la biblioteca. Los recursos de cada versión se
  cotejaron por bytes y huella. `aafcd49d` añadió el recorrido con
  Codex real por IPC firmado. Quedan la edición de binarios y otros
  catálogos o carpetas.
  [Resultados](PHASE_A_SKILL_WORKSHOP.md#cualificación-con-codex-real-por-ipc-firmado)
- **Cerrado para coordinación local**. `subagents`, punto 22.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39K/L. Jarvis lista y
  espera hijos directos de un objetivo exacto, dirige su turno activo
  y solicita cancelar un hijo y su rama. Cada llamada exige aprobación
  nueva. La delegación anidada conserva propietario, carpeta, plazo y
  presupuesto y espera los recibos de los nietos. El chat raíz muestra
  sus aprobaciones pendientes. Un acuse de dirección o cancelación
  queda separado del resultado final.
  [Alcance y evidencia REA](PHASE_A_SUBAGENTS.md)
- **Validación de `subagents`**. CI de `222a366aac802433d6c8b7bfcd0c75fc06201e88`
  aprobada. Python registró 4.951 aprobados y 48 omitidos en Ubuntu y
  4.998 aprobados y uno omitido en macOS. Swift registró 848 casos,
  una omisión y cero fallos, incluidos los cinco casos nuevos.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 81 casos con un pico de 4,04 MiB y
  limpieza confirmada. Incluyó aprobación y revocación, aislamiento,
  plazo, cancelación en cascada y pérdida de recibo sin reejecución.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42855155814)
- **Cualificación posterior de `subagents`**. Las pruebas de
  `612dee73` enlazaron las aprobaciones desde la raíz con el hijo y el
  nieto, compararon las respuestas y recibos tras reabrir el perfil y
  verificaron el cierre en cascada, también mediante `subagents.stop`.
  El límite sigue siendo dos generaciones locales y un objetivo
  síncrono por hijo elegible. Se usaron clientes firmados y un
  proveedor sintético. Codex real y los trabajadores remotos siguen abiertos.
  [Resultados](PHASE_A_SUBAGENTS.md#cualificación-de-la-delegación-recursiva-local)
- **Cerrado para temas nativos de perfil**. `theme`, punto 23.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39M/N. Jarvis lista e
  inspecciona temas, importa una definición con paletas clara y oscura
  y permite guardarla o activarla en una sola escritura. La tarjeta
  muestra ambas paletas y el modo, y el cambio requiere una aprobación
  nueva sobre la revisión exacta del perfil. Rechazar la propuesta o
  detectar un conflicto conserva la selección vigente.
  [Alcance y evidencia REA](PHASE_A_THEME.md)
- **Validación de `theme`**. CI de `3b5aad16f1edf09e80015372b2bfd8c2a0cd6c08`
  aprobada. Python registró 4.971 aprobados y 48 omitidos en Ubuntu y
  5.018 aprobados y uno omitido en macOS. Swift registró 854 casos,
  una omisión y cero fallos, incluidos los seis casos nuevos.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 25 casos con un pico de 3,60 MiB y
  limpieza confirmada. Incluyó contraste, alcance, revocación,
  persistencia, revisión obsoleta y guardado sin acuse.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42870552756)
- **Cualificación posterior de `theme`**. `354cf272` comprobó las dos
  paletas y la persistencia con IPC firmado y SwiftUI. En `8b308375`
  se verificaron con Codex real la importación declarativa, las
  decisiones en ventana y el rechazo sin cambios. Quedan las otras
  variantes de importación.
  [Resultados](PHASE_A_THEME.md#cualificación-con-codex-real-y-ventana-nativa)
- **Cerrado para síntesis local y adjunto**. `tts`, punto 24.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39O/P. Jarvis revisa
  el texto y el idioma exactos, genera WAV PCM16 mono con una voz
  instalada de macOS y verifica formato, tamaño y SHA-256 antes
  de adjuntarlo al chat. La síntesis no reproduce el audio. El dueño
  puede abrir la vista previa o guardar una copia con un nombre nuevo.
  Una publicación incierta conserva su identidad sin repetición y un
  cierre nativo sin confirmar mantiene la custodia hasta la desconexión
  confirmada del trabajador.
  [Alcance y evidencia REA](PHASE_A_TTS.md)
- **Validación de `tts`**. CI de `7d80ff12987b1f586ff76ef404879a72d308278f`
  aprobada. Python registró 4.992 aprobados y 48 omitidos en Ubuntu y
  5.039 aprobados y uno omitido en macOS. Swift registró 861 casos,
  una omisión y cero fallos. Los siete casos nuevos pasaron, incluido
  un WAV generado con una voz Apple instalada en el runner. La primera
  ejecución pasó la síntesis y detectó una expectativa antigua del
  plazo nativo. La revisión final verifica 24 s para las acciones
  ordinarias, 45 s para síntesis y 180 s para inspección de medios.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 22 casos con un pico de 3,58 MiB y
  limpieza confirmada. Incluyó aislamiento, revocación, huellas, cierre
  incierto y pérdida de acuse.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42879531740)
- **Cualificación posterior de `tts`**. Codex real pidió un WAV de
  voz local en el chat de prueba. Se cotejaron la copia guardada, los
  bytes del adjunto y su recibo. El dueño confirmó la escucha completa
  del original. Quedan abiertos los motores remotos y el envío a
  canales. [Resultados](PHASE_A_TTS.md#cualificación-del-wav-con-codex-real)
- **Implementación histórica de Tavily**. `web_search`, punto 25. OpenClaw `1e3ff30`, lotes
  estáticos REA OC-39Q/R. Jarvis ofrecía Tavily básico en el chat
  privado y persistente del dueño tras seleccionar una referencia
  en la bóveda. Cada búsqueda requiere aprobación de la consulta,
  el destino y el límite exactos. El recibo conserva títulos, URL
  y extractos como datos externos sin verificar. Un envío incierto
  conserva ese estado y no se repite automáticamente.
  [Alcance y evidencia REA](PHASE_A_WEB_SEARCH.md)
- **Validación de `web_search`**. CI de `5a2fd070170c4ba29b5d9c9fe005bbf102508803`
  aprobada. Python registró 5.023 aprobados y 48 omitidos en Ubuntu y
  5.070 aprobados y uno omitido en macOS. Swift registró 868 casos,
  una omisión y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada. La selección focal de transporte, IPC firmado y
  cruce REA aprobó 32 casos, con un pico temporal de 3,65 MiB y
  limpieza confirmada.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42884582151)
- **Cualificación de la búsqueda sin clave**. `35774c7a` retiró
  Tavily de la ruta activa. La prueba con Codex real acreditó la
  consulta revisada, el recibo íntegro y la URL de IANA abierta desde
  Jarvis. [Evidencia](PHASE_A_WEB_SEARCH.md#cualificación-nativa-con-codex-real)

Al avanzar, sustituir este registro por el punto que se pueda retomar:

| Campo | Qué anotar |
| --- | --- |
| Pendiente activo | ID y conducta concreta que falta. |
| Alcance y aceptación | Recorrido que se verificará y resultado observable esperado. |
| Referencia | Revisión, fuente o ID de evidencia REA y dudas abiertas. |
| Implementación | SHA y rutas que contienen el cambio. |
| Validación | SHA y enlace de CI, casos sintéticos, comprobación real y su alcance. |
| Bloqueo o decisión | Dependencia concreta y quién puede resolverla, si corresponde. |
| Próxima acción | Primer paso que puede ejecutar la siguiente sesión. |
