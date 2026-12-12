# Síntesis de voz local y entrega del archivo

El punto 24 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
cubre la síntesis solicitada desde el chat y la entrega del archivo
resultante. La lectura en voz alta, la conversación por voz y los envíos
a canales tienen recorridos separados.

## Evidencia estática de OpenClaw

REA examinó dos selecciones de objetos de Git de la revisión
`1e3ff306abaff29f03e7668d53b01c07f10294ac`, árbol
`197c70097790e30087bbef323b0f2cc5148ab9b7`. El registro conserva
los blobs y huellas, los Evidence IDs y las vistas de fuentes
consultadas. Quedan abiertos los imports fuera de la selección y la
comprobación de la referencia en ejecución. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-39O | Siete fuentes TS, 55.758 bytes, cero fallos de análisis y 1.270 incógnitas semánticas. Herramienta, selección del formato, síntesis y custodia de medios. | `ev_94c5b2a146df1679342fe763c084f58f9e23cfe9654d816010a4faf499048522` |
| OC-39P | Seis fuentes TS, 94.124 bytes, cero fallos de análisis y 1.936 incógnitas semánticas. Procedencia, intento exacto y preparación de entrega. | `ev_8924bc48eecf675f1b3be45c2a610e3fffa9c2ea591dd123eab84947ba37d4e7` |

