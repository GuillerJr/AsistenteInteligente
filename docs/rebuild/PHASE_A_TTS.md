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
ese adjunto. La reproducción, la captura de micrófono, las voces
remotas y la entrega a un canal quedan fuera de este contrato. La
cancelación o revocación previa a la publicación detiene el trabajo.
Un resultado incierto queda registrado sin repetición automática.
