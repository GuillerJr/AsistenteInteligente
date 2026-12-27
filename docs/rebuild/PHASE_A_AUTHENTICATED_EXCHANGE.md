# A-50 · Intercambio autenticado entre servicios Jarvis

## Referencia de OpenClaw con REA

El lote [OC-43](REA_COVERAGE.json) sigue una petición de agente a agente
desde la identificación del remitente hasta la entrega del resultado.
El manifiesto E123 de la [matriz](OPENCLAW_BASELINE_PARITY.json) identifica
la extensión. Se extrajeron con `git show` nueve fuentes de
`extensions/a2a/src/` del commit `1e3ff306abaff29f03e7668d53b01c07f10294ac`
en una carpeta temporal privada. REA analizó los archivos de solo lectura.

### Observaciones estáticas

| Etapa | Fuentes de la partición | Comportamiento observado en el código |
| --- | --- | --- |
| Identidad | `accounts.ts`, `config-schema.ts`, `types.ts`, `channel.ts` | La cuenta configura los pares y separa las credenciales de entrada y salida. La credencial presentada determina qué par llama. Declarar un rol en el mensaje no autentica al remitente. |
| Destino | `channel-base.ts`, `outbound.ts` | El envío resuelve el destino en la configuración del par. Si se configuró una referencia de credencial de salida que no se pudo resolver, se bloquea el envío. El identificador devuelto por el envío no prueba que la tarea haya concluido. |
| Alcance del texto | `protocol.ts`, `inbound.ts` | La ruta de sesión distingue cuenta, par y contexto. La entrada pasa por la política del canal, rechaza órdenes con barra inicial y suprime la interpretación de comandos. |
| Correlación | `channel.ts`, `task-store.ts`, `inbound.ts` | `SendMessage` asocia el identificador del mensaje y el par autenticado a una tarea. Una repetición mientras se conserva el registro no vuelve a iniciar el trabajo. `GetTask` comprueba al dueño de la tarea. La entrega final se vincula al identificador de esa tarea. Reutilizar el contexto permite iniciar otra tarea. |
| Espera y retención | `channel.ts`, `config-schema.ts`, `task-store.ts` | La espera bloqueante admite de 5 a 600 segundos. Al vencer devuelve el estado disponible sin cancelar por sí sola la tarea. El registro de tareas terminadas se depura en memoria con un límite de 500 entradas y 24 horas. |

### Límites y trazabilidad

La [aceptación de A-50](OPENCLAW_BASELINE_PARITY.json) exige comprobar
en Jarvis que una respuesta tardía no reactive el turno y que un
mensaje desconocido o repetido no adquiera permisos del dueño. La espera
acotada y la retención en memoria de la referencia, por sí solas, no
acreditan esas propiedades. La prueba entre dos perfiles del mismo Mac
tiene alcance local. Quedan fuera la interoperabilidad pública con el
protocolo de OpenClaw y la comunicación entre equipos físicos.

REA procesó nueve fuentes, 53.054 bytes y 6.326 nodos del árbol de sintaxis
sin errores de análisis. El grafo conserva 1.254 incógnitas semánticas sobre
límites, llamadas, datos, objetos y promesas. No se ejecutó OpenClaw ni se
analizaron todas las dependencias de su SDK. El registro de OC-43 conserva
la identidad Git, el tamaño, la huella SHA-256 y el nodo de cada fuente.

| Registro | Identificador |
| --- | --- |
| SHA-256 de la partición | `11ca5a9e0dcc1c453425f451da2cd68160ed6285412a6a782230dcda47a746c9` |
| Análisis REA | `ev_0872052f24bd9d46006dfa83afd0de0ac47cad63b75e37d7e89beba79ddbc6cb` |
| Resumen REA | `ev_6baf9e1c0a1c68944b3b26d6420f4067e34a5198aafcb6de81ed335037a19b6e` |
| Vista REA de los módulos de origen | `ev_24cb6d70706855b201f75998cf8d0a3b7c5396724a6c452da5b13245e04e8c59` |

## Uso en Jarvis

1. En cada servicio del mismo Mac, elegir un chat persistente propio en
   **Gestionar → Conversaciones y colaboración**. Abrir **Intercambio entre
   perfiles de Jarvis** y pulsar **Consultar este perfil**. En el origen
   debe haber un turno completado para poder preguntar.
2. Copiar la ficha de cada lado al otro. Contiene la dirección local del
   socket, la clave pública, el identificador del chat y el agente y un
   valor aleatorio. No contiene la clave privada ni credenciales de las
   cuentas. Mantener la ficha en el Mac, pues revela una ruta local.
3. Revisar ambas huellas y autorizar por separado en cada servicio. Una
   confirmación local no garantiza que el destinatario haya aceptado.
4. Revisar el texto y el plazo de la pregunta. En el otro perfil, elegir
   **Responder** sobre la pregunta recibida y revisar la respuesta. El
   buzón indica el estado de cada entrega. Un recibo perdido se muestra
   como entrega sin confirmar y no se reintenta automáticamente.
