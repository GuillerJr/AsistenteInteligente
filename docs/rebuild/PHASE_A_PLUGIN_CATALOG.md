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

El incremento se comprobó también en la app de macOS con un catálogo HTTPS
de QA. Quedan abiertos el recorrido con un origen público elegido por el
dueño y la equivalencia amplia de A-42 y A-43, incluidos ClawHub, npm y los
paquetes ejecutables de terceros.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)

## Verificación nativa con catálogo de QA

El 17 de noviembre de 2026 se abrió un perfil nuevo en un volumen temporal
con el bundle `ed00cad2`. Los módulos nativos de plugins y gestión coinciden
con el árbol `b05040a0`. En la copia temporal del núcleo, dos adaptadores
dirigieron la resolución y la conexión del catálogo a un único servidor en
`127.0.0.1`. El cliente verificó el nombre del servidor y el certificado
contra una CA efímera del ensayo. Se conservaron el parser de producción,
las comprobaciones de origen, tamaño y SHA-256, las revisiones y el registro.
La resolución DNS y la cadena de certificados públicas quedan por verificar.
[Compilación del bundle](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43244929459)

El catálogo contenía sólo `jarvis.qa.lifecycle`, con dos ZIP de 861 bytes.
Cada ZIP declaraba un prompt de texto distinto. Se operó desde el panel
«Plugins de Jarvis». El servidor registró exactamente cuatro respuestas
`200` con TLS 1.3, en el orden catálogo, archivo 1.0.0, catálogo, archivo
2.0.0. La consulta, la descarga y el cambio del registro tuvieron revisiones
separadas. La segunda descarga dejó intacta la versión instalada hasta la
aprobación de actualización. El SHA-256 del catálogo fue
`64559863713764b3e330df8e4f690bf633c096ac8879fcce3baea6ffa2327134`.

| Operación | Resultado observado por IPC firmado | Revisión del registro |
| --- | --- | --- |
| Instalación | 1.0.0 deshabilitada, con procedencia y SHA-256 del ZIP y del recurso correctos. | 2 |
| Configuración | `prompts` se desactivó y el recurso conservó los bytes de 1.0.0. | 3 |
| Actualización | 2.0.0 entregó su recurso exacto, conservó 1.0.0 en el historial y mantuvo la configuración. | 4 |
| Reversión | 1.0.0 volvió a ser la versión actual, con el SHA-256 original y `prompts` desactivado. | 5 |
| Retirada | El registro quedó vacío. El historial y el recurso retirados dejaron de ser accesibles. | 6 |

Las lecturas con revisiones obsoletas se rechazaron tras configurar,
actualizar y revertir. Los cinco recibos nativos tuvieron huellas de
aprobación distintas y confirmaron el cierre, sin ejecutar código del
paquete ni conectar MCP. El cierre del socket de QA, la liberación del
bloqueo del perfil y la retirada del volumen temporal se confirmaron.
El pico fue de 228.593.664 bytes.
