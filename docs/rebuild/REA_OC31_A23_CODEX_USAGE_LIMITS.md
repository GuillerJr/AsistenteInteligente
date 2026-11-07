# OC-31: uso, límites y cuenta de Codex para A-23

Segunda familia de la fase A que se cierra una a una con REA, por elección del dueño
del 6 de noviembre, tras cerrar A-21. **A-23 (autenticación, renovación, cuentas, uso
y límites)** exige: login y logout oficiales con el dueño; uso y límites atribuidos al
proveedor y a la sesión efectivos; una cuenta revocada deja de usarse; los registros
no muestran tokens; y un dato de límite ausente no aparece como cero. El alcance de
esta revisión es el proveedor elegido, Codex con ChatGPT; otros proveedores requieren
elección explícita (A-22).

## Identidad y evidencia

Referencia de sólo lectura: OpenClaw `1e3ff306abaff29f03e7668d53b01c07f10294ac`,
árbol `197c70097790e30087bbef323b0f2cc5148ab9b7`. Se extrajeron 16 blobs exactos con
`git cat-file` a la partición inerte `/private/tmp/jarvis-openclaw-a23-rea-20261106`
(SHA-256 de REA `1fc0af67b5cc7a57fffb504462917bb7539b00e08f734330d05176978eb584ed`).
No se ejecutó, instaló, compiló ni modificó OpenClaw, y sus fuentes no se incorporan
al producto.

REA analizó 16 rutas (15 TS y un JSON de protocolo): 129.043 bytes, 15.167 nodos AST,
323 hallazgos, sin fallos de parseo. Padre
`ev_d6cf3649a8a66ecaf1594273aee9d9f72dc7788498cdda6b3543a9e8580ae008`; resumen
`ev_1150914f61f623631a88dc1c41cc92d27fee5d6bde0a978f24745a62d15654a8`. La traza de la
semilla `rateLimits` (`ev_da02aedb66d03c49a806665c6e205a43d102638af9e54841b4ded5d937c1d63d`)
alcanzó 12 coincidencias, 51 nodos y 63 aristas; la de `account/rateLimits`
(`ev_4df01647…`) no encontró nodos, lo que no prueba ausencia (el nombre del método
vive en `capabilities.ts`, fuera de la partición). Quedan 2788 incógnitas semánticas;
es análisis estático, no ejecución. Lectura directa aparte, con `git cat-file`: el caso
`error` de `event-projector.ts`, el nombre del método en `capabilities.ts` y los tipos
`TurnError`/`CodexErrorInfo` de `CodexAppServerProtocolDefinitions.json`. Hashes de cada
blob en [REA_SUMMARY.json](qa/openclaw-codex-a23-20261106/REA_SUMMARY.json).

## Comportamiento observado en las fuentes

1. **Lectura de límites.** `request.ts` pide `account/rateLimits/read` en un cliente
   aislado y de sólo lectura, con plazo propio, y lee el correo de la cuenta como dato
   opcional. `account-usage-runtime.ts` sólo lo admite para un login de suscripción
   ChatGPT (nunca clave de API ni proxy), fuerza un hogar por agente y comprueba antes
   y después de la lectura que la credencial no cambió.
2. **Forma del dato.** `rate-limits.ts` valida instantáneas con ventanas `primary` y
   `secondary` (`usedPercent`, `resetsAt` en segundos, `windowDurationMins`), `credits`
   (`balance`, `unlimited`), `planType` y `rateLimitReachedType`, también agrupadas por
   `rateLimitsByLimitId`. Sólo muestra datos presentes: una ventana ausente no se
   rellena, y el saldo sólo se publica si es ≥ 0 y no ilimitado.
3. **Actualizaciones.** `client-runtime.ts` atiende `account/rateLimits/updated` y
   `rate-limit-cache.ts` funde esa actualización parcial sobre la última lectura del
   mismo cliente físico (caché de 10 min, con revisión que sólo avanza con datos
   del límite principal `codex`).
4. **Error de límite de uso.** En la notificación `error` de un turno,
   `error.codexErrorInfo` distingue `usageLimitExceeded` (cuota de la suscripción
   agotada: mensaje con la próxima renovación y el perfil bloqueado hasta entonces) de
   `rateLimitExceeded` (429, sin heredar el bloqueo), `serverOverloaded` (503),
   `internalServerError` y fallos HTTP con su código. `willRetry: true` no es terminal.
   El protocolo también define `unauthorized`, `contextWindowExceeded` y
   `sessionBudgetExceeded`.