5. Revocar el enlace para retirar la ficha y el buzón local. El otro
   perfil conserva lo que ya recibió hasta su propia revocación o cierre.
   Reiniciar el servicio requiere intercambiar fichas nuevas.

## Contrato de implementación

El [canal local](../../src/jarvis_core/agent_link.py) usa un socket Unix
privado dentro del perfil y una clave Ed25519 por proceso de servicio.
El destinatario y el remitente prueban la posesión de sus claves con retos
nuevos. Las firmas vinculan las identidades, la ruta, la dirección y los
bytes de cada intercambio. El acuse incluye la huella del mensaje. El
socket no expone el servidor RPC ni escucha en un puerto IP. La
confidencialidad depende del usuario y los permisos del sistema de
archivos. Este canal no cifra el contenido frente a otros programas con
los mismos privilegios.

[El servicio](../../src/jarvis_core/agent_exchange.py) exige un cliente
firmado titular del chat para consultar, revisar y decidir. La autoridad
consume una autorización por acción. Cada revisión dura hasta 120 s.
Se vuelve a comprobar el titular, el perfil, la sesión, la generación de
permisos, el agente y la carpeta antes de transmitir. Revocar permisos,
archivar o borrar el chat invalida su enlace. Solo se comparte el texto
revisado. No se aceptan comandos con barra inicial ni campos de ejecución.

[El protocolo](../../src/jarvis_core/agent_messages.py) admite 4.000 bytes
UTF-8 de texto, preguntas con plazo de 1 a 300 s, 32 intercambios por chat
y 64 fichas locales. El receptor comprueba el reloj monotónico común del
Mac, ambas fichas y la identidad de servicio. La respuesta exige el ID y
el SHA-256 de la pregunta y el turno original. Un turno posterior no
cambia el destino. Se conservan los identificadores hasta el vencimiento
aunque el buzón se llene. El texto queda en memoria, separado de los
mensajes del dueño, del modelo y de las herramientas.

## Validación

El 27 de diciembre de 2026, en un Mac, pasaron 31 casos focales con
supervisión, límite de 768 MiB y 180 s, 8,411 s de ejecución y 3.956.736
bytes de uso temporal máximo medido. El recibo pasó la verificación de
identidad del árbol, salida del grupo y limpieza. La primera ejecución
con multiprocessing dejó un cierre sin confirmar. Se verificó el volumen
inactivo, se desmontó sin forzar y se conservó el recibo original. La
prueba actual usa dos subprocesos supervisados mediante tuberías y espera
ambos cierres.

- [Dos perfiles](../../tests/test_agent_exchange_profiles.py) levantó dos
  procesos de servicio, cada uno con cliente, claves, directorio, SQLite y
  socket propios. El agente de ambos se llamaba Jarvis. La primera
  pregunta denegada no llegó. La aprobada recibió una sola respuesta y
  ambos extremos coincidieron en texto, pregunta y turno. Tras revocar en
  el receptor, el envío siguiente quedó sin confirmar en origen y no
  ingresó en destino. Ambas listas de herramientas y los historiales
  conservaron su estado.
- [Permisos y correlación](../../tests/test_agent_exchange.py) comprueba
  otro cliente, colaborador, temporal, revisión alterada o vencida, cambios
  de turno, repetición, comando, identidad desconocida, padre equivocado,
  respuesta tardía y pérdida del acuse.
- [Transporte](../../tests/test_agent_link.py) comprueba sockets reales,
  clave equivocada, integridad, plazos, revocación y cierre.
- [Estado de escritorio](../../native/JarvisDesktop/Tests/DesktopCoreTests/ServiceExchangeTests.swift)
  y [vista de revisión](../../native/JarvisDesktop/Tests/AppLayoutTests/ServiceExchangeSheetTests.swift)
  forman parte de la [CI remota por commit](https://github.com/GuillerJr/AsistenteInteligente/actions/workflows/ci.yml).
  La verificación local se hizo por el IPC de producción con inferencia
  sintética y decisiones de prueba. No acredita una prueba manual de la
  ventana, inferencia real, transporte entre equipos o compatibilidad
  pública con la extensión de OpenClaw.

### Plazo de la revisión en macOS

La [primera CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52187635801)
detectó una diferencia entre el plazo visto al pulsar y el calculado
después de actualizar el buzón. Dos lecturas pueden informar el mismo
número de segundos restantes por redondeo. La vista conserva el menor
de los dos vencimientos y el de la propia aprobación. Antes de pedir la
revisión comprueba también que la pregunta seleccionada siga pendiente
y conserve turno y texto. Un caso con reloj fijo cubre las dos direcciones
del ajuste y la sustitución de la pregunta. El servicio valida por separado
el límite exacto con el reloj monotónico del Mac.
