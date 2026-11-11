# Almacén de secretos y referencias para adaptadores

El punto 17 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
añade un almacén cifrado por perfil. El dueño administra las credenciales
desde la app nativa y el modelo puede consultar sus referencias y
metadatos. Los adaptadores de GitHub y Telegram reciben un valor sólo
para la conexión que el dueño revisó.

## Contratos observados con REA

Los lotes OC-39A y OC-39B analizan fuentes inertes de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. Cada archivo se contrastó
con su objeto Git. Las huellas de las selecciones y sus Evidence IDs
quedaron en el registro. La observación es estática y se limita a los
archivos seleccionados. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-39A | Siete fuentes del campo seguro, referencias, escritura, metadatos, retiro y caducidad. Cero fallos de análisis y 1.556 incógnitas semánticas. | `ev_9b9b299a8a2cb46597e2b160623fb999c6ef57d962279f69c4676825f9405856` |
| OC-39B | Siete fuentes de resolución por origen, asignaciones de runtime, recarga y destino de salida. Cero fallos de análisis y 2.176 incógnitas semánticas. | `ev_dac4875e8966e0b09f3ed0593c9126b7f8a10d1c49f762b593024e4ea53fb4bb` |

La herramienta de referencia admite `request`, `list` y `delete`.
El campo seguro devuelve el marcador `stored` tras guardar una
credencial y la herramienta entrega un `SecretRef` con origen,
proveedor e identificador. El listado devuelve metadatos y política de
destinos para la categoría protegida. La categoría `env` tiene otro
contrato y puede mostrar su valor. [Herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/secrets-tool.ts#L176) ·
[Resultado del campo seguro](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/secrets-tool.ts#L320)

El resolver distingue `env`, `file`, `exec` y `store`, y agrupa
las referencias por origen y proveedor. La resolución por comando del
gateway valida los destinos contra un registro cerrado. Para la salida
protegida del proceso, el proxy comprueba la vigencia del registro y el
hostname exacto permitido antes de sustituir una referencia. Son límites
de consumo distintos. [Referencias](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/secrets/ref-contract.ts#L182) ·
[Resolución](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/secrets/resolve.ts#L132) ·
[Destinos registrados](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/secrets.ts#L307) ·
[Política de salida](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/secrets/egress-proxy/proxy-server.ts#L146)

El almacén revalida la autoridad en la transacción y antes de
confirmarla. El retiro ordinario marca la fila como eliminada, y el
resolver filtra esas filas. Una mutación que afecta referencias
activas solicita recarga fría para esas claves. El gateway distingue
el fallo de la escritura del fallo al refrescar después de confirmarla.
[Retiro](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/secrets/store/secret-store-write.ts#L225) ·
[Lectura de vigentes](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/secrets/store/secret-store-metadata.kernel.ts#L59) ·
[Recarga fría](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/secrets.ts#L103) ·
[Resultado de mutación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/secrets.ts#L221)

## Recorrido de Jarvis

1. El dueño desbloquea el almacén desde un campo seguro con su propia
   frase de paso. Scrypt deriva la clave en memoria. Jarvis guarda
   sobres AES-GCM por perfil y vincula el almacén a un solo dueño.
   La bóveda queda fuera de las copias portátiles y vuelve a iniciar
   bloqueada. [AES-GCM](https://cryptography.io/en/stable/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM) ·
   [Scrypt](https://cryptography.io/en/stable/hazmat/primitives/key-derivation-functions/#cryptography.hazmat.primitives.kdf.scrypt.Scrypt)
2. Los controles firmados de la app guardan, rotan o revocan entradas.
   Las referencias opacas identifican una versión exacta. La
   herramienta `secrets` lista sólo metadatos en chats locales del dueño.
   El campo seguro previo de GitHub sigue disponible para su
   verificación puntual.
3. Las conexiones revisadas de GitHub y Telegram resuelven la referencia
   dentro del adaptador. Se conserva el ámbito revisado del repositorio
   o del bot y se comprueba la vigencia al despachar. Rotar, revocar
   o bloquear retira la autoridad local de las conexiones asociadas.
   La vigencia de la credencial en su emisor sigue su propio ciclo.
   [Autenticación GitHub](https://docs.github.com/en/rest/authentication/authenticating-to-the-rest-api) ·
   [API de bots de Telegram](https://core.telegram.org/bots/api#authorizing-your-bot)

## Cualificación de la bóveda local

La CI de `74314d590d90bc9cbe7e1b61d4db74ef4847b3d7` ejecutó el
recorrido con credenciales sintéticas en perfiles desechables. La prueba
nativa montó la vista de producción en una ventana AppKit y usó el
servicio real de Jarvis por IPC firmado. La prueba Python usó la bóveda,
SQLite y el adaptador Tavily de producción con DNS, transporte y
proveedor de prueba. [CI remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42927253889)

| Comprobación | Resultado observado |
| --- | --- |
| Campo seguro | La ventana mostró «Bloqueado» y un campo de frase vacío con celda segura y eco de puntos. Al asignar una frase sintética directamente al control AppKit, sus valores de accesibilidad y los del árbol observado omitieron el texto. |
| Reinicio | Cerró el servicio y abrió otro proceso sobre el mismo perfil físico. La bóveda inició bloqueada y ocultó las referencias. El desbloqueo explícito por IPC firmado recuperó la referencia original. Una revisión anterior al reinicio fue rechazada. |
| Revocación | Revocar la referencia de Tavily antes de aprobar la consulta pendiente impidió resolver DNS, abrir la conexión o enviar bytes. El intento produjo un recibo de fallo conocido y la revisión no admitió repetición. Una consulta nueva dejó de ofrecer la herramienta. |
| Recibos | El recibo exitoso conservó su huella tras el reinicio. El adaptador descartó los ecos deliberados de la clave en un extracto y un enlace. La frase y la clave estuvieron ausentes de los recibos, los resultados entregados al modelo sintético y los archivos comprobados del perfil. |
| Etiqueta | El servicio firmado rechazó guardar una credencial incluida dentro de su etiqueta pública, tal como ya hacía la app. El estado conservó su revisión y el archivo cifrado siguió sin contener el valor en claro. |

Pasaron 876 casos XCTest sin fallos. El focal local pasó 39 casos, con
un pico de 4.038.656 bytes y limpieza confirmada.
[Prueba de ventana](../../native/JarvisDesktop/Tests/AppLayoutTests/NativeSecretVaultIntegrationTests.swift) ·
[Prueba del adaptador y recibos](../../tests/test_web_search_tools.py) ·
[Regresión de etiqueta](../../tests/test_secret_management.py)

La comprobación de interfaz cubre el campo de desbloqueo y el estado
bloqueado. Quedan pendientes los recorridos de alta y rotación de
credenciales en la app, las cuentas reales, el Llavero de macOS, los
orígenes `env`, `file` y `exec`, la salida genérica y la equivalencia
productiva amplia de A-38.
[Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)
