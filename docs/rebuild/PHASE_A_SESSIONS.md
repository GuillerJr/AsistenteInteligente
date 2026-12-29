# Configuración, grupos y responsables de sesiones

El punto 18 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
amplía la gestión de sesiones desde el agente. El alcance abarca aplicar
la misma configuración admitida a varios chats, administrar un catálogo de
grupos y asignar la responsabilidad de una sesión a una identidad conocida.
Cada efecto necesita su propia aprobación ligada al alcance que se revisó.

## Contratos observados con REA

Los lotes OC-39C, OC-39D, OC-40D y OC-40O analizan fuentes inertes de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo procede del
objeto Git de esa revisión y se registró con su huella SHA-256. El
análisis cubre las selecciones y conserva los imports y relaciones fuera
del alcance como incógnitas. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-39C | Siete fuentes TS, 101.658 bytes, cero fallos de análisis y 2.277 incógnitas semánticas. Entrada de agente, esquema, resolución, expectativas y ejecución de lotes. | `ev_59b872991f8a5ba0b9cd06d82696a9fab4eca8732f5be11611728da485b8651f` |
| OC-39D | Siete fuentes TS, 73.550 bytes, cero fallos de análisis y 1.870 incógnitas semánticas. Catálogo, miembros, identidades asignables y persistencia de la responsabilidad. | `ev_42c8b99a5d14a063016ae2ce63e605be5330138f095a072e1c3af12547232a49` |
| OC-40D | Cinco fuentes TS, 38.844 bytes, cero fallos de análisis y 1.042 incógnitas semánticas. Orden, preferencias, permisos y transacción del catálogo. | `ev_4797e2045367510ae1ed7f1c4743f18d3e2fa27df896fb1b3ce99037a9cd6310` |
| OC-40O | Seis fuentes TS y TSX, 97.291 bytes, 12.657 nodos AST y 2.917 incógnitas semánticas. Contrato de la carpeta predeterminada y apertura de otro chat. | `ev_7a2864050993644de414d22b39f292f73425909ea078fbcb2370cf08b20a0b4c` |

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
| `order` | Adelanta de uno a ocho chats en el orden de la revisión. Conserva los grupos, las fijaciones y el orden relativo de los demás. |
| `group_create`, `group_rename`, `group_delete` | Gestionan el catálogo por dueño y espacio de trabajo. Los cambios que afectan a miembros revisan el conjunto exacto, con un máximo de ocho. |
| `group_order` | Ordena el catálogo completo de grupos registrados, hasta 24. Cada entrada exige nombre, identificador y revisión vigente. |
| `group_defaults` | Guarda la preferencia de fijación para próximas incorporaciones. Conserva el estado de los chats existentes. |
| `group_join` | Incorpora de uno a ocho chats al grupo y aplica su preferencia con otra aprobación. |
| `group_folders` | Lista identificadores, nombres y revisiones de carpetas propias registradas sin revelar rutas. |
| `group_workspace` | Guarda la carpeta y la opción de exigir un árbol de trabajo Git existente. Una selección nula quita la preferencia. |
| `group_start` | Solicita una segunda decisión para abrir un chat privado y vacío en esa carpeta. |
| `assign_owner` | Asigna un cliente admitido o un agente configurado como responsable de un chat. Una asignación nula retira el responsable. El permiso de acceso, los miembros y el dueño que autoriza conservan sus roles. |

El ámbito y el tamaño del lote son propios de Jarvis. Usa una
transacción local para los cambios de grupo y el lote de configuración.
Los grupos previos que nacieron de una etiqueta se pueden consultar,
renombrar y retirar con la revisión de sus miembros. Las copias portátiles
conservan los nuevos registros como historial inerte.

La revisión de OpenClaw es estática. Los clientes, las variantes de
ejecución y los workers externos a las selecciones quedan abiertos.

La coordinación migra de SQLite v1, v2 o v3 a v4 en una transacción al abrir el
almacén durable. Conserva las etiquetas anteriores sin asignar carpetas por su
cuenta. La recuperación lee respaldos de los cuatro formatos como historial
inerte. Los ejecutables anteriores a v4 requieren una copia compatible para
abrir ese perfil. El recorrido de prueba usa IPC firmado con el proveedor sintético
y con Codex real en ejecuciones separadas.

## Orden y preferencias del grupo

