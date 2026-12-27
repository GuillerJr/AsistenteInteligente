# A-15 · Exportación de una conversación en Markdown

## Referencia de OpenClaw con REA

El lote [OC-42](REA_COVERAGE.json) estudia cómo exportar el chat elegido
aunque la ventana solo muestre una parte. Se extrajeron ocho archivos
TypeScript del commit `1e3ff306abaff29f03e7668d53b01c07f10294ac` mediante
`git show` en una carpeta temporal privada de solo lectura. Las huellas de
E304, E305 y E307 coinciden con la [matriz](OPENCLAW_BASELINE_PARITY.json).
E306 trata del archivo de reuniones y pertenece a A-66.

### Observaciones estáticas

| Etapa | Fuentes de la partición | Comportamiento observado en el código |
| --- | --- | --- |
| Permiso y destino | E304, `ui/src/lib/session-method-access.ts` | El cliente exige conexión, disponibilidad de `chat.history` y alcance de lectura aplicable a la sesión. Conserva la identidad del cliente, la conexión, la sesión y el agente. Rechaza el cambio de contexto antes de entregar el texto. |
| Historial completo | E307, `ui/src/lib/chat/history-message-identity.ts` | Lee las páginas desde el final y recompone el orden cronológico. Comprueba que el desplazamiento avance y que se mantengan la sesión y el total. Distingue solapamientos de mensajes repetidos por su identidad de origen y proyección. Si hay varias páginas vuelve a cotejar el cursor y la rama activa. |
| Contenido y autor | E305, `ui/src/lib/chat/message-visibility.ts` y `ui/src/lib/chat/sender-label.ts` | Excluye acuses internos de actividad, reparaciones sintéticas y entradas vacías. Compone texto visible y resúmenes de vistas admitidas. Indica remitente, rol y fecha disponibles. |
| Salida | E305, `ui/src/lib/download.ts` | Si queda contenido, prepara un archivo Markdown y pide al navegador la descarga. Esa solicitud por sí sola no demuestra que los bytes se hayan guardado. |

### Límites y trazabilidad

La referencia fundamenta leer el chat completo bajo su permiso y rechazar
una mezcla de revisiones. La validación de referencias a adjuntos y de la
ruta de escritura procede del criterio de aceptación de Jarvis. El análisis
no asegura que OpenClaw incruste archivos ni que valide su persistencia.

REA analizó los ocho archivos, 24.087 bytes en total, sin errores de
parseo. El grafo semántico conserva 565 incógnitas sobre llamadas, datos,
objetos y promesas. Quedaron fuera las dependencias restantes, el servidor
y la ejecución de OpenClaw. El registro del lote conserva rutas, tamaños,
identidades Git, SHA-256 e identificadores de nodo por fuente.

| Registro | Identificador |
| --- | --- |
| SHA-256 de la partición | `92c2720840fa6cf364c7d57c0fe0b9d334edf3ca77b9df6d9094e39bf08949e1` |
| Análisis REA | `ev_43d899c9b68cdd23899ba464a8089d55ef942c9ec876c526acd07116c33340e3` |
| Resumen REA | `ev_e4d04496e68eeeaa627267033ebb8c827ac61b6789549213815e743a8ddc9673` |

## Guardar una conversación en Jarvis

En el panel principal elige un chat persistente que tenga mensajes y haya
terminado su turno. Abre **Conversación → Exportar conversación en Markdown…**
o la misma acción en **Gestionar**. Escribe un nombre nuevo con extensión
`.md` y pulsa **Revisar exportación…**. Comprueba el título, la carpeta, el
nombre, la revisión, los recuentos, el tamaño y la huella antes de elegir
**Guardar Markdown** o **Descartar**. La revisión caduca a los dos minutos.

El documento UTF-8 conserva mensajes de usuario y asistente por orden, con
autor y hora UTC. Jarvis presenta el texto como bloques literales para que
las instrucciones, las imágenes remotas y el HTML queden inactivos. Cada
adjunto del turno tiene un enlace interno a su ficha con nombre, tipo, bytes,
ID y SHA-256. La ficha permite cotejar el original en su sesión. El documento
no incorpora el cuerpo del adjunto ni concede acceso a él.

El archivo es texto legible para quien tenga acceso a la copia. Se excluyen
los borradores, mensajes internos, credenciales del servicio y recibos de
herramientas. Se ocultan patrones conocidos de credenciales en el texto.
Revisa posibles datos privados escritos libremente antes de compartirlo.
Retirar un permiso después del guardado no borra las copias ya entregadas.

## Permiso y recibo

- `sessions.export.review` exige cliente local firmado con alcance de dueño
  y titularidad de la sesión. Ser miembro con lectura o colaboración no
  concede permiso. En chats anteriores a la coordinación solo el dueño
  principal puede establecer el vínculo inicial. El modelo carece de una
  herramienta para autorizar o ejecutar esta operación.