5. **Renovación.** OpenClaw siempre llama `account/read` con `refreshToken: false`; la
   renovación de credenciales queda dentro del cliente oficial. No se observó un
   refresco propio de tokens en estas fuentes.

## Contraste con Jarvis en `5c9cf92`

| Criterio A-23 | Jarvis hoy | Brecha |
| --- | --- | --- |
| Login/logout oficiales | `account/login/start` y `account/logout`, acreditados en nativo por W1 | — |
| Tokens fuera de registros | stderr del cliente se descarta; nunca se lee `auth.json` | — |
| Límites y plan | No llama a `account/rateLimits/read` | **G1** |
| Actualizaciones de límites | Ignora `account/rateLimits/updated` | **G2** |
| Error de límite / revocación en turno | Ignora la notificación `error`; todo acaba en `codex_turn_failed` | **G3** |
| Revocación externa durante la sesión | Sólo se ve en el siguiente `account/read` | **G4** (falta revisar `client.ts`) |
| Uso atribuido | Tokens medidos por run alimentan presupuestos, sin exposición por run, proveedor y sesión | **G5** |

## Plan de cierre de A-23

- **G1.** RPC de sólo lectura del dueño `provider.limits`: `account/rateLimits/read`
  validado y acotado, normalizado a plan, ventanas, créditos y límite alcanzado;
  cualquier dato ausente sale `null`, nunca `0`. Ajustes en español.
- **G2.** Fundir `account/rateLimits/updated` en una caché por cliente, descartada al
  cambiar de cliente, cuenta o elección de proveedor.
- **G3.** Leer `error` en el bucle del turno: `usageLimitExceeded` →
  `codex_usage_limit_reached` (con la renovación si se conoce), `rateLimitExceeded` →
  `codex_rate_limited`, `serverOverloaded` → `codex_server_overloaded`,
  `unauthorized` → `codex_login_required`; `willRetry` sólo informa. Mensajes en
  español y sin repetición automática.
- **G4.** Revisar con REA el manejo de `account/updated` en `client.ts` y decidir la
  revocación inmediata.
- **G5.** Exponer los tokens medidos por run con proveedor y sesión; sin medición,
  `null`.
- Después, cualificación nativa con la cuenta del dueño: lectura real de límites y,
  si el dueño lo aprueba, un negativo de revocación.

## Estado de implementación (06-11-2026)

- **G1 implementado.** `CodexClient.read_limits` lee `account/rateLimits/read` sólo con
  cuenta ChatGPT, valida y acota cada campo (texto, porcentaje, renovación, ventana,
  créditos) y deja `null` todo dato ausente o inválido. RPC de sólo lectura del dueño
  `provider.limits`, con las mismas guardas de elección de proveedor que
  `provider.models`. La app muestra «Ver límites de uso» en Ajustes, y una cuenta sin
  límites informa que un dato ausente no significa uso cero.
- **G2 implementado.** `account/rateLimits/updated` se funde en la caché del proceso
  actual: ventanas y estado alcanzado del update mandan; plan, créditos y nombre nulos
  conservan la última lectura. Las actualizaciones que llegan tras la respuesta de una
  lectura se aplican encima (gancho `on_reply` del lector, en orden de cable); las
  anteriores quedan superadas. La caché se vacía al arrancar otro proceso y al cerrar
  sesión.
- **G3 implementado.** La notificación `error` del turno clasifica `usageLimitExceeded`,
  `rateLimitExceeded`, `serverOverloaded` y `unauthorized` en códigos propios
  (`codex_usage_limit_reached`, `codex_rate_limited`, `codex_server_overloaded`,
  `codex_login_required`), también desde `turn.error`; `willRetry` no es terminal y el
  mensaje del proveedor nunca se copia. Mensajes en español sin repetición automática.
- **G5 implementado.** Cada run guarda `usage` con proveedor, sesión y tokens medidos por
  el proveedor: `total_tokens` sólo con cuenta final, `partial_tokens` si no la hubo, y
  `null` sin medición.
- **G4** se desarrolla en el seguimiento del 7 de noviembre, abajo.

