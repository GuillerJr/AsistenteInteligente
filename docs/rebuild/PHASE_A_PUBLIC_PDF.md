# PDF desde una URL pública

El punto 13 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md) añade
una entrada de descarga `pdf` al flujo de adjuntos de Jarvis. La descarga
y la inspección del documento se revisan por separado.

## Contratos observados con REA

Los lotes OC-38S y OC-38T examinan selecciones inertes extraídas de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo se contrastó con
su objeto Git. El registro conserva el SHA-256 de la selección, las huellas
de los archivos y los Evidence IDs. El análisis es estático y sus resultados
se limitan a las fuentes seleccionadas. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-38S | Seis fuentes de adquisición de medios, redirecciones, resolución DNS fijada, límites de cuerpo y plazos de lectura. Cero fallos de análisis y 2.377 incógnitas semánticas. | `ev_f45234ff02036fea588d85b5f4dcda914f52058c3ddf567a7aaa06d8a8970da5` |
| OC-38T | Cinco fuentes de admisión PDF, selección de páginas, extracción de texto e imágenes y despacho de PDF nativo según el proveedor. Cero fallos de análisis y 1.183 incógnitas semánticas. | `ev_811120febbfcbd61703e6a508f2b1e2f249c040448bf62b732ebbe44a2d96e99` |

OpenClaw clasifica cada referencia y aplica límites de número de documentos,
bytes y páginas. Pasa la cancelación de la ejecución a la descarga remota
y exige que la detección de medios devuelva PDF. El lector acota tanto el
tamaño declarado como el cuerpo recibido. La capa de red vuelve a evaluar
la política de destino al resolver cada salto y fija las direcciones admitidas.
[Entrada PDF](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/pdf-tool.ts#L208) ·
[Lectura acotada](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/media/fetch.ts#L661) ·
[Política por salto](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/infra/net/fetch-guard.ts#L482) ·
[Resolución fijada](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/infra/net/ssrf.ts#L560)

La rama de extracción prepara texto marcado como contenido externo y puede
incluir imágenes de páginas. La rama que envía el PDF completo a Anthropic o
Google tiene su propio contrato. El seguimiento anterior registra los
límites de extracción y renderizado.
[Contexto extraído](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/pdf-tool.helpers.ts#L104) ·
[Selección del proveedor](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/pdf-tool.ts#L434) ·
[Seguimiento del motor PDF](REA_OC26_PDF_ENGINE_FOLLOWUP.md)

## Recorrido en Jarvis

1. El dueño revisa la URL exacta en la conversación de origen. Jarvis admite
   una URL HTTPS pública canónica, sin credenciales, consulta ni fragmento.
   Cada descarga exige una aprobación nueva. La conexión comprueba las
   respuestas DNS y valida TLS para el nombre aprobado usando una dirección
   fijada. Una redirección requiere proponer y revisar otro destino.
2. Jarvis acota la descarga a 16 MiB, exige una respuesta completa de tipo
   PDF sin compresión HTTP y comprueba la cabecera y el final del formato.
   Guarda los bytes como adjunto inmutable del chat de origen y conserva la
   procedencia mediante la URL aprobada y el SHA-256. En un chat temporal
   el adjunto reside en memoria.
3. La inspección solicita otra aprobación para el adjunto exacto. El flujo de
   `media_inspect` extrae texto embebido o prepara vistas de páginas acotadas
   con PDFKit. La lectura de esas vistas por Codex usa el proveedor ya elegido
   en Jarvis. La URL, el texto y las imágenes del documento se tratan como
   datos externos sin verificar.

La cobertura incluye destinos sintéticos y un PDF público con Codex real.
La lectura nativa de PDFs por otros proveedores sigue abierta en A-56 y A-58.
El caso previo de dos páginas raster con Codex real conserva el alcance de
adjuntos locales.
[Caso nativo Y](PHASE_A_MEDIA_VISUAL.md#caso-nativo-y) ·
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)

## Verificación con un PDF público y Codex real

El 16 de noviembre de 2026 se abrió un chat nuevo en un perfil aislado
de QA con su conexión oficial de Codex con ChatGPT. Se usó el núcleo
equivalente a `d544e9b6` y el bundle `ed00cad2`. Las rutas nativas de PDF,
medios y acceso coinciden con las del árbol verificado. Los cambios en las
vistas compartidas de aprobaciones y recibos corresponden al buscador.
[Compilación del bundle](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43244929459)

1. Una descarga independiente por HTTPS obtuvo 13.264 bytes de W3C en
   una respuesta `200` sin redirección. `pypdf` en modo estricto confirmó
   una página con el texto «Dummy PDF file». El SHA-256 fue
   `3df79d34abbca99308e79cb94461c1893582604d68329a41fd4bec1885e6adb4`.
   [PDF de W3C](https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf)
2. Codex propuso `pdf` con la URL exacta. Tras pulsar «Descargar PDF»,
   el dueño obtuvo un adjunto con la URL, el tamaño y el SHA-256 esperados.
   La lectura por IPC firmado coincidió byte a byte con la copia de W3C.
   El recibo conservó `external_untrusted` e `inspection_required`. El
   primer turno no entregó imágenes a Codex y otro chat quedó sin acceso
   al adjunto.
3. La primera propuesta de inspección cambió un carácter de la huella.
   Se canceló antes de aprobar. El cierre se confirmó sin recibo de
   herramienta. La propuesta corregida ligó el mismo adjunto y SHA-256
   a `page_start: 1` y `page_count: 1`. El dueño pulsó «Permitir esta
   operación» en esa segunda tarjeta de aprobación.
4. El trabajador nativo inspeccionó la página 1. Codex confirmó la entrega
   visual del recibo exacto y respondió con «Dummy PDF file» y `page:1`.
   El texto coincidió con la lectura independiente y la cita con la página
   solicitada. Los dos turnos completaron con un efecto conocido, limpieza
   confirmada. Cada operación quedó ligada a su propia huella de aprobación.

Las huellas de salida de los recibos fueron
`fc710cff2713a6255bf43f97a092271d79425b678d0a2164857dc3fa3ef8da8f`
para descarga y
`7730cd4f2d1e521a177555276270ff6c6672c233983ae8f28f8c5885e18d0b57`
para inspección. El supervisor confirmó la salida normal, el cierre del
socket y la liberación del bloqueo del perfil. El volumen de QA se
desmontó con un pico de 263.196.672 bytes.
