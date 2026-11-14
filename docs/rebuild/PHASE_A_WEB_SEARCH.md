# Búsqueda web con fuentes estructuradas

El punto 25 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
cubre la búsqueda en un proveedor explícito y la devolución de títulos,
enlaces y extractos. La apertura e inspección de una fuente usa el
recorrido independiente de `web_fetch`.

## Evidencia estática de OpenClaw

REA analizó dos selecciones de objetos de Git de la revisión
`1e3ff306abaff29f03e7668d53b01c07f10294ac`, árbol
`197c70097790e30087bbef323b0f2cc5148ab9b7`. El registro conserva las
huellas, los blobs y los identificadores de las vistas consultadas.
Quedan abiertos los imports fuera de la selección, otros proveedores y
la comprobación de OpenClaw en ejecución. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-39Q | Seis fuentes TS, 33.494 bytes, cero fallos de análisis y 581 incógnitas semánticas. Selección, titular de la credencial y despacho. | `ev_27710e88971b1b114e55591978fb50e428f865af1d1587671c65e294c638eb31` |
| OC-39R | Seis fuentes TS, 50.127 bytes, cero fallos de análisis y 1.127 incógnitas semánticas. Adaptador Tavily y normalización de resultados y citas. | `ev_5f6933d3105db7f65f6bb050f83895211cdabab5b0cd183c7d038ffe50ec9c69` |

La herramienta genérica obtiene la configuración y los metadatos vigentes
del runtime, comprueba el titular de la credencial y propaga la señal de
cancelación. El runtime verifica la autoridad antes y después del despacho.
La selección explícita impide recurrir a otro proveedor. La selección
automática puede continuar con otra alternativa configurada según el fallo.
[Herramienta genérica](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/web-search.ts#L77-L152) ·
[Selección y despacho](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/web-search/runtime.ts#L524-L611)

El normalizador distingue resultados estructurados, respuestas con citas,
errores y respuestas sin un formato reconocido. Valida la forma de los
enlaces HTTP(S), limita el contenido y vuelve a marcar la prosa externa.
El adaptador Tavily registra su propia credencial, usa `POST /search` y
proyecta los resultados a campos acotados. La fuente muestra cómo separa
los datos del proveedor de la consulta original y de la autoridad del host.
[Normalizador de resultados y citas](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/web-search-output.ts#L115-L326) ·
[Registro de Tavily](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/extensions/tavily/src/tavily-search-provider.ts#L27-L68) ·
[Transporte y proyección](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/extensions/tavily/src/tavily-client.ts#L179-L280)

## Contrato local de Jarvis

Jarvis usa Parallel Search sin clave ni cuenta. El destino fijo es
`https://mcp.parallel.ai/mcp`. El adaptador usa el transporte MCP HTTP/SSE
del núcleo y llama únicamente a `web_search` con su protocolo compatible.
OpenClaw también ofrece Parallel como proveedor sin clave. Jarvis
implementa su propio adaptador y sus propias aprobaciones.
[Contrato de Parallel](https://docs.parallel.ai/integrations/mcp/quickstart) ·
[Referencia de OpenClaw](https://docs.openclaw.ai/tools/parallel-search)

`web_search` se ofrece en chats persistentes y privados de su dueño.
La tarjeta muestra el texto exacto de hasta 400 bytes UTF-8, el destino
y el límite de fuentes, entre 1 y 8 con valor predeterminado de 5. Cada
consulta exige una aprobación nueva. Jarvis envía el texto aprobado como
objetivo y hasta sus primeros 200 caracteres como consulta de palabras
clave. El límite se aplica en Jarvis. Se usan sesiones de transporte
independientes y efímeras. Las solicitudes no incluyen credenciales,
cookies, historial, archivos ni identificadores de chat o del modelo.

El recibo estructurado conserva el orden, posición, título, URL HTTPS
y extracto, con límite por campo. Se descartan filas inválidas y enlaces
duplicados. `external_unverified` identifica los datos del proveedor.
Abrir un enlace del recibo es un paso separado. `web_fetch` también puede
leer una URL exacta mediante su propia revisión. El transporte bloquea
redirecciones y limita concurrencia, tiempo y tamaño de respuesta. Tras un
envío incierto, el recibo conserva la incertidumbre y Jarvis no repite la
consulta. Parallel aplica su propia cuota al acceso sin clave.

Tavily se retiró como proveedor activo. Los recibos históricos siguen
siendo legibles y las referencias antiguas de la bóveda admiten revocación.

## Seguimiento del punto 25

La prueba del endpoint oficial confirmó la respuesta MCP anónima y los
resultados estructurados. Las pruebas del adaptador y del cliente firmado
cubren el destino, la ausencia de credenciales, la aprobación exacta, el
aislamiento de chats y la integridad del recibo. La prueba nativa con
Codex real queda registrada por separado cuando se completa.

## Evidencia anterior

La prueba de `bcbd286e` comprueba que un recibo firmado conserva las
ocho fuentes, el orden, las URL exactas y la huella de la respuesta
aunque su tamaño supere el de la vista previa. Los 33 casos focales
pasaron con un pico temporal de 3.698.688 bytes y limpieza confirmada.
[Prueba del recibo](../../tests/test_web_search_tools.py) ·
[CI del commit](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43054090375)

La primera ejecución aprobó 5.040 pruebas Python en Ubuntu, además de
la compilación de macOS y Swift. Un nuevo push a `main` canceló Python
en macOS. La prueba de búsqueda sigue íntegra en `20582123`, que
aprobó la CI completa. Ubuntu registró 5.040 pruebas Python aprobadas
y 48 omitidas. macOS registró 5.087 aprobadas y una omitida. Swift
ejecutó 879 casos sin fallos. También pasaron el bundle autocontenido
y la instalación aislada del paquete.
[CI aprobada](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43056526237)