Pruebas focales supervisadas: `tests/test_codex.py`, `tests/test_service.py`,
`tests/test_codex_usage.py` y las de perfil, puente, revisión, herramientas y custodia
pasan; `test_service_capabilities.py` no puede crear su temporal bajo el guard local
(limitación conocida, cubierta por CI). Las pruebas Swift (`ProviderLimitsTests`,
`RPCFrameTests`) no compilan su manifiesto dentro del sandbox local y quedan para CI. La
cualificación completa depende de CI y del recorrido nativo con la cuenta del dueño.

## Seguimiento del 7 de noviembre

REA analizó tres blobs adicionales del mismo commit fijado, `client.ts`,
`inference-routing.ts` y su test. Leyó 74.053 bytes sin fallos de parseo.
El padre es `ev_beca1a10f9817cb6edc045e9d7e8311ba7bdbd3e519db35f0c0e29f1394af4a5`.
La traza literal de `account/updated` no recuperó la relación. El contraste
directo de fuentes muestra el despacho en `client.ts:649` y el cierre de rutas
en `inference-routing.ts:82–119` cuando cambia el modo de autenticación.
Los tests de referencia distinguen una rotación dentro de ChatGPT de un cambio
a clave de API. La revisión es estática y deja 1976 incógnitas en esta partición.

Jarvis aplica esta distinción con su propio cliente. Conserva el turno cuando
la notificación mantiene ChatGPT gestionado. Si cambia el modo, o el turno
termina sin autorización, invalida los límites y las lecturas en curso,
cancela las ejecuciones de Codex y retira las herramientas pendientes.
La interrupción y el asentamiento usan el ciclo existente. Los recibos
conservan la incertidumbre de los efectos que ya se hayan iniciado.
Los hilos cargados por el cliente invalidado requieren recuperación explícita.
La notificación sólo identifica el modo. La renovación de tokens queda
a cargo del cliente oficial y Jarvis no recibe sus credenciales.

Se corrigen el entero fuera de rango que podía interrumpir el lector y el
máximo de filas normalizadas, conservando el límite principal dentro de ocho.
Ajustes limpia sus lecturas al observar la desconexión y descarta respuestas
tardías.

## Cualificación de A-23

La [CI de `309e03b`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42421282128)
aprobó 4219 pruebas Python en Ubuntu (47 omitidas), 4266 en macOS y 728 Swift
(una omitida y cero fallos). Pasaron el bundle autocontenido, los paquetes y
la instalación aislada. Las regresiones con peer sintético acreditan que
una revocación descarta lecturas tardías, impide despachar herramientas y
cancela una escritura pendiente. Su aprobación posterior se rechaza, el
archivo queda ausente y repetir la identidad de solicitud devuelve el recibo
cancelado. El [primer run](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42420840150)
falló por exigir un mensaje de interrupción incluso cuando el proceso se
había cerrado. El test final exige ese mensaje o que se haya recogido el
proceso, además del recibo durable y la ausencia de efecto.

El caso nativo X usó el artefacto ligero `13593546822` de la misma CI, con
el cliente oficial y el perfil sintético W2 autorizado. Una pulsación de
«Ver límites de uso» mostró una ventana con porcentaje de uso y renovación.
La identidad del proceso oficial permaneció igual durante la consulta.
El recibo saneado conserva el resultado sin cifras de la cuenta:
`b55b1d226fa459e125dcb9cb97b050b231799451014f34afa1d497e973f80a48`.
El cierre por la interfaz se confirmó en 160,32 s, con procesos conocidos
ausentes, lease libre y desmontaje normal. Recibo de cierre:
`d940955f5b27ae78644b2d0a1f9b5f265b2b45b1e2df5d5025317b6fb2ed10e2`.
El pico fue de 592.003.072 bytes dentro de la cuota APFS de 2 GiB.

A-23 queda cualificada con límites para Codex con ChatGPT gestionado.
El login y logout oficiales se acreditaron en
[W1](PHASE_A_A21_QUALIFICATION_PLAN.md#w1-ejecutado-06-11-2026-pasado).
El caso X acredita la lectura de límites en la app, mientras la revocación
durante una ejecución y los errores de cuota se verificaron con el peer
sintético. La renovación interna queda a cargo de Codex. El protocolo no
identifica un cambio entre dos cuentas que conservan la misma modalidad.
