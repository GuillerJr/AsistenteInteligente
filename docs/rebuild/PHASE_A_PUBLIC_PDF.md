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

La cobertura del incremento usa perfiles sintéticos y destinos de prueba.
El flujo remoto con un PDF público real y la lectura nativa de PDFs por otros
proveedores siguen abiertos en A-56 y A-58. El caso previo de dos páginas
raster con Codex real conserva el alcance de adjuntos locales.
[Caso nativo Y](PHASE_A_MEDIA_VISUAL.md#caso-nativo-y) ·
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
