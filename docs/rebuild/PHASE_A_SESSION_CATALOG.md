# A-14 · Catálogo de sesiones en la ventana de Jarvis

**29 de diciembre de 2026 · Recorrido cerrado con límites.**
[Acta técnica](qa/a14-catalogo-20261229.json) · [CI del código 5f404640](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52433315953) · [Matriz](OPENCLAW_BASELINE_PARITY.json)

La barra lateral busca por título, grupo y nombre de carpeta dentro del
catálogo al que tiene acceso el usuario. Ignora mayúsculas y tildes. Para
incluir conversaciones archivadas hay que marcar «Mostrar archivadas».
La etiqueta «Árbol Git registrado» exige un proyecto activo del mismo
ámbito con ruta e identidad de raíz coincidentes. Sólo describe el registro.
Comprobar el HEAD actual sigue siendo necesario antes de operar sobre él.

## Referencia y alcance

[OC-50](REA_COVERAGE.json) estudia 15 archivos de OpenClaw en
`1e3ff306abaff29f03e7668d53b01c07f10294ac` mediante REA. Se analizaron
184.923 bytes, 23.246 nodos de sintaxis y 579 hallazgos, sin errores de
análisis. Persisten 5.467 incógnitas semánticas. El lote conserva las rutas,
las huellas y los identificadores de evidencia. No se ejecutó OpenClaw.

| Referencia de lectura | Comprobación propia |
| --- | --- |
| `session-rename.ts`, `command-palette-session-search.ts`, `app-sidebar-session-list-render.tsx` | Distinguir el título editable, los datos de organización y el filtro. La selección puede permanecer en un chat que el filtro oculta. |
| `sessions-patch-archive.ts`, `sessions-list-archived.test.ts`, `sessions-search-scope.ts` | Mantener una sola fila por chat y respetar el ámbito y la visibilidad de archivadas. |
| `sessions-delete.ts`, `server.sessions.delete-state-lifecycle.test.ts`, `server.sessions.archive-failed-worker.test.ts` | Distinguir un fallo antes de confirmar la escritura de otro durante la limpieza posterior. |

Se conservan [los lotes](qa/sessions-codex-ipc-20261114.json) y el
[recorrido de grupos y árbol Git con Codex](qa/paso-2-codex-20261226.json).
Las comprobaciones de esta acta se hicieron con perfiles sintéticos,
servicio de Jarvis, SQLite real y cliente local sin cuenta ni inferencia.
Las apps de QA proceden de CI y usan el núcleo correspondiente con Python
externo. El bundle autocontenido se comprobó por separado en CI.

## De la ventana al almacenamiento

El primer perfil usó el código `8d108c0b`. Un disparador SQLite abortó el
borrado del vínculo de «Retirada QA» después de confirmarse el borrado
del estado. El servicio devolvió `session_cleanup_pending`. Ninguna lectura
por IPC firmado ni la barra lateral recuperaron el chat eliminado. «Origen
QA» siguió en Fijadas y los otros dos chats en «Equipo QA · Atlas».
La consulta `brujula` devolvió solo «Brújula Sur». La primera asignación
directa del valor de accesibilidad no activó el filtro. La evidencia
positiva corresponde a escribir en el campo enfocado.

1. Se intentó renombrar «Faro Norte» a «Fallo QA». Un segundo disparador
   abortó la actualización. El diálogo permaneció abierto con un error
   y el catálogo conservó «Faro Norte».
2. Al guardar «Luna Norte» desapareció la coincidencia por «Faro» y
   «LUNA» encontró el chat. El filtro por grupo devolvió los tres.
   Al archivar, la ventana y el servicio confirmaron el nuevo nombre
   y el archivo. Se creó además un chat temporal antes de cerrar.
3. Al volver a abrir la app se conservaron los tres chats durables.
   No reaparecieron el borrado ni el temporal. «Mostrar archivadas»
   hizo visible «Luna Norte» con su grupo y árbol. Restaurar devolvió
   la conversación a la lista activa. SQLite informó `quick_check = ok`.

En esa primera revisión el aviso de error seguía visible tras el guardado
correcto. La nueva revisión identifica la operación y el ámbito del fallo.
El reintento confirmado retira su propio aviso y conserva los de otras
operaciones. Se acortó también la etiqueta del selector para que el
nombre del agente quepa en la barra lateral.

En el perfil nuevo de `5f404640` se repitió el fallo y se guardó el cambio.
La consulta anterior devolvió cero filas y la nueva, una. El aviso
desapareció y se leyó el nombre completo del agente. El ciclo de archivo,
chat temporal, reinicio y restauración coincidió con los datos del servicio.
El grupo, la fijación y la etiqueta Git permanecieron visibles. Los dos
volúmenes se desmontaron. Cada ejecución quedó por debajo de 206 MiB
de uso máximo y del plazo de diez minutos. La primera CI se canceló al
publicar la revisión que corregía el aviso.

## Fallos cubiertos por la CI remota

- Cinco pruebas Python de IPC y persistencia cubren reversión de nombre
  y archivo, alta de vínculo fallida, borrado abortado, limpieza entre
  dos bases interrumpida y error de lectura. Sólo se omite una referencia
  cuya sesión falta de forma confirmada. Un enlace residual se conserva
  para conciliación y bloquea operaciones sobre un lote incompleto.
- Ocho pruebas Swift cubren búsqueda y secciones, identificación de
  árboles, acuses de otra sesión, actualización tras errores, retirada de
  permisos, páginas obsoletas y reintentos con el mismo mensaje de error.

La CI del código pasó con 5853 pruebas Python en Ubuntu (48 omitidas),
5900 en macOS (1 omitida), 1078 pruebas Swift y 11 del relay de Chrome.
También pasaron la compilación del bundle y la instalación aislada del paquete.

El recorrido queda limitado al catálogo autorizado de Jarvis en macOS.
No cubre búsqueda dentro del historial, reparación automática de vínculos
residuales ni la atribución al solicitante y al aprobador en colaboración.
Ese último control continúa en [A-17](PHASE_A_BACKLOG.md#punto-de-reanudación).
