# Creación, archivo y recursos del taller de habilidades

El punto 21 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
amplía `skill_workshop` con el ciclo local de una habilidad y la
edición de sus recursos declarados. Las mutaciones siguen vinculadas
a una revisión nueva del dueño.

## Contratos observados con REA

Los lotes OC-39I y OC-39J examinan selecciones de OpenClaw en
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo procede de
un objeto Git fijado y se verificó con su huella. REA retuvo los
rangos de origen, las vistas de módulos y las incógnitas. Las
dependencias fuera de la selección y la ejecución de OpenClaw quedan
abiertas. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance estático | Evidence ID padre |
| --- | --- | --- |
| OC-39I | Siete fuentes TS, 54.432 bytes, cero fallos de análisis y 1.438 incógnitas semánticas. Escritura, recursos, archivo y versiones. | `ev_53699d0651a14b9b33f95a1479c73c208592caf57c82f0bca6c8ce0319e1d77e` |
| OC-39J | Siete fuentes TS, 22.277 bytes, cero fallos de análisis y 532 incógnitas semánticas. Admisión, biblioteca personal, inventario y registro de cambios. | `ev_6d290703e279f766950b5cd96376dd5385358c79cec7696ef6e12704f1b4bb1a` |

El taller aprendido distingue creación, parche de coincidencia única,
escritura, retirada de un recurso, archivo y restauración. Las
revisiones en segundo plano exigen haber visto la habilidad activa
antes de editarla y documentar el motivo del archivo. La biblioteca
personal usa otra capacidad vinculada al solicitante y acepta una
revisión esperada al editar. Su lectura devuelve texto completo de un
artefacto admitido o una omisión explícita si es binario o demasiado
grande. [Herramienta del taller](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/skill-workshop-tool.ts#L139-L283) ·
[Biblioteca personal](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/skill-workshop-tool-library.ts#L24-L118)

El taller serializa las mutaciones por habilidad y comprueba la
autoridad bajo el bloqueo y antes del efecto. Valida rutas de soporte
y contenido, guarda una copia completa previa y publica las versiones
mediante renombre. El archivo retira la habilidad activa después de
crear la versión de recuperación. La restauración valida los archivos
de la versión seleccionada, prepara una copia y conserva la versión
anterior hasta que termina el intercambio. [Confinamiento de rutas](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/skills/lifecycle/workspace-skill-write.ts#L35-L72) ·
[Mutación bajo bloqueo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/skills/workshop/library.ts#L308-L371) ·
[Archivo y restauración](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/skills/workshop/library.ts#L576-L680) ·
[Versionado](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/skills/workshop/skill-versions.ts#L69-L107)

El Gateway resuelve el agente y el espacio antes de despachar y pasa
al taller la comprobación de autoridad de la solicitud. El registro
de cambios conserva el agente, la acción, el actor, la versión previa
y los identificadores de sesión y ejecución cuando están disponibles.
[Admisión del Gateway](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/skills-workshop.ts#L37-L123) ·
[Registro de cambios](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/skills/workshop/changes.kernel.ts#L19-L89)

## Recorrido de Jarvis

El taller del modelo queda ligado al agente del chat privado durable.
Cada llamada requiere una aprobación firmada de un solo uso. La
revisión fija la revisión y la huella del manifiesto y, en la edición
de un archivo, la ruta declarada y la huella anterior. Se conserva la
sustitución exacta del manifiesto admitida antes de este incremento.

| Operación | Efecto revisado |
| --- | --- |
| Consultar y ver | Localiza habilidades y sus recursos del agente actual. La lectura de un recurso se limita al texto admitido. |
| Crear | Guarda el manifiesto como habilidad local nueva y desactivada. |
| Archivar | Retira la habilidad de uso activo conservando sus bytes y su historial. La biblioteca nativa distingue el estado archivado. |
| Restaurar | Recupera la habilidad archivada con los mismos recursos y la deja desactivada. El dueño conserva el control de la activación. |
| Editar manifiesto | Sustituye el texto revisado y conserva las declaraciones de recursos. |
| Escribir o retirar recurso | Modifica sólo una ruta declarada de texto UTF-8 de hasta 8 KiB. El texto nuevo enviado desde el chat admite hasta 8.000 bytes. Una escritura puede completar un recurso que la revisión fijó como ausente. |

Las versiones previas completas conservan la reversión existente
dentro de su límite de retención. La biblioteca nativa admite archivo
y restauración por RPC firmado. Los recursos del taller son datos. Su
edición carece de autoridad para ejecutarlos, acceder a otras rutas o
usar la red. Quedan abiertas otras bibliotecas y los workers remotos.

La versión actual del almacén lee los registros anteriores. Un binario
previo a este incremento requiere una copia compatible para abrir un
registro con habilidades creadas o archivadas desde el taller.

## Cualificación del ciclo y la habilitación

La CI de `1b05f176f95d1bf985398d2abb0c8f7b117f55cf` ejecutó la
integración de Jarvis con IPC firmado y proveedor sintético. El caso
Swift comprobó el flujo de habilitación de la biblioteca nativa con
decisiones sintéticas y un transporte de prueba.
[CI remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43029067845)

| Comprobación | Resultado observado |
| --- | --- |
| Creación y edición | El taller creó una habilidad deshabilitada, escribió dos versiones de un recurso UTF-8 declarado y rechazó una huella obsoleta. |
| Archivo y restauración | El archivo conservó el recibo y la segunda versión del recurso al reabrir el perfil. Restaurar recuperó sus bytes y huella exactos y dejó la habilidad deshabilitada. Después de archivar y volver a restaurar una habilidad que estaba habilitada, su manifiesto quedó fuera del siguiente turno. |
| Reversión | La operación del dueño `skills.rollback` recuperó los bytes y la huella de la primera versión del recurso. La habilidad seguía deshabilitada. |
| Confirmación independiente | Cancelar la confirmación nativa mantuvo la habilidad deshabilitada y evitó enviar `skills.enable`. Un nuevo intento revisó identidad, revisión, huella y manifiesto, y envió exactamente una habilitación al aceptarse. |
| Autoridad de la habilitación | El modelo no recibió `skills.enable`. El cliente firmado de lectura y una revisión obsoleta fueron rechazados. El cliente firmado del dueño habilitó la versión vigente con una solicitud separada, y su manifiesto apareció en el siguiente turno. |

Pasaron 877 casos XCTest sin fallos. El focal local pasó 37 casos, con
un pico de 3.883.008 bytes y limpieza confirmada. La confirmación de la
biblioteca forma parte de la app. La RPC de habilitación comprueba la
autoridad del cliente firmado del dueño y la revisión exacta del
registro.
[Integración firmada](../../tests/test_skill_workshop_service.py) ·
[Prueba nativa](../../native/JarvisDesktop/Tests/AppLayoutTests/SkillWorkshopApprovalTests.swift) ·
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)

## Cualificación con Codex real por IPC firmado

El 16 de noviembre de 2026, el servicio de Jarvis de `aafcd49d` usó
Codex con ChatGPT 0.163.0 en un perfil aislado de macOS. El dueño
completó el acceso oficial. La prueba firmada comprobó los argumentos
exactos y que el estado previo se conservaba hasta aprobar cada
mutación del taller. Se rechazó guardar esa aprobación como permanente.
[CI del código probado](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43636049769)

| Comprobación | Resultado observado |
| --- | --- |
| Creación y recurso | Codex creó la habilidad deshabilitada en la revisión 1. Dos escrituras aprobadas del recurso UTF-8 declarado produjeron las revisiones 2 y 3. Se cotejaron por separado los bytes, el SHA-256 y el recibo de cada efecto. |
| Archivo y restauración | Codex archivó la habilidad en la revisión 4. El mismo perfil reabrió con el estado archivado, los 25 bytes del recurso y el recibo original. Codex restauró esos bytes con la misma huella en la revisión 5, deshabilitada. |
| Reversión | El cliente firmado del dueño ejecutó `skills.rollback` a la revisión 2. El registro avanzó a la revisión 6 y recuperó los 24 bytes y SHA-256 de la primera versión del recurso. La habilidad siguió deshabilitada. |
| Habilitación separada | El catálogo de Codex carecía de `skills.enable` y `skills.rollback`. Se rechazaron las solicitudes de habilitación de revisiones obsoletas y de un cliente de lectura. Tras revisar el manifiesto y la revisión 6, una solicitud separada del cliente firmado del dueño habilitó la revisión 7. El manifiesto se envió a Codex sólo en el chat nuevo posterior a la habilitación. Los bytes del recurso quedaron fuera del contexto automático. |

El flujo de confirmación de la biblioteca se comprobó por separado en
Swift con decisión y transporte sintéticos. Cancelar evita enviar
`skills.enable`. La confirmación muestra el manifiesto. Al aceptarla,
el cliente envía una sola solicitud con la revisión y la huella exactas.
[Prueba Swift](../../native/JarvisDesktop/Tests/AppLayoutTests/SkillWorkshopApprovalTests.swift#L228)

Pasaron 38 pruebas focales en un volumen supervisado. El recorrido
con Codex tuvo un pico temporal de 29.364.224 bytes. Se confirmó la
salida de sus procesos, la liberación del bloqueo y la ausencia del
socket antes de desmontar y retirar el volumen.
[Evidencia de los recibos](qa/skill-workshop-codex-ipc-20261116.json)
