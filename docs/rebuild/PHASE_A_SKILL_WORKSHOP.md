# Creación, archivo y recursos del taller de habilidades

El punto 21 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
amplía `skill_workshop` con el ciclo local de una habilidad y la
edición y alta de recursos. Las mutaciones siguen vinculadas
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
| OC-40T | Cinco fuentes TS, 56.543 bytes, cero fallos de análisis y 1.709 incógnitas semánticas. Parches y lectura de revisiones. | `ev_ccd49f14f1a034b79c248c066a3699adc80023ea09b73a2710b5e2d7ee4eb039` |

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
| Consultar y ver | Localiza habilidades y sus recursos del agente actual. Los binarios devuelven sólo sus metadatos. |
| Crear | Guarda el manifiesto como habilidad local nueva y desactivada. |
| Archivar | Retira la habilidad de uso activo conservando sus bytes y su historial. La biblioteca nativa distingue el estado archivado. |
| Restaurar | Recupera la habilidad archivada con los mismos recursos y la deja desactivada. El dueño conserva el control de la activación. |
| Editar manifiesto | Sustituye el texto revisado y conserva las declaraciones de recursos. |
| Añadir recurso | Declara una ruta de soporte nueva y su contenido en la misma revisión. Deshabilita la habilidad. |
| Escribir o retirar recurso | Modifica una ruta declarada por revisión. El texto nuevo admite hasta 8.000 bytes UTF-8 y los binarios hasta 8 KiB decodificados. Se puede completar un recurso declarado como ausente. |

Las versiones previas completas conservan la reversión existente
dentro de su límite de retención. La biblioteca nativa admite archivo
y restauración por RPC firmado. Los recursos del taller son datos. Su
edición carece de autoridad para ejecutarlos, acceder a otras rutas o
usar la red. Quedan abiertas otras bibliotecas y los workers remotos.

## Parches de texto y consulta de versiones

