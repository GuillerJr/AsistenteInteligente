# Configuración, grupos y responsables de sesiones

El punto 18 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
amplía la gestión de sesiones desde el agente. El alcance abarca aplicar
la misma configuración admitida a varios chats, administrar un catálogo de
grupos y asignar la responsabilidad de una sesión a una identidad conocida.
Cada efecto necesita su propia aprobación ligada al alcance que se revisó.

## Contratos observados con REA

Los lotes OC-39C y OC-39D analizan fuentes inertes de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo procede del
objeto Git de esa revisión y se registró con su huella SHA-256. El
análisis cubre las selecciones y conserva los imports y relaciones fuera
del alcance como incógnitas. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-39C | Siete fuentes TS, 101.658 bytes, cero fallos de análisis y 2.277 incógnitas semánticas. Entrada de agente, esquema, resolución, expectativas y ejecución de lotes. | `ev_59b872991f8a5ba0b9cd06d82696a9fab4eca8732f5be11611728da485b8651f` |
| OC-39D | Siete fuentes TS, 73.550 bytes, cero fallos de análisis y 1.870 incógnitas semánticas. Catálogo, miembros, identidades asignables y persistencia de la responsabilidad. | `ev_42c8b99a5d14a063016ae2ce63e605be5330138f095a072e1c3af12547232a49` |

