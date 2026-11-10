# Asistente del sistema de Jarvis

El punto 12 del [cruce](OPENCLAW_TOOL_CROSSWALK.md) añade un recorrido
dedicado para configurar el espacio de trabajo predeterminado y preparar
reparaciones. Desde el chat, `jarvis_setup` orienta al dueño hacia el
panel nativo **Asistente del sistema**, en **Mantenimiento**. El panel
puede funcionar antes de conectar la cuenta de ChatGPT.

## Contratos observados con REA

Se analizaron dos selecciones inertes de OpenClaw en el commit
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Se extrajeron con `git show`
y se comprobaron byte a byte frente al objeto Git de cada fuente. El
registro conserva las huellas SHA-256 y los Evidence IDs. La cobertura
es estática y parcial. La resolución de dependencias fuera de la
selección y el comportamiento en ejecución quedan abiertos.
[Registro REA](REA_COVERAGE.json)

| Lote | Alcance estático | Evidence ID padre |
| --- | --- | --- |
| OC-38Q | Seis fuentes sobre delegación, identidad de sesión, registro de propuesta, cancelación y resolución del operador. Cero fallos de análisis y 1.340 incógnitas semánticas. | `ev_bfb49b95dd210c7d49c252e888acf78c1b06974bcb35be02b46137ca8020c8e8` |
| OC-38R | Seis fuentes sobre operaciones tipadas, saneamiento de configuración y recuperación. Cero fallos de análisis y 1.880 incógnitas semánticas. | `ev_9ca63921f154fc82dc45eed3abeee814d425988566e4019f98967c5d69315d11` |

En la referencia, el agente regular envía el encargo a un turno de
sistema separado. La continuación se asocia al agente y a su sesión.
El gateway vuelve a comprobar la autoridad de la ejecución, la
cancelación, la instancia de la sesión y la propuesta antes de
aplicar. La resolución de operador comprueba la huella de la operación
y consume el permiso antes de aplicar. Con la modalidad de operador
exclusivo, un texto del chat carece de autoridad sobre una propuesta
pendiente. [Delegación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/openclaw-delegate-tool.ts#L84) ·
[Aprobación en el gateway](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/system-agent-approval.ts#L110) ·
[Decisión única](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/system-agent/operator-approval.ts#L65)

La referencia clasifica por separado las operaciones persistentes y
la navegación de asistentes. El plan presenta datos saneados. Al
preparar o recuperar una configuración, el código comprueba la revisión
de origen, el espacio de trabajo y la vigencia del propietario de esa
operación. [Operaciones](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/system-agent/operations-parse.ts#L409) ·
[Revisión de configuración](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/system-agent/setup-config-snapshot.ts#L7) ·
[Recuperación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/system-agent/setup-recovery.ts#L95)

## Recorrido en Jarvis

1. En un chat local persistente del dueño, `jarvis_setup` presenta
   orientación finita de configuración y reparación y dirige al panel
   nativo. Su salida se limita a pasos y estado saneado. Las rutas del
   perfil y las credenciales permanecen fuera de ese intercambio.
2. Para configurar la carpeta de trabajo predeterminada, el dueño
   selecciona una carpeta en la app. El servicio prepara una revisión
   exacta con el perfil, el cliente firmante, la carpeta y su identidad
   física y la configuración que se revisó. El dueño decide en la app.
   La autoridad central admite un único efecto tras verificar que la
   revisión, la carpeta y la configuración siguen vigentes.
3. Para diagnosticar un problema, el panel abre el diagnóstico de
   Doctor. Si hace falta preparar una reparación compatible, el dueño
   revisa el candidato y el destino en Recuperación. La reparación
   aprobada publica una copia nueva y conserva los originales. Restaurar
   o activar esa copia tiene su propia revisión.
   [Contrato de recuperación](PHASE_A_RECOVERY_COMPLETION.md)
4. Si queda conectar la cuenta, **General** abre el acceso oficial de
   Codex con ChatGPT y el dueño completa la autenticación.

La gestión de configuración usa `setup.status`,
`setup.workspace.review`, `setup.workspace.decide` y
`setup.workspace.result` en el IPC firmado del dueño. El recibo distingue
el resultado del mero acto de aprobar. Una revisión caducada, rechazada o
reemplazada requiere una nueva decisión. Las revisiones y sus resultados
se conservan en el servicio actual. Ante un guardado incierto, Jarvis
bloquea otro cambio desde el asistente. Al reiniciar, el dueño puede
comprobar la configuración que quedó guardada.

A-69 conserva pendiente la cualificación en una instalación limpia con
acceso real del dueño y el alcance de otros asistentes, proveedores y
variantes de reparación de la referencia.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