OC-40T contrasta el [parche de coincidencia única](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/skills/workshop/library.ts#L485-L519)
y la [lectura de una versión conservada](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/skills/workshop/library.ts#L432-L454).
La referencia [valida las rutas de soporte](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/skills/lifecycle/workspace-skill-write.ts#L35-L72).
Los parches de Jarvis usan las rutas ya declaradas del manifiesto, incluso en subcarpetas.
Los nombres identifican recursos de una instantánea privada. La herramienta
no recorre directorios del Mac ni crea archivos en ellos.

Cada operación requiere aprobación de un uso en el chat privado y los
datos **actuales** de la habilidad y del agente. El flujo es el siguiente.

1. `versions` consulta la revisión vigente y hasta tres anteriores.
   `revision` es el número entero que identifica la copia. La etiqueta de
   versión del manifiesto puede repetirse y no sirve para seleccionar.
2. `view` con `version` igual a un número de revisión anterior devuelve
   el manifiesto de esa copia o, con `path`, su recurso declarado. La
   respuesta distingue la ficha actual y los metadatos de la copia leída.
   Si se retiró la copia, falla sin sustituirla por la actual. Consultar
   conserva el estado de activación y no añade revisiones.
3. Para editar, consultar primero el texto vigente. `patch` recibe
   `old_text` y `new_text`, hasta 4.000 bytes UTF-8 cada uno. Para un
   recurso, añadir la ruta y `expected_resource_sha256`. Omitir ambos
   para modificar el manifiesto. El nombre y los recursos declarados
   se conservan. Los binarios siguen su revisión independiente.
4. Comparar los fragmentos en la tarjeta. El texto anterior debe aparecer
   una sola vez, contando coincidencias solapadas. El reemplazo es literal,
   puede quedar vacío y debe cambiar el texto. El resultado completo
   admite 8.000 bytes. Una revisión obsoleta o un permiso retirado impiden
   publicar. Una habilidad ya activa aplica el cambio desde el siguiente
   turno. Habilitar una desactivada exige la decisión separada del dueño.

Los recibos de estas operaciones conservan identificadores, revisiones y
huellas sin los fragmentos ni el texto histórico. Se conserva la reversión
desde la biblioteca nativa. Las pruebas usan [datos sintéticos](../../tests/test_skill_workshop_store.py),
[IPC firmado](../../tests/test_skill_workshop_service.py) y
[tarjetas nativas](../../native/JarvisDesktop/Tests/AppLayoutTests/SkillWorkshopApprovalTests.swift).
La [prueba del 26 de diciembre](#altas-y-parches-con-codex) cubre el parche y la lectura histórica.

## Recursos binarios inertes (A-45)

La operación propia de Jarvis aplica la revisión de rutas, el versionado
y la omisión de contenido binario observados en OC-39I y OC-39J.
El formato de escritura y sus límites son decisiones de Jarvis.

1. El manifiesto declara la ruta en `resources`. El dueño aprueba la
   creación de la habilidad deshabilitada o selecciona una existente.
2. `view` con `path` devuelve tamaño y SHA-256 del recurso. La ausencia
   se identifica por una huella nula. Para un binario guardado devuelve
   `binary=true` y `text=null`, incluso si los bytes forman texto UTF-8.
3. `write_binary` exige el agente, la habilidad, sus revisiones, el nombre,
   la huella del manifiesto, la ruta y `expected_resource_sha256`. Esta
   última sólo admite `null` para la primera escritura. `content_base64`
   debe ser Base64 estándar canónico, sin espacios ni saltos de línea,
   de 1 a 8.192 bytes decodificados. Si se aporta `content_sha256`, debe
   coincidir con el SHA-256 calculado sobre esos bytes.
4. La tarjeta de aprobación muestra la ruta, la huella previa si existe,
   el tamaño y la huella nueva. Permite desplegar los datos en Base64.
   La escritura y la retirada por `remove_file` conservan la revisión
   anterior y deshabilitan la habilidad cuando hay cambios. Repetir una
   escritura idéntica con la revisión vigente conserva el estado.
5. `skills.rollback` permite al dueño recuperar la versión completa
   deshabilitada. Habilitarla sigue siendo una decisión independiente.

Se reservan para datos opacos las terminaciones `bin`, `dat`, `gif`, `ico`,
`jpeg`, `jpg`, `mp3`, `ogg`, `otf`, `png`, `ttf`, `wav`, `webp`, `woff` y
`woff2`. Estas rutas usan `write_binary` en lugar de `write_file`. La
extensión sólo clasifica la ruta. Jarvis conserva los bytes en el registro
privado, sin crear archivos en las rutas declaradas, abrirlos con una app,
interpretarlos como medios ni ejecutarlos. Las consultas del taller, los
recibos y el contexto automático omiten el contenido binario. El cliente
firmado puede recuperar los bytes exactos mediante `skills.resource`.

Cada entrada binaria nueva guarda su SHA-256 junto a los datos. La
validación comprueba la huella tanto en la revisión actual como en las
conservadas. Las bibliotecas anteriores siguen siendo legibles. Para
volver a una versión antigua de la app hace falta un respaldo compatible
anterior a estas escrituras. Se conservan los topes de 32 rutas, 128 KiB
de recursos por versión, tres revisiones previas y 4 MiB de registro.

Las pruebas cubren la [conservación y reversión de bytes](../../tests/test_skill_workshop_store.py),
la [aprobación mediante IPC firmado](../../tests/test_skill_workshop_service.py)
y la [revisión nativa](../../native/JarvisDesktop/Tests/AppLayoutTests/SkillWorkshopApprovalTests.swift).
La primera prueba con Codex usó un archivo de texto. La [segunda](#altas-y-parches-con-codex)
incluyó un binario inerte de siete bytes.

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

## Alta de rutas desde el taller

**A-45, punto 21.** El criterio de aceptación exige proponer una ruta
que todavía no esté declarada, revisar la ruta y el contenido juntos y
guardar ambos como una sola revisión. Una edición ordinaria con huella
nula solo puede completar una declaración previa. Una propuesta obsoleta
o rechazada debe conservar la versión, el estado y los bytes anteriores.
El alta debe dejar la habilidad deshabilitada. Solo el dueño puede volver
a habilitarla en una revisión independiente. La reversión debe recuperar
tanto la cabecera del manifiesto como el conjunto exacto de archivos.

**Referencia OC-41D.** REA analizó cuatro fuentes TypeScript de la misma
revisión fijada, 28.685 bytes sin errores de análisis y 932 incógnitas
semánticas. El esquema y la preparación de escrituras separan las rutas
de soporte del manifiesto y delimitan sus raíces. Las pruebas de la
referencia cubren los conflictos de rutas, los cambios externos y la
reversión de versiones. El [registro REA](REA_COVERAGE.json) conserva
rutas, huellas y vistas. No se ejecutó la referencia.

### Uso y límites

1. Consultar el agente del chat y la revisión actual de la habilidad
   mediante `session_status` y `skill_workshop` con `list`. Conservar su
   nombre, identificadores, revisiones y SHA-256 del manifiesto.
2. Para texto, proponer `add_file` con `path` y `text` de hasta 8.000 bytes
   UTF-8. Para datos binarios, usar `add_binary` con `content_base64` canónico
   y, si se conoce, `content_sha256`. Se conservan las extensiones admitidas
   y el límite de 1 a 8.192 bytes. En ambos casos omitir
   `expected_resource_sha256`, incluso si su valor fuera nulo.
3. La ruta nueva debe empezar por `assets/`, `examples/`, `references/`,
   `scripts/` o `templates/`. Se rechazan las rutas privadas, ocultas o
   ambiguas y los conflictos entre archivo y carpeta, incluso con cambios
   de mayúsculas o formas Unicode equivalentes. El límite de 16 segmentos
   y 512 bytes se aplica a la ruta completa. Cada manifiesto puede declarar
   32 recursos y debe seguir siendo legible desde el taller tras el alta.
4. La tarjeta nativa muestra la ruta que se añadirá a `SKILL.md` y los
   datos revisados. El servicio comprueba de nuevo la autoridad antes
   de guardar. Una sola publicación conserva la versión anterior, añade la
   ruta y los datos y deja la habilidad deshabilitada. El recibo devuelve
   la ruta, el tamaño y la huella de los datos junto con la revisión y la
   huella nuevas de la habilidad. Los archivos importados quedan intactos.
5. La biblioteca permite revertir el cambio recuperando la versión anterior.
   Habilitar sigue siendo una decisión separada. Eliminar el contenido con
   `remove_file` mantiene la declaración, por lo que la siguiente escritura
   utiliza `write_file` o `write_binary`.

### Evidencia de Jarvis

Pasaron 64 casos focales del taller y 83 de biblioteca, versiones y cruce
con el supervisor local. La primera selección conjunta excedía el máximo
de 100 casos y se dividió antes de ejecutarla. Se corrigió un ejemplo de
metadatos inválidos en la prueba de conservación de la cabecera. La prueba
por IPC firmado usa un modelo sintético. Verifica el rechazo desde otro
chat, la denegación, la revisión obsoleta, el recibo, la habilitación
separada y la reversión. La prueba del almacén incluye revocación en la
publicación, límites, relectura tras reiniciar y conservación del original.
Las pruebas de Swift comprueban las dos tarjetas en 260 puntos y el rechazo
de campos extra. Más abajo se detalla la comprobación con Codex real.

## Recibos de recursos con rutas largas

La selección del 26 de diciembre reprodujo dos fallos de lectura del
recibo de alta. Con una ruta UTF-8 válida de 512 bytes, el corte genérico
de la salida dejaba el JSON incompleto tanto para texto como para binarios.

El registro de `skill_workshop` conserva solo campos de auditoría. En el
alta y la consulta del recurso vigente incluye la ruta, los bytes, las
huellas del recurso y del manifiesto y la revisión. Omite el nombre y la
descripción de la habilidad, el cuerpo y los datos del recurso. La huella
y el tamaño de la salida se calculan sobre la respuesta íntegra entregada
al modelo. `output_truncated` también señala que se resumió el contenido.

El límite del resumen es de 4.096 bytes para dar cabida al escape JSON
de rutas heredadas. Se cotejaron evento y recibo por IPC firmado con un
proveedor sintético. Se comprobó además la serialización de 32 recibos
en un turno. Ese caso de carga se comprobó solo con el modelo sintético.
[Acta de pruebas](qa/a20-a45-20261226.json)

## Altas y parches con Codex

El 26 de diciembre de 2026 se usaron tres habilidades de prueba y el
cliente oficial por IPC firmado. [Acta](qa/fase-a-codex-20261226.json)

- En la primera, denegar el alta de texto y después la de un binario
  conservó las versiones y los archivos en cada caso. Cada alta posterior
  exigió otra aprobación. Se cotejaron la ruta, la huella y los bytes con
  la lectura de biblioteca. Revertir a la primera versión produjo la
  revisión 4, con el manifiesto original, sin recursos y deshabilitada.
- En la segunda, un parche sustituyó una sola coincidencia en un recurso
  anidado. Se enumeraron las versiones 3, 2 y 1. Leer la 2 dejó vigente
  la 3. Aunque el turno de Codex terminó, el recibo de un parche basado
  en la 2 registró `scoped_tool_skill_changed`. Se cotejaron el historial
  y los bytes actuales para comprobar que nada cambió.
- La tercera usó dos rutas de 512 bytes. Los recibos de alta midieron
  895 y 896 bytes y los de consulta, 843 y 856. Los cuatro fueron JSON
  legible y coincidieron con el evento. Se comprobó la reversión y el
  estado deshabilitado. El controlador hizo una solicitud independiente
  a `skills.enable` para el manifiesto sintético ya sin archivos.
  La revisión 5 lo habilitó y la 6 lo deshabilitó. La prueba de la
  confirmación visual de biblioteca se mantiene separada.