- La lectura usa páginas ordenadas dentro de una instantánea SQLite. Se
  contrasta cada referencia con el catálogo y los bytes en la carpeta
  de esa sesión. Los mensajes iguales conservan su multiplicidad. Una
  referencia retirada, inválida o de otro ámbito impide guardar el documento.
- `sessions.export.decide` consume una revisión concreta una sola vez.
  Conserva en memoria los identificadores, el destino y las huellas, sin
  guardar la transcripción en el ticket. La autorización común vincula perfil,
  cliente, sesión, agente, rama, carpeta, revisión y contenido. Se reconstruye
  el documento al aprobar y se rechazan diferencias aunque se vuelva a la
  misma ruta. Los chats temporales quedan fuera de la exportación a disco.
- La carpeta es la raíz de trabajo autorizada del chat. Se admite un solo
  nombre visible de hasta 180 bytes. Se reservan `AGENTS.md`, `CLAUDE.md` y
  `SKILL.md`. Jarvis comprueba la carpeta por descriptor, crea una copia
  privada con modo 0600, vuelve a validar los adjuntos al terminar la escritura
  y publica por enlace exclusivo. Relee y valida los
  bytes, la identidad y la huella. Un archivo o enlace previo se conserva.
- El recibo devuelve estado, ID de operación, nombre, carpeta, SHA-256, bytes
  y recuentos de mensajes y adjuntos. `denied` descarta la exportación.
  `exported` confirma la comprobación del archivo. Con `uncertain` se debe
  comprobar manualmente el destino antes de otro intento. No hay reintento
  automático ante respuesta perdida o persistencia incierta.

Los límites son 8 MiB de Markdown, 10 000 mensajes, 1 000 turnos, 48 MiB
de texto de entrada, 48 MiB de recibos y selecciones y 32 MiB de adjuntos
distintos. Superarlos aborta el documento entero. El alcance es una sesión
individual. El respaldo de un perfil y el archivo de reuniones son operaciones
independientes.

## Validación

[CI remota del código `ddc708de`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52169628370) · 27 de diciembre de 2026 UTC.
El servicio, la firma IPC, SQLite, la carpeta, los controles nativos y los
archivos son reales. Los mensajes, las identidades y los adjuntos son datos
de prueba. El proveedor de conversación es sintético. La exportación no
invoca al modelo ni requiere conectar una cuenta.

| Entorno | Resultado |
| --- | --- |
| [Ubuntu](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52169628370/job/161321573311) | 5705 pruebas Python aprobadas, 48 omitidas y 11 del relay aprobadas. |
| [macOS Apple Silicon](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52169628370/job/161321573068) | 1053 pruebas Swift sin fallos, 5752 Python aprobadas y una omitida. Pasó el paquete autocontenido. |
| Ambos | Ruff, pureza de la base, wheel, sdist e instalación aislada sin red aprobados. |

Se añadieron 38 casos Python y cuatro Swift. La [lectura de datos](../../tests/test_conversation_markdown.py)
cubre paginación, duplicados, orden, marcas de tiempo, ramas sin autoridad
heredada, patrones de credenciales, límites, retirada y alteración de adjuntos.
Los [casos del servicio](../../tests/test_conversation_export.py) comprueban
un archivo de 54 mensajes de más de 64 KiB y una conversación con cuatro
mensajes y un adjunto enviado, excluyendo otro chat y un adjunto en borrador.
Se contrastan el contenido, los enlaces, el modo 0600, los bytes y el SHA-256
del recibo. La prueba de retirada durante la escritura impide publicar
incluso tras haber preparado el archivo temporal.

La [prueba en la ventana de macOS](../../native/JarvisDesktop/Tests/AppLayoutTests/ConversationExportTests.swift)
pulsó **Descartar** y **Guardar Markdown** en revisiones independientes y
cotejó el archivo con el chat A, excluyendo el chat B y el borrador. Los
demás casos cubren caducidad, cambio de sesión, nombres inválidos y respuesta
perdida. No se usaron el perfil personal ni la instalación habitual.

### Correcciones durante la validación

- El [primer diagnóstico de Ubuntu](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52165204855)
  detectó que revisar invalidaba el propio permiso al incrementar la generación
  del perfil. La revisión y el descarte conservan la generación y exigen
  titularidad. Solo la publicación entra como escritura. El caso de retirada
  de permiso al paginar usa el error real de identidad que emite el servicio.
- En [macOS](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52166234971)
  la búsqueda por etiquetas no localizó los dos controles de decisión.
  Se añadieron botones AppKit con identificadores estables. Las pruebas pulsan
  los controles visibles y habilitados de la ventana de prueba.

**Alcance cerrado de A-15.** El recorrido individual cumple el criterio
de la matriz. No se acreditan con este ensayo el archivo de reuniones,
la cualificación global de la fase A ni una instalación en el Mac del dueño.