La herramienta `sessions` aplica el mismo parche a un máximo de 100
destinos visibles. Resuelve cada destino y vuelve a asociar los
resultados con los índices de entrada. El resultado contempla éxitos
parciales y un presupuesto separado para los detalles de los errores.
Para cambios del ciclo de vida exige la identidad durable de cada
sesión. El motor contrasta identidad, revisión y otras expectativas
según los campos solicitados. [Lote de la herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-tool-patch.ts#L98-L200) ·
[Expectativas del motor](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/sessions-patch-expectations.ts#L29-L93)

El catálogo de grupos conserva el orden y protege las mutaciones con
autoridad actual por destino. Reemplazar la lista exige conservar los
grupos con miembros. Renombrar o retirar un grupo comprueba la
pertenencia antes de retirar la entrada y avisa si un barrido dejó
cambios parciales. La revisión estática incluye los contratos del catálogo
y del barrido. [Herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-tool.ts#L390-L444) ·
[Catálogo y pertenencia](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/session-groups.ts#L75-L107) ·
[Renombre y retiro](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/session-groups.ts#L161-L224)

La asignación registra a la persona o agente responsable, quién hizo
la asignación y cuándo. El gateway toma la identidad de quien asigna
del contexto admitido. Una persona debe corresponder a un perfil
registrado y un agente a la configuración vigente. Antes de guardar,
el gateway revalida la autoridad, la visibilidad, la identidad de la
sesión y la del destinatario. El cambio de responsabilidad es
independiente de los permisos de lectura y de la identidad que creó la
sesión. [Contrato de la herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/sessions-tool.ts#L202-L225) ·
[Admisión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/sessions-mutations.ts#L338-L480) ·
[Escritura](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/sessions/session-accessor.sqlite-owner.ts#L52-L165)

## Recorrido de Jarvis

La herramienta `sessions` se admite desde un chat directo, privado y
persistente del dueño. Cada consulta y cada cambio requiere una
aprobación nueva. El modelo propone los identificadores y la revisión
muestra los títulos y las revisiones exactas. La operación conserva la
identidad del espacio de trabajo y la generación de seguridad del
origen. Los chats de destino pertenecen al mismo dueño y espacio de
trabajo, y las mutaciones requieren que estén inactivos.

| Acción | Efecto revisado |
| --- | --- |
| `list` | Devuelve metadatos de sesiones propias y grupos del espacio de trabajo. Puede filtrar por grupo. |
| `patch_many` | Cambia la fijación o el grupo de uno a ocho chats. La transacción aplica todo el lote si las identidades y revisiones siguen vigentes. |
| `group_create`, `group_rename`, `group_delete` | Gestionan el catálogo por dueño y espacio de trabajo. Los cambios que afectan a miembros revisan el conjunto exacto, con un máximo de ocho. |
| `assign_owner` | Asigna un cliente admitido o un agente configurado como responsable de un chat. Una asignación nula retira el responsable. El permiso de acceso, los miembros y el dueño que autoriza conservan sus roles. |

El ámbito y el tamaño del lote son propios de Jarvis. Usa una
transacción local para los cambios de grupo y el lote de configuración.
Los grupos previos que nacieron de una etiqueta se pueden consultar,
renombrar y retirar con la revisión de sus miembros. Las copias portátiles
conservan los nuevos registros como historial inerte.
La equivalencia amplia conserva pendientes el orden explícito del
catálogo, los valores predeterminados de grupo y los demás campos de
configuración de la referencia.

La revisión de OpenClaw es estática. Los clientes, las variantes de
ejecución y los workers externos a las selecciones quedan abiertos.

La coordinación migra de SQLite v1 a v2 en una transacción al abrir el
almacén durable. Conserva las etiquetas anteriores y la recuperación
lee respaldos de ambos formatos como historial inerte. Los ejecutables
anteriores a v2 requieren una copia de coordinación compatible para
abrir ese perfil. El recorrido de prueba usa IPC firmado con el proveedor sintético
y con Codex real en ejecuciones separadas.

## Cualificación del lote y la responsabilidad

El caso de `4a2ac55b084ced989a81dfaa27bea8ad38c12787` usa el
servicio real de Jarvis, IPC firmado, SQLite y un proveedor sintético.
Un chat privado de control administra dos chats persistentes de prueba.
[CI remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42933430843) ·
[Caso de integración](../../tests/test_session_admin_service.py)

| Comprobación | Resultado observado |
| --- | --- |
| Lote | La aprobación identificó ambos chats, sus títulos y sus revisiones. `patch_many` fijó y agrupó los dos en el grupo revisado y avanzó una revisión en cada uno. |
| Responsable | `assign_owner` guardó el cliente admitido y la identidad que hizo la asignación. El dueño pudo leer el marcador del chat A. El responsable recibió un catálogo vacío y se le denegó el historial de A. |
| Persistencia | Se cerró el servicio y se abrió una instancia nueva sobre el mismo dispositivo e inodo. La consulta firmada recuperó el grupo con sus dos chats, sus revisiones, su fijación y la asignación. Los recibos del lote y de la asignación conservaron su resumen y el SHA-256 del resultado entregado al proveedor de prueba. |
| Revisión obsoleta | Con el lote pendiente, otra conexión firmada cambió B. El lote y una asignación posterior que usaban la revisión anterior de B devolvieron `coordination_revision_changed` con efecto conocido. A conservó su estado y B conservó el cambio de la segunda conexión. |

La CI pasó en Ubuntu y macOS con 5.035 y 5.082 casos Python aprobados,
respectivamente. Pasaron los 876 casos XCTest y el bundle. El focal local
pasó 55 casos, con un pico de 10.006.528 bytes y limpieza confirmada.

## Cualificación con Codex real por IPC firmado

El 14 de noviembre de 2026, el servicio de Jarvis de `68c879d8` ejecutó
`sessions` con el cliente oficial Codex con ChatGPT 0.163.0 en un perfil
aislado de macOS. El dueño completó el acceso oficial. Se aprobaron sólo
los argumentos exactos de la prueba por IPC firmado.
[CI del código probado](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43632368340)

| Comprobación | Resultado observado |
| --- | --- |
| Lote | Una aprobación de `patch_many` fijó A y B y los añadió al mismo grupo. Ambos pasaron de revisión 1 a 2. Se cotejaron el estado y la huella del recibo con el resultado. |
| Responsable | `assign_owner` asignó A a otro cliente admitido y registró quién lo asignó. A avanzó a revisión 3 y conservó al dueño y sus miembros. El responsable obtuvo un catálogo vacío y se rechazó su lectura del historial de A, también después de reabrir. |
| Persistencia | El servicio cerrado y reabierto conservó dispositivo e inodo del perfil, grupo de dos miembros, fijaciones, revisiones, asignación y recibos. Dos consultas posteriores con Codex real reprodujeron el mismo SHA-256 de los 1.043 bytes del catálogo filtrado. |
| Revisiones obsoletas | Otra conexión del mismo dueño retiró a B del grupo y lo avanzó de revisión 2 a 3 mientras esperaba la aprobación del lote. El lote y la asignación posterior sobre la revisión 2 de B devolvieron `coordination_revision_changed` con efecto conocido. Se comprobó que A conservó su configuración y su responsable y que B conservó el cambio concurrente y siguió sin responsable. |

El primer recorrido se detuvo en una comparación del verificador que
serializaba las claves de los destinos del grupo en otro orden. La
continuación cotejó los recibos originales con el orden del protocolo
y completó los casos obsoletos en el mismo perfil, sin repetir las
escrituras válidas. El pico del volumen aislado fue de 49.287.168 bytes.
Se confirmó el cierre, la ausencia del socket, la liberación del bloqueo
y el desmontaje y retirada del volumen.
[Evidencia de los recibos](qa/sessions-codex-ipc-20261114.json)

La comprobación cubrió el servicio real en macOS mediante IPC firmado.
Quedan los campos de configuración adicionales, el orden explícito y
los valores predeterminados del catálogo en las familias amplias.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