El 12 de diciembre de 2026 se amplió el contrato con OC-40D. La referencia
reúne el catálogo en una transacción y revisa por separado la autoridad
para guardar la carpeta y el uso de un árbol de trabajo Git.
[Catálogo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/session-group-catalog.kernel.ts#L152-L193) ·
[Preferencias y permisos](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/sessions-groups.ts#L114-L183)

En Jarvis, `list` devuelve los grupos en orden y permite recuperar el
catálogo completo mediante `next_offset` mientras `has_more` sea verdadero.
El dueño revisa una sola secuencia para `group_order`. La operación
contrasta todos los identificadores, nombres y revisiones del espacio.
Un cambio concurrente invalida el lote completo. Los grupos sin posición
quedan al final por nombre. Las etiquetas heredadas sin identificador se
pueden registrar mediante un renombre con revisión de miembros.

El orden de los chats respeta primero los grupos con posición y después
la secuencia de `order`. La vista de coordinación de `product.snapshot`
mantiene prioritarios los chats fijados. El traslado a otro espacio borra
la posición personal del chat. Las preferencias de un grupo sobreviven
al renombre y se retiran al eliminarlo.

`default_pinned` admite `true` para fijar, `false` para desfijar o `null`
para conservar la fijación. Si falta en el resultado de `list`, se usa
`null` en la revisión de `group_join`. El servicio comprueba de nuevo el
valor, el grupo, su revisión y cada chat antes de incorporar el lote.
`patch_many` conserva su semántica de cambios explícitos. Cada grupo
sigue ligado a su espacio original y las acciones conservan los permisos
de los chats.

## Carpeta al iniciar un chat

OC-40O sigue la [preferencia de grupo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/sessions-groups.ts#L114-L183)
hasta la [apertura de una conversación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/e2e/session-management.group-defaults.e2e.test.ts#L291-L304).
El dueño revisa la carpeta registrada y el uso de Git. Jarvis vincula la
selección al grupo y al identificador, revisión, nombre, dispositivo e inodo
del espacio admitido. Para Git exige un proyecto persistente y activo en esa
raíz. Coteja la revisión, identidad y huella de sus metadatos, incluido HEAD
directo o una rama local con referencia suelta o empaquetada. La huella no
acredita el contenido de todos los archivos. No se ejecuta Git ni se crean
ramas o árboles de trabajo. Las ramas con caracteres fuera del subconjunto
ASCII admitido y las que aún no apuntan a un commit se rechazan.

Al aceptar `group_start`, se vuelven a comprobar las revisiones y el destino.
Se utiliza el título revisado, la etiqueta del grupo y la preferencia de
fijación. Si cambia el espacio, la etiqueta pertenece al espacio de destino.
El chat nuevo no recibe mensajes, permisos, participantes ni turnos del
anterior. Si se interrumpe el alta, solo se descarta una sesión nueva vacía
sin vínculo confirmado. Un resultado incierto bloquea la repetición automática.

[Pruebas del servicio](../../tests/test_session_group_workspace.py) ·
[Migración y recuperación](../../tests/test_session_group_workspace_recovery.py)

La cobertura añadida incluye [migración, persistencia y cancelación](../../tests/test_session_administration.py),
[aprobaciones independientes por IPC](../../tests/test_session_admin_service.py)
y [revisión nativa](../../native/JarvisDesktop/Tests/AppLayoutTests/SessionApprovalTests.swift).
La prueba de noviembre con Codex real cubrió las acciones anteriores.
En el [ensayo con proveedor sintético](qa/paso-2-20261226.json) se abrieron
dos carpetas de prueba, se ordenaron grupos y chats y se confirmó la
persistencia del chat vacío en su destino. En un repositorio Git de prueba
se rechazó el árbol sin registrar. Al cambiar HEAD, la revisión anterior
no pudo abrir un chat. Una revisión nueva lo abrió sin ramas adicionales,
permisos heredados ni mensajes.

La [prueba con Codex](qa/paso-2-codex-20261226.json) cubrió `order`,
`group_order`, `group_defaults`, `group_join`, `group_folders`,
`group_workspace` y `group_start`. Denegar la adhesión dejó el catálogo
intacto. El chat nuevo quedó fijado en su carpeta, vacío y sin permisos
heredados. El árbol Git sin registrar fue rechazado. Cambiar HEAD tras el
registro invalidó la revisión. Una nueva aprobación permitió abrir el chat
sin modificar HEAD ni crear ramas. Se verificó la persistencia tras
reiniciar en ambos casos. Queda la comprobación visual en la app.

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
El [segundo recorrido con Codex por IPC](qa/paso-2-codex-20261226.json)
acreditó el orden, la fijación, la carpeta, el alta con árbol Git registrado
y el rechazo al cambiar HEAD. La [comprobación de A-14](PHASE_A_SESSION_CATALOG.md) acredita la presentación
del grupo y del árbol registrado en la barra lateral y los fallos de persistencia.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
