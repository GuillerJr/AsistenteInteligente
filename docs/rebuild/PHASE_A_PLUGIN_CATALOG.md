# Catálogo remoto y ciclo de extensiones

El punto 14 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md) amplía
el panel de extensiones de Jarvis con un catálogo remoto elegido por el dueño.
Consultar el catálogo, descargar un paquete y aplicarlo son operaciones con
revisiones separadas.

## Contratos observados con REA

Los lotes OC-38U y OC-38V examinan selecciones inertes extraídas de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo se contrastó con su
objeto Git. El registro conserva los Evidence IDs y las huellas de las
selecciones y sus archivos. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-38U | Seis fuentes de catálogo, detalle de versión, lectura acotada, confianza y carga de marketplaces. Cero fallos de análisis y 2.285 incógnitas semánticas. | `ev_b1d5f4c4708b1405cada5e9c0fdfddc335ff03eca198b8ddb70a82b2d5db6b6d` |
| OC-38V | Seis fuentes de consultas del gateway, autorización de mutaciones, instalación, transacción, configuración y retirada. Cero fallos de análisis y 1.733 incógnitas semánticas. | `ev_e87ca219718aab22746caa97e3460dedeffc919536e780d722f0af6f828ee6ea` |

OpenClaw combina las entradas de ClawHub con el inventario local. Si la
consulta remota falla, conserva el inventario y devuelve el error por separado.
El catálogo distingue búsqueda, navegación por cursor, categorías y detalle de
una versión exacta. El cliente acota bytes y plazos. El detalle de versión
separa los metadatos de la disponibilidad y la integridad del archivo.
[Navegación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/plugins.ts#L269) ·
[Lectura acotada](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/infra/clawhub-client.ts#L357) ·
[Identidad de versión](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/infra/clawhub-plugin-release.ts#L23)

Antes de aplicar cambios, el gateway vuelve a comprobar la autoridad del
solicitante y la cancelación. La instalación puede vincular el ID esperado y
la integridad a una fuente concreta. La transacción difiere la publicación y
resuelve la limpieza o reversión según el estado alcanzado. La retirada parte
de un inventario actualizado, determina qué componentes pertenecen al paquete
y distingue las extensiones incorporadas, que se desactivan.
[Autoridad de mutación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/plugins-mutations.ts#L43) ·
[Instalación gestionada](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/plugins/management-install.ts#L347) ·
[Transacción](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/plugins/install-transaction.ts#L79) ·
[Plan de retirada](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/plugins/management-uninstall.ts#L118)

El análisis es estático. Los imports que quedaron fuera de ambas selecciones,
la disponibilidad de catálogos y los efectos del runtime siguen abiertos.

## Recorrido en Jarvis

1. El dueño indica la URL HTTPS pública y el SHA-256 esperado del catálogo
   `jarvis-extension-catalog/1`. Revisa el destino antes de la descarga. Jarvis
   valida la respuesta dentro de límites de tiempo y tamaño y verifica la
   huella antes de aceptar las entradas.
2. El dueño elige una versión y revisa una segunda descarga, con URL del
   mismo origen y SHA-256 del paquete. El ZIP o TAR contiene datos declarativos.
   Se comprueba el paquete antes de preparar la revisión de instalación o
   actualización. Los metadatos del catálogo se tratan como datos externos.
3. La instalación, configuración y retirada pasan por el flujo de revisión
   de extensiones. La configuración abarca las clases de contribución
   admitidas por Jarvis, incluidas habilidades, prompts, hooks declarativos y
   descriptores MCP. Un descriptor HTTP o SSE se mantiene inerte hasta su
   revisión MCP independiente. Los paquetes remotos con servidores stdio
   quedan fuera del formato admitido.

La retirada afecta al registro y las contribuciones de la extensión. Un
servidor MCP que el dueño configuró con una revisión independiente tiene su
propio control de revocación.

El catálogo admite hasta 32 versiones. Cada entrada identifica el ID y la
versión del manifiesto `jarvis-extension.json` incluido en el paquete. El
ejemplo usa una huella ficticia que se debe sustituir por la del ZIP real.
El JSON admite 128 KiB y el archivo admite 4 MiB. Cada revisión de red
autoriza un solo GET, con un plazo de 20 segundos. Se rechazan redirecciones,
consultas, credenciales y direcciones no públicas. La consulta del catálogo
exige `application/json` y la descarga admite `application/zip`,
`application/x-tar` y `application/octet-stream`.
Jarvis inspecciona el archivo en memoria. Para TAR remoto admite entradas
regulares y rechaza las cabeceras extendidas antes de interpretarlas.

```json
{
  "format": "jarvis-extension-catalog/1",
  "releases": [
    {
      "package_id": "ejemplo.guias",
      "version": "1.2.0",
      "archive_url": "https://example.com/jarvis/guias-1.2.0.zip",
      "archive_sha256": "0000000000000000000000000000000000000000000000000000000000000000"
    }
  ]
}
```

En este ejemplo, el JSON se serviría desde `https://example.com/jarvis/catalogo.json`
con `Content-Type: application/json`. El SHA-256 introducido al consultar el
catálogo se calcula sobre los bytes completos de ese JSON. Los paquetes
conservan el formato `jarvis-extension/1` y el ciclo de activación de Jarvis.
[Formato y ciclo de extensiones](PHASE_A_MCP_EXTENSIONS.md)

El incremento se comprueba con perfiles y transportes sintéticos. El catálogo
requiere una URL y huella elegidas por el dueño. Quedan abiertos el recorrido
con un catálogo público real y la equivalencia amplia de A-42 y A-43. Los
paquetes ejecutables de terceros, ClawHub y npm quedan fuera de este recorrido.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
