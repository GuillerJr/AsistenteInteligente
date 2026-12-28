# A-11 · Herramientas disponibles en cada turno

28 de diciembre de 2026 UTC · [Matriz](OPENCLAW_BASELINE_PARITY.md#a-11-a-a-20) · [Continuidad](PHASE_A_BACKLOG.md#punto-de-reanudación)

El inventario de administración puede contener herramientas que el modelo
no puede usar. El criterio de A-11 exige seguir la misma herramienta desde
la búsqueda hasta la retirada en una sola conversación. La prueba comprueba
la propuesta, el recibo y el efecto por separado.

## Referencia de OpenClaw con REA

El lote OC-48 del [registro REA](REA_COVERAGE.json) abarca 12 archivos TypeScript
de `1e3ff306abaff29f03e7668d53b01c07f10294ac`. Se procesaron 111.979 bytes
y 14.386 nodos de sintaxis, con 346 hallazgos y cero errores de análisis.
Quedan 3.073 incógnitas semánticas. Es una lectura estática del código
fijado. No se ejecutó OpenClaw. Diez rutas son nuevas en el recuento acumulado.

| Referencia en `src/agents/` | Comprobación en Jarvis |
| --- | --- |
| `tool-search-directory.ts` líneas 204–205 y `tool-search-runtime.ts` líneas 295–310 | Buscar devuelve una firma compacta. Describir por ID permite comprobar el esquema y la confirmación exigida. |
| `tool-search-catalog.ts` líneas 383–450 | Cada ejecución acota la oferta. Retirar un servidor debe invalidar la disponibilidad sin perder la conversación. |
| `tool-search-runtime.ts` líneas 76–102 y `tool-search-runtime.refusal.test.ts` desde la línea 128 | Un nombre antiguo o una propuesta rechazada no deben ocasionar un despacho. Jarvis conserva sus propios códigos de error. |

## Visibilidad y autorización

En [el registro](../../src/jarvis_core/mcp_registry.py) y [el catálogo MCP](../../src/jarvis_core/mcp_product.py)
había dos interpretaciones de `_meta.ui.visibility`. Un texto como `"model"`
podía exponer una herramienta al modelo aunque el catálogo descartara
esa declaración. Un valor nulo o un elemento compuesto podían interrumpir
la consulta. Ahora ambos usan [McpTool.visibility](../../src/jarvis_core/mcp.py).
Si se omite la visibilidad, se mantienen los dos destinatarios predeterminados.
Una lista vacía o una declaración inválida no concede acceso a ninguno.

[El servicio](../../src/jarvis_core/service.py) filtra la oferta antes de
iniciar el turno. [La búsqueda y la descripción](../../src/jarvis_core/tool_discovery.py)
vuelven a contrastar la oferta de ese turno y el catálogo vigente.
[El ejecutor](../../src/jarvis_core/runtime.py) comprueba la propuesta por
nombre antes de pedir autorización. Conservar un ID en el historial no
otorga un permiso. Al cambiar la oferta puede cambiar el hilo de Codex.
El identificador de sesión de Jarvis determina la continuidad del chat.

## Pruebas de regresión

- [Desconexión y retirada](../../tests/test_tool_discovery_service.py).
  El proveedor sintético busca por descripción, usa el ID devuelto,
  compara el esquema con la oferta y solicita una escritura. La prueba
  verifica la operación, el tamaño y el SHA-256 de la respuesta completa
  frente al recibo persistido. Rechaza reutilizar la aprobación e intenta
  invocar el nombre antiguo directamente. Debe obtener `tool_not_offered`
  sin otra aprobación, llamada ni escritura.
- [Servidor con visibilidad mixta](../../tests/test_service_mcp.py).
  El cliente autorizado conoce todos los IDs. El modelo solo recibe la
  herramienta predeterminada y la destinada al modelo. Se comprueban el
  catálogo MCP, la búsqueda, la descripción y el intento directo para una
  herramienta exclusiva de la app y cinco declaraciones inválidas.
- Se mantienen los casos de [ofertas de padre e hijo](../../tests/test_delegation.py),
  [petición fuera de la oferta de Codex](../../tests/test_codex_tools.py)
  y [cambio de catálogo durante una aprobación](../../tests/test_service_mcp.py).
  Las [contribuciones desactivadas](../../tests/test_mcp_product.py)
  pierden su vía de revisión y sus hooks. Un [servidor instalado de forma independiente](PHASE_A_PLUGIN_CATALOG.md)
  conserva su propio control de desconexión y retirada.
