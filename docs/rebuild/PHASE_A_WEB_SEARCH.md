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

Jarvis usa Tavily Search en modo `basic`. La API oficial devuelve resultados
estructurados y Tavily permite conservar en el dispositivo los metadatos y
extractos necesarios para el historial local. El dueño agrega y selecciona
la referencia en la bóveda con el adaptador Tavily y el destino fijo
`https://api.tavily.com/search`. La selección depende del cliente y de la
sesión desbloqueada de la bóveda.
[API de búsqueda](https://docs.tavily.com/documentation/api-reference/endpoint/search) ·
[Retención en el dispositivo](https://help.tavily.com/articles/1612400809-storing-caching-retaining-output)

`web_search` se ofrece en un chat persistente y privado de su dueño cuando
hay una referencia Tavily vigente para el cliente. Cada operación requiere
aprobar la consulta exacta, de hasta 400 bytes UTF-8, el límite de fuentes
entre 1 y 8 y el destino. El valor predeterminado es 5. El envío usa un solo
`POST` HTTPS al destino aprobado con la clave en el encabezado de autorización.
El cuerpo contiene la consulta, el límite y las opciones fijas del adaptador.
La clave se obtiene de la bóveda para el envío y el modelo sólo recibe la
proyección acotada de resultados. El historial, archivos y configuración
del perfil quedan fuera de la solicitud. La selección se comprueba de nuevo
antes del envío y mientras se recibe el resultado.

Los resultados conservan el orden del proveedor y entregan posición,
título, URL HTTPS y extracto. Se descartan filas inválidas y enlaces
duplicados. La salida se marca como `external_unverified` y las páginas
citadas se quedan como enlaces. Las respuestas generadas, el contenido
íntegro de la página, las imágenes y la elección automática de opciones
están desactivados. El transporte rechaza redirecciones y limita tiempo,
tamaño de respuesta y concurrencia. El vencimiento, el bloqueo o la
revocación detienen la operación. Si el envío pudo haber ocurrido y queda
sin confirmar, el recibo conserva esa incertidumbre y la herramienta
carece de reintentos y proveedores de respaldo.

## Seguimiento del punto 25

El dueño descartó usar Tavily para la prueba real y pidió una vía
sin clave. Jarvis reabrió el perfil aislado de macOS y confirmó la
conexión de Codex con ChatGPT. La búsqueda real de `web_search` y la
apertura de una fuente de su recibo siguen pendientes.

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

| Ruta sin clave adicional | Alcance |
| --- | --- |
| `browser_search` | En «Mac y navegador → Buscador elegido» se puede elegir DuckDuckGo, Bing o Google. Jarvis abre la consulta aprobada en una pestaña privada y devuelve una observación de navegador. |
| SearXNG | Una instancia de confianza con JSON habilitado puede devolver fuentes estructuradas para un futuro adaptador de `web_search`. La instancia recibe la consulta aprobada. [API oficial](https://docs.searxng.org/dev/search_api.html) |
| Búsqueda integrada de Codex | Usa la cuenta conectada si el modelo y las políticas de la cuenta la admiten. App Server informa acciones de búsqueda y la documentación vigente carece de un punto de aprobación previa por consulta. [Búsqueda de Codex](https://learn.chatgpt.com/docs/web-search) · [App Server](https://learn.chatgpt.com/docs/app-server#approvals) |

SearXNG documenta que muchas instancias públicas deshabilitan JSON.
Para una futura prueba de A-33, conviene usar una instancia cuyo
operador y configuración se conozcan. [Formatos de búsqueda](https://docs.searxng.org/dev/search_api.html#search-api)