La herramienta recibe texto y admite una pista de canal y un plazo de
proveedor. Su resultado separa la transcripción del archivo persistido.
Neutraliza las marcas de control presentes en la transcripción antes de
devolverla como texto. El resultado incluye metadatos del medio y una
marca interna que el host puede vincular al intento exacto.
[Contrato de la herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/tts-tool.ts#L9-L84)

La síntesis resuelve si corresponde un archivo de audio o una nota de
voz según las capacidades del canal. Cuando procede, intenta transcodificar
el resultado a un formato preferido. Verifica la compatibilidad para
marcar la entrega como voz y delega el guardado a un almacén de medios
con límite de bytes. El error de persistencia vuelve como fallo de
síntesis con metadatos diagnósticos.
[Selección de formato y persistencia](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/tts/tts-synthesis.ts#L23-L166) ·
[Adaptador de medios](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/tts/tts-audio-store.ts#L1-L23)

La preparación de entrega comprueba la procedencia contra la identidad
del intento y el conjunto de archivos elegibles. Filtra los medios ya
enviados por una herramienta de mensajes y puede preparar los archivos
atestados como un elemento separado del texto privado. Estos contratos
estáticos describen la síntesis, la custodia y la preparación del adjunto.
La escucha y la recepción efectiva en un canal requieren otras evidencias.
[Atestación interna](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/tts-tool-result-provenance.ts#L15-L85) ·
[Filtro de entregas anteriores](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/embedded-agent-runner/run/attempt-result.ts#L268-L279) ·
[Composición de medios](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/embedded-agent-runner/run/tool-media-payloads.ts#L64-L155)

## Contrato local de Jarvis

`tts` recibe `text` y, opcionalmente, `locale`. El texto admite hasta
1.200 bytes UTF-8. El locale predeterminado es `es-ES` y debe corresponder
a una voz Apple instalada y disponible que no sea una voz personal.
La herramienta se limita al chat privado y persistente del dueño
firmado y al trabajador nativo admitido para esa ejecución. Cada
llamada requiere revisar el texto y el locale exactos.

El motor nativo genera en memoria un WAV PCM16 mono de hasta 2 MiB
y 45 segundos. AVFoundation entrega los búferes y el adaptador exige
un identificador de voz disponible en el dispositivo. El trabajador
entrega bloques de 64 KiB ligados a la misma operación, con un último
bloque más corto si hace falta, y confirma su tamaño y huella. El núcleo verifica
el formato y publica un adjunto del chat con origen `local_tts` y el
identificador de la operación. El archivo usa los límites y el ciclo
de vida del almacén local de adjuntos. El recibo permite distinguir el
guardado confirmado de una publicación con acuse incierto.
[Búferes de síntesis de AVFoundation](https://developer.apple.com/documentation/avfaudio/avspeechsynthesizer/write%28_%3Atobuffercallback%3A%29) ·
[Selección de voz por identificador](https://developer.apple.com/documentation/avfaudio/avspeechsynthesisvoice/init%28identifier%3A%29)

La aplicación presenta el archivo en la conversación para escucharlo o
guardarlo mediante una elección explícita. La generación sólo produce
ese adjunto. La reproducción y el envío son operaciones separadas.
La cancelación o revocación previa a la publicación detiene el trabajo.
Un resultado incierto queda registrado sin repetición automática.

## Enviar el WAV del chat a Telegram (A-55 y A-49)

El recorrido une la procedencia observada en OC-39O y OC-39P con
[las rutas y acciones del bot de OC-38M y OC-38N](PHASE_A_TELEGRAM_VOICE_MEDIA.md#acciones-y-destinos-de-message).
En el chat privado y persistente del dueño, una petición como «Genera
un WAV con esta frase y envíalo al tema de pruebas de Telegram» requiere
dos decisiones independientes.

1. El dueño aprueba `tts`. El resultado identifica un archivo local
   verificado con `attachment_id` y `sha256`.
2. `message_targets` localiza una ruta activa con `attachments=true`.
   `message` acepta `action=send_tts`, la referencia `destination_ref`
   y los dos valores exactos del recibo. La segunda tarjeta presenta
   bot, chat, tema, nombre, tamaño y huella. Rechazarla conserva el WAV
   local y permite solicitar otro envío. Ningún permiso recordado
   sustituye esa decisión.

Puede ser el mismo turno o uno posterior del mismo chat. Jarvis exige
el recibo íntegro de la operación de síntesis y un adjunto vigente con
origen `local_tts`. Al enviar revalida la autorización, la ruta, el
manifiesto, el formato PCM y los bytes. El transporte usa `sendDocument`
para conservar el WAV. Las notas de voz Ogg/Opus tienen otro recorrido.

Antes de escribir al transporte, una transacción SQLite reserva el envío
una vez por adjunto, bot, chat y tema. La reserva persiste al reactivar el
canal y también se comprueba si el modelo usa `send_attachment` para el
mismo WAV. Un fallo tras la reserva puede dejarlo bloqueado aun sin
confirmación de entrega. Un efecto incierto pausa el canal y requiere
comprobar el destino. El acuse de Telegram acredita lo que informó su API.
El recibo conserva la referencia al turno de síntesis y la huella sin
incluir el audio.

`tests/test_telegram_speech_delivery.py` cubre dos aprobaciones, envío
multipart con bytes idénticos, rechazo, aislamiento, origen alterado y
pérdida del acuse con reactivación. `CapabilityModelsTests` revisa la
tarjeta nativa. La entrega de este recorrido con bot real sigue pendiente.

## Cualificación del WAV con Codex real

Se abrió una copia de Jarvis en un perfil privado nuevo de macOS
27.2 arm64. El binario nativo de `354cf272` procede del artefacto
de desarrollo `13866606747` y se verificaron la firma y las huellas
antes de lanzarlo. Las fuentes de producto y el lock coinciden con
`578398e8`, que añade las pruebas de este recorrido. El dueño inició
sesión en OpenAI y Jarvis mostró «Codex con ChatGPT conectado».
[CI del binario](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43041856207)

| Paso | Resultado |
| --- | --- |
| Generar desde el chat | Codex solicitó `tts` una vez para «Jarvis confirma la prueba de voz. El marcador es topacio cuarenta y dos.» en `es-ES`. La tarjeta mostró el texto exacto y la aprobación quedó registrada. |
| Abrir | «Vista previa» abrió el adjunto original `voz-acc5a3e6a4f4.wav` en el reproductor local y mostró 176.050 bytes y su huella. |
| Guardar | «Guardar WAV…» creó una copia nueva. El manifiesto y el recibo señalan el mismo adjunto. El archivo guardado coincide byte por byte con el original y tiene SHA-256 `99504f1449bfaf1a970281fc39a41671e591efb99ecfa1c6f190c72a22483149`. |
| Escuchar | El reproductor de Jarvis recorrió los 3,991 s del original por la salida predeterminada de macOS. El dueño reprodujo el adjunto y confirmó que oyó la frase completa con «topacio cuarenta y dos». El WAV decodificado contiene 88.003 muestras PCM16 mono a 22.050 Hz. |

El turno `2326add9cd18468991459f0941c39878` terminó con un único
recibo `tts` verificado y con efecto conocido. Su ID de operación
`acc5a3e6a4f44648abaf6ad9d929b96a` coincide con el ID del adjunto.
La app cerró normalmente, el bloqueo del perfil quedó libre y se
desmontó la cuota APFS privada. El supervisor registró cinco procesos
propios observados y 211.406.848 bytes de pico en la cuota.

La selección focal de Python aprobó 22 casos en 5,24 s, con un
pico de 3.878.912 bytes y limpieza confirmada. El caso nuevo recupera
el WAV exacto de dos bloques al reabrir, con el recibo y el manifiesto
originales. La prueba Swift genera audio con una voz Apple instalada,
abre el adjunto con AVFoundation y guarda una copia idéntica. Pasó
en 2,949 s dentro de los 879 casos Swift sin fallos. Ubuntu aprobó
5.039 pruebas Python con 48 omitidas y macOS aprobó 5.086 con una
omitida. Pasaron el bundle autocontenido y la instalación aislada
de wheel y sdist.
[CI de las pruebas](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43050252667)

Esta comprobación real cubrió la generación y la escucha locales.
Quedan abiertos los motores remotos y la cualificación de las demás
capacidades de A-55 y A-58.
