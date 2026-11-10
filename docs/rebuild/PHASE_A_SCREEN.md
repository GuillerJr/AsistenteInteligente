# Disposición y navegación de la ventana del chat

El punto 16 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md) añade
`screen` para ordenar la ventana nativa que originó el turno de Jarvis.

## Contratos observados con REA

Los lotes OC-38Y y OC-38Z analizan selecciones inertes de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo se contrastó con
su objeto Git. El registro conserva las huellas de las selecciones y los
Evidence IDs. El análisis es estático y se limita a los archivos
seleccionados. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-38Y | Seis fuentes del esquema, la herramienta, el origen del turno, la revalidación de autoridad y el diagnóstico de portal. Cero fallos de análisis y 914 incógnitas semánticas. | `ev_2c289fcd00b02046b47d5923cf8267e85bbdd568d181c0e2d5f98f54238abfd2` |
| OC-38Z | Seis fuentes del adaptador de UI, el reducer de paneles, la persistencia, el foco, la navegación y las superficies por sesión. Cero fallos de análisis y 2.150 incógnitas semánticas. | `ev_07008d529b3050038975d7031a7bace3c4af6ab9c4394feb98229b424a294d5c` |

La herramienta transforma acciones tipadas en comandos de `ui.command` y
requiere la capacidad `ui-commands`. El gateway captura la conexión del
cliente que admite el turno y revalida la identidad y la autoridad antes
de enviar el comando a esa conexión. `sessionKey` identifica el chat
destino. La selección del solicitante usa la identidad capturada en el
turno, o un participante admitido, con comprobación de vigencia. La pérdida
del cliente produce un error de disponibilidad. [Herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/screen-tool.ts#L140) ·
[Captura de la conexión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/chat-send-user-turn.ts#L245) ·
[Selección y entrega](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/ui-command.ts#L65)

El cliente aplica división, foco y cierre a una disposición local. Para
dividir desde un chat explícito, exige que su panel esté presente. El cierre
recalcula el foco y la disposición restante. La navegación actualiza la ruta
del chat y la apertura de una superficie conserva la sesión a la que iba
dirigida. La superficie admite expansión y acoplamiento a la derecha o
abajo. Ocultar una superficie modifica su visibilidad y conserva los
recursos subyacentes. [Aplicación de los comandos](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/pages/chat/chat-page-state.ts#L273) ·
[División y foco](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/pages/chat/split-layout.ts#L175) ·
[Superficies por sesión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/pages/chat/chat-pane-session-panel-toggle.ts#L126)

El resultado ordinario `ok` confirma que el gateway despachó el comando.
La apertura de un portal puede añadir un diagnóstico correlacionado con un
ID del gateway, la conexión receptora y el portal solicitado. La espera
termina a los ocho segundos o al desconectarse el destinatario. Incluso
la detección de alcance de red se conserva como presentación sin verificar.
[Correlación y plazo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/ui-command.ts#L31) ·
[Resultado](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/ui-command.ts#L150)

## Recorrido de Jarvis

1. El agente consulta `screen` con `status` para obtener la identidad y
   revisión de la vista. Cada cambio exige una aprobación nueva para la
   ventana, la sesión de origen y los argumentos exactos. El trabajador
   nativo usa el canal firmado y comprueba que el trabajador, la ventana y
   el chat de origen sigan vigentes. La navegación se limita a sesiones
   legibles y activas. El acuse durable conserva la acción y la huella
   de su resultado. Los identificadores de los paneles y la ventana se
   devuelven al turno autorizado.
2. El panel principal conserva la conversación y su compositor. La
   división a la derecha o abajo añade una segunda transcripción de
   sólo lectura. Se puede enfocar cualquiera de los dos paneles, cambiar
   de sesión y cerrar el secundario. La navegación del panel principal
   usa la ruta habitual del chat y conserva el ámbito de las ejecuciones
   en segundo plano.
3. El agente puede mostrar u ocultar la barra de sesiones, Procesos,
   navegador, controles de escritorio y Portales. La acción cambia la
   visibilidad. Procesos, sesiones y portales mantienen su ciclo de vida.
   El controlador comprueba el estado resultante antes de acusar la
   operación. El acuse acredita estado de presentación en Jarvis y la
   comprobación por píxeles queda fuera de este recorrido.

La disposición queda acotada a dos paneles nativos y a las superficies
enumeradas. La disposición de más paneles, el acoplamiento y expansión de
todas las variantes de la referencia, el recorrido visual real y la
cualificación productiva amplia de A-60 quedan abiertos.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
