# Parches, descargas y terminal propia de macOS

Este contrato propio amplía herramientas del workspace y procesos, dentro del
bloque de herramientas del Mac y navegador. No importa implementación, recursos
ni runtime de OpenClaw. No toca Terminal, credenciales o perfiles personales.

## Investigación por partes

La partición [OC-22A](REA_PART22A_SUMMARY.json) contiene cuatro fuentes TS y el
manifiesto, extraídos mediante `git show` de la revisión de referencia
`1e3ff306abaff29f03e7668d53b01c07f10294ac` a una carpeta privada nueva con archivos
de sólo lectura. Se conserva SHA-256 y blob Git de cada fuente. No se ejecutó
el clon ni se cambió su árbol. No se relajó la política de integridad de REA.

REA produjo el padre
`ev_e6487a9f6786e546c9ba11309b8d8f72bc80eafb6eff7e15a2207da4c4dc654e`
y la vista resumen
`ev_eb99fd1cfeabd10b2ffde9f3fc7267ef9728879356aacdbb1ea9e20bcac6ba38`.
La selección se parseó, pero la cobertura de aplicación sigue parcial y la
semántica desconocida, con **720 incógnitas**. Las dependencias externas a la
selección siguen sin revisar. La presencia de interfaces write/resize/kill y de
marcadores de parches es observación estática, no ejecución ni paridad completa.

El bundle privado de evidencia tiene SHA-256
`5200928e34dcb4e94b64b3cc3ef28dd831db0601735cedaa7597a56c65886e36`.
Las decisiones de diseño y su verificación siguientes son independientes.

## Diff unificado de texto

`workspace_patch` exige `{patch, expected_sha256}`. El texto usa cabeceras
`---`/`+++` y hunks `@@ -inicio,cantidad +inicio,cantidad @@` con coordenadas,
conteos y contexto exactos. Un prefijo `a/` o `b/` de cabecera se retira; el mapa
fija la ruta relativa resultante. `/dev/null` declara alta o baja. Cabeceras con
rutas diferentes declaran movimiento y admiten cambiar texto en el mismo paso.
Un movimiento sin hunks conserva bytes; alta/baja vacías son explícitas.

Cada ruta debe estar en `expected_sha256`: SHA-256 actual para un origen y `null`
para un destino nuevo. No hay selección implícita, búsqueda aproximada de hunks,
creación automática de directorios ni ejecución de shell, Git o una utilidad de
patch. Se limita a 16 operaciones, 96.000 bytes de patch y 32.000 bytes por archivo.
Las rutas agregadas tienen un presupuesto de 8 KiB, sin caracteres de control,
para que la revisión y los recibos permanezcan acotados.
Las rutas duplicadas/interdependientes se rechazan: no hay ciclos de movimiento.
El marcador estándar de ausencia de salto final conserva exactamente esos bytes.

Se aplican los mismos límites de rutas privadas, symlinks, hardlinks, propietario,
workspace físico y parent descriptors de las herramientas existentes. Se prepara
y sincroniza cada archivo temporal; después se revalidan **todos** los hashes y
fingerprints antes del primer efecto. La autoridad única concede la operación
exacta; cada publicación posterior revalida la misma lease ya comprometida.

La publicación es atómica **por archivo**, no una transacción del conjunto. Los
destinos nuevos se publican sin sobrescritura; los movimientos borran el origen
sólo después de verificar el nuevo archivo. Un fallo/revocación tras un efecto
queda `unknown` con datos de los archivos completados y la fase del archivo incierto, sin repetir el patch ni
restaurar automáticamente sobre cambios ajenos. Si la limpieza es incierta, el
resultado también lo conserva. No se atribuye aislamiento contra malware con el
mismo usuario. Editar texto conserva los permisos ordinarios del origen.

## A-29 · Parche de bytes y cambio de modo independiente

