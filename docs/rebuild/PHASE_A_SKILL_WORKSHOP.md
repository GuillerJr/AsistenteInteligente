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
usar la red. Quedan abiertas la comprobación con Codex real, otras
bibliotecas y los workers remotos.

La versión actual del almacén lee los registros anteriores. Un binario
previo a este incremento requiere una copia compatible para abrir un
registro con habilidades creadas o archivadas desde el taller.