La selección estática OC-40I del 12 de diciembre de 2026 contrasta seis fuentes
de la misma revisión de OpenClaw. REA analizó 68.923 bytes, 8.890 nodos AST
y 127 hallazgos sin fallos de análisis. Quedaron 1.911 incógnitas semánticas.
El recorrido observado [valida el conjunto antes de publicar](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/apply-patch.ts#L150-L175)
y [rechaza contenido UTF-8 inválido](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/utf8-file.ts#L1-L15).
La selección no acredita un formato binario ni una orden de cambio de modo
en OpenClaw. Las dos operaciones siguientes son propias de Jarvis.
[Registro de fuentes y huellas](REA_COVERAGE.json)

| Registro OC-40I | Identidad |
| --- | --- |
| Partición SHA-256 | `db863d7e4047b4992011646b449e7ba740cb6ad1c384954be9425ad97b9f3c21` |
| Evidence ID padre | `ev_562e321bce6713d3c70bc66e9315e5d78a9decefaa71d8a48cfa3bd3306c5f9e` |
| Evidence ID del resumen | `ev_9dadcb305c032db99b80794195a9a88bb1da26d790cbe9f7f5550595d5f9e392` |

`workspace_read` con `metadata_only=true` devuelve ruta, tamaño, huella
SHA-256, permisos octales y modo Git sin incluir el contenido. El límite
por archivo sigue en 32.000 bytes. Cada llamada a `workspace_patch` requiere
una decisión nueva del cliente que inició el turno. Junto al mapa
`expected_sha256` se admite exactamente una de estas opciones.

| Opción | Revisión y efecto |
| --- | --- |
| `patch` | El diff de texto descrito arriba. |
| `binary` | Una ruta `path`, sus permisos previos `expected_permissions`, posición en bytes desde cero `offset`, cantidad a retirar `remove_bytes`, bytes a insertar en `base64` canónico y huella final `result_sha256`. Se verifica el resultado antes de publicar y se vuelven a comprobar bytes, permisos e identidad después. |
| `git_mode` | Una ruta `path`, sus permisos previos `expected_permissions` y un cambio explícito de `old_mode` a `new_mode` entre `100644` y `100755`. Se conservan el contenido, el inodo y los bits de lectura y escritura. |

El parche binario admite una creación con permisos y huella anteriores
nulos, posición y cantidad a retirar cero y permisos finales `0600`.
Para sustituir bytes existentes se exige un archivo sin ejecución.
En ambas operaciones nuevas se rechazan permisos especiales, escritura de
grupo o terceros y cambios de modo o huella posteriores a la revisión.
Se exigen archivos ordinarios del dueño sin enlaces adicionales.

En el [ensayo por IPC](qa/paso-2-20261226.json) el proveedor sintético
solicitó crear y modificar por rango un archivo binario inerte. Se rechazó
una huella obsoleta. Se denegó el cambio de permisos y después se revisaron
por separado las transiciones `0600` → `0700` → `0600`. Persistieron
el contenido esperado y el inodo tras los cambios de modo y el reinicio.

El [recorrido con Codex por IPC](qa/paso-2-codex-20261226.json) confirmó
los permisos, los recibos de alta y edición y el rechazo por versión
obsoleta. El archivo de seis bytes conservó su huella y su inodo al
alternar los permisos y reabrir el perfil. Nunca se ejecutó. Queda
comprobar la presentación de las tarjetas en la ventana de Jarvis.

El modo Git se calcula con el bit de ejecución del dueño. Tanto `0641`
como `0650` corresponden a `100644`. Los parches binarios y la publicación
de archivos en GitHub siguen bloqueados si cualquiera puede ejecutarlos.
La concesión de ejecución añade únicamente el bit del dueño. Por ejemplo,
`0640` pasa a `0740`. Retirar la ejecución borra los tres bits de ejecución
y conserva los demás permisos ordinarios. El modo se cambia por descriptor
abierto y se coteja con una segunda lectura. Un fallo posterior al cambio
deja el efecto sin confirmar. La operación tampoco ejecuta el archivo,
invoca Git ni toca su índice. Quedan fuera el formato comprimido
`GIT binary patch`, la modificación de enlaces y los cambios de propietario.

Los [casos sintéticos](../../tests/test_workspace_binary.py) cubren la
inserción y retirada de bytes, el alta, el rechazo de revisiones obsoletas,
la verificación de modos, la cancelación, el fallo de sincronización y dos
decisiones independientes por IPC. El
[contrato de revisión nativa](../../native/JarvisDesktop/Tests/AppLayoutTests/WorkspacePatchReviewTests.swift)
comprueba la descripción de permisos y las restricciones de cada solicitud.
Tras el ensayo con Codex por IPC descrito arriba, queda comprobar en la
ventana la presentación de las dos decisiones.

## Publicación de descargas revisadas

`WorkspaceTools.publish_download` es el helper interno de `browser_download`.
No crea otra autorización: exige su lease original ya comprometida, argumentos
exactos con `path` coincidente y el guard fresco del host. Revalida la autoridad
antes y después del guard, y justo antes de publicar. Acepta como máximo 64 KiB,
crea únicamente un destino nuevo modo 0600 y no usa el nombre de una cabecera HTTP.
La relectura de los bytes, inode y hash verifica la copia. Se conservan las
restricciones de rutas/ancestros y la incertidumbre si falla después de publicar.

## PTY propia y aislada

`process_run` añade `pty: true` y `rows`/`cols` opcionales de 1 a 500, por defecto
24 × 80. El backend productivo de esta ampliación es macOS con Seatbelt. Si no
está disponible, falla cerrado; no cambia a un proceso sin sandbox ni a Terminal.
El modo de pipes existente conserva su contrato en macOS y Linux/bubblewrap.

El host crea un par `os.openpty`; el hijo propio obtiene su terminal de control
mediante un bootstrap constante `-I -S` y `TIOCSCTTY`, y reemplaza ese proceso por
el comando sandbox. El argv permanece separado del código constante. No hay
`preexec_fn`, importación de configuración Python ni un shell sin confinamiento.
La política permite sólo esa PTY concreta y el alias de su terminal de control;
red, fork y rutas privadas siguen denegados. El bootstrap conserva los descriptores
de custodia del perfil a través de `exec` hasta que termina el hijo cooperativo.

La salida y stderr están fusionados como corresponde a una terminal. El reader
no bloqueante conserva cursor, digest, límite de salida y timeout del supervisor;
los descriptores se cierran antes de señalar asentamiento. `process_send` requiere
su propia aprobación para bytes exactos. EOF lógico sólo se ofrece en modo
canónico; un terminal raw lo rechaza antes de escribir. Una entrega parcial,
revocación o cancelación detiene la carga propia y conserva incertidumbre.

`process_resize` requiere aprobación para proceso/filas/columnas y relee el tamaño
del kernel. `process_signal` permite sólo SIGINT o SIGTERM sobre el proceso propio
de esa conversación. Aceptar una señal no confirma su salida ni revierte efectos.
`process_stop` y el cierre del scope conservan el mismo dueño hasta recogerlo.

Este terminal sirve programas admitidos —incluido un REPL Python real— bajo el
mismo confinamiento de un solo proceso. No se anuncia como shell arbitrario con
pipelines o árboles de procesos. Permitir fork sin una nueva frontera de custodia
ampliaría los privilegios y haría falsa la recogida por PID único; se conserva la
prohibición. El ámbito más amplio de procesos distribuidos no queda certificado.

Las APIs utilizadas se contrastaron con las fuentes primarias de Python:
[`os.openpty`](https://docs.python.org/3.11/library/os.html#os.openpty),
[`termios` y tamaño de terminal](https://docs.python.org/3.11/library/termios.html),
[descriptores con asyncio](https://docs.python.org/3.11/library/asyncio-eventloop.html#asyncio.loop.add_reader)
y [subprocesos y descriptores heredados](https://docs.python.org/3.11/library/subprocess.html).

## Verificación del incremento

El focal final pasó **151 pruebas Python**, en
`/private/tmp/jarvis-patch-pty-qualified-final.log`: workspace, patch, procesos, PTY y
custodia. Incluye archivos reales, autorización central, alta/edición/baja/movimiento,
hunks múltiples, EOF exacto, preflight completo, límites, denegación, revisiones
obsoletas, rutas privadas, enlaces y efecto parcial sin replay. El helper de
descarga se prueba con su lease real, 64 KiB, no sobrescritura, revocación y cambio
de raíz. Las decisiones son sintéticas sobre datos privados nuevos de prueba.

La PTY se cualificó con Seatbelt real: isatty y grupo de terminal, tamaño observado,
REPL que calculó 7319, stdin y EOF, resize, SIGINT/SIGTERM, revocación tras un byte,
cancelación, límite de salida, fallo de arranque y lease flock retenida por el hijo.
También se probaron denegación de conexión a un listener propio, lectura/escritura
fuera del workspace y fork. Ninguna prueba controla una ventana de Terminal.

El primer focal de 16 casos tuvo 15 aprobados y uno fallido: su oráculo confundía
crear un socket con conectar a la red. Se corrigió para intentar una conexión a un
listener TCP sintético propio y comprobar la denegación real. El log inicial
`/private/tmp/jarvis-pty-first.log` conserva ese fallo; no fue un cambio de la
política de sandbox. La selección ampliada posterior pasó completa.

La cualificación GUI del bloque global, sus identidades, suites completas,
paquetes y CI se registran por separado por el coordinador. Compilar o estas
pruebas de contratos no cierran por sí solas toda la familia A-29/A-30 ni la fase A.
