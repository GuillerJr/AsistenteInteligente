# Jarvis — pendientes y continuidad de la fase A

Este documento conserva el inventario de la comparación con OpenClaw y el
punto de reanudación. La fase A busca equivalencia funcional con código propio
de Jarvis. El alcance inicial elegido es macOS Apple Silicon, el cliente
oficial Codex con ChatGPT y Telegram como primer canal externo. Las mejoras
propias de la fase B esperan el cierre del alcance acordado de la fase A.
[Decisiones de alcance](PHASE_A_TARGETS.md) · [Reglas del repositorio](../../AGENTS.md)

## Punto de partida verificado

- Jarvis `0f5692a6a3ec2b875a431b9c2c8858d84e691884`. La CI de esa revisión
  aprobó 4.313 pruebas Python en Ubuntu, 4.360 en macOS y 747 casos Swift
  con una omisión y cero fallos, además del bundle autocontenido y la
  instalación aislada del paquete Python.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42538631140)
- OpenClaw fijado en `1e3ff306abaff29f03e7668d53b01c07f10294ac`. La
  comparación se basa en fuentes y selecciones estáticas identificadas por
  REA. Los resultados observados corresponden a los recorridos de Jarvis.
  [Cobertura y evidencia REA](REA_COVERAGE.json)
- El cruce de 67 herramientas base y 7 de runtime registra **41 disponibles,
  25 parciales, 7 sujetas a decisión y 1 aplazada**. Las siete de runtime
  están disponibles dentro de los límites documentados.
  [Cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
- La matriz general de 80 familias registra **66 parciales, 12 sin
  implementar y 2 cualificadas con límites** (A-21 y A-23). Es un inventario
  de capacidades más amplio. Una familia puede abarcar varias herramientas
  y requerir comprobaciones adicionales.
  [Matriz de paridad](OPENCLAW_BASELINE_PARITY.json)

Los recuentos anteriores corresponden al commit de partida. Al reanudar, el
cruce y la matriz vigentes son la fuente del estado. Este archivo conserva el
detalle del pendiente, la próxima acción y el contexto necesario para retomarla.

El incremento que dejó ese punto de partida añadió búsqueda de archivos y
texto, descubrimiento de herramientas, salida estructurada para tareas
delegadas, lectura de citas de memoria, objetivos por chat, terminal aislada,
envío directo por Telegram y verificación de credenciales de GitHub mediante
un campo seguro. El cruce recoge el alcance de cada recorrido.

## Las 25 herramientas parciales en el punto de partida

| # | Herramienta | Pendiente concreto |
| ---: | --- | --- |
| 1 | `agents_wait` | Cerrada para turnos del dueño en el mismo chat privado y persistente. Permisos, plazo y cancelación verificados en CI. |
| 2 | `automations` | Cerrada para continuaciones en el chat privado de origen y rearme de su tarea activa. Aprobación, revocación, aislamiento y recuperación verificados en CI. |
| 3 | `browser` | Cerrado el recorrido de cargas en formularios y lotes en WebKit y CDP, y de diálogos ligados al clic en WebKit. Permisos, destino y resultados parciales comprobados en CI. |
| 4 | `canvas` | Cerrado el recorrido de mostrar, navegar y ocultar una página HTTPS pública en un nodo Mac admitido. Se conserva pendiente la prueba en dos Macs físicos. |
| 5 | `computer` | Cerrado el recorrido de grabación y reproducción de acciones AX verificadas en una ventana de macOS. Queda abierta la comprobación física con una app externa. |
| 6 | `conversations_turn` | Cerrado el recorrido de enviar una consulta de texto a una ruta Telegram admitida y devolver una respuesta directa al turno que la solicitó. Queda abierta la comprobación con un bot real. |
| 7 | `dashboard` | Crear, ordenar y enfocar pestañas, y mover o redimensionar widgets individuales. Jarvis ya publica paneles declarativos. |
| 8 | `gateway` | Cerrado el recorrido local de consultas públicas, reinicio y limpieza del listener TLS y actualización de un paquete local con revisión del dueño. La equivalencia amplia sigue parcial. |
| 9 | `github_publish` | Cerrada la publicación de archivos seleccionados y la gestión revisada de PR del mismo repositorio. La evidencia se enlaza a un commit. La cualificación real de las acciones nuevas sigue abierta. |
| 10 | `message` | Cerrada la ampliación de Telegram a destinos admitidos y temas adicionales de sólo salida, con acciones revisadas sobre mensajes observados. Quedan abiertas la cualificación con un bot real y la equivalencia amplia de canales. |
| 11 | `nodes` | Cerrado el recorrido de cámara, pantalla, ubicación y transferencia de archivos en un nodo Mac vinculado, con revisión en el chat y en el nodo. La cualificación física entre dos Macs sigue abierta. |
| 12 | `openclaw` | Cerrado el recorrido propio de guía local, configuración revisada de la carpeta predeterminada y diagnóstico y reparación mediante copia. La cualificación en instalación limpia con cuenta real sigue abierta. |
| 13 | `pdf` | Cerrado el recorrido de un PDF desde una URL HTTPS pública directa, con aprobación de descarga e inspección separadas. La prueba con un PDF remoto real y los demás proveedores siguen abiertos. |
| 14 | `plugins` | Completar el catálogo remoto y ampliar los tipos de extensiones que pueden instalarse, configurarse y retirarse. |
| 15 | `portal` | Crear, listar y cerrar enlaces temporales a un servicio de un entorno o sesión. Las apps MCP ya cubren parte de la experiencia local. |
| 16 | `screen` | Permitir al agente dividir, enfocar y cerrar paneles, mostrar u ocultar superficies y navegar entre sesiones. |
| 17 | `secrets` | Añadir un almacén general de secretos y más adaptadores. El campo seguro actual cubre la verificación de credenciales de GitHub. |
| 18 | `sessions` | Cerrado el alcance de fijación y agrupación en lote, catálogo de grupos y asignación de responsabilidad con revisión firmada. Quedan abiertos otros campos y la cualificación con Codex real. |
| 19 | `sessions_send` | Cerrado el alcance de inicio, guía y continuación de un turno privado vinculado al envío. Quedan abiertas la pausa del proveedor y la cualificación con Codex real. |
| 20 | `sessions_yield` | Cerrado el recorrido local de cesión confirmada y continuación única por el chat autorizado. Quedan abiertos el despertar automático y la cualificación con Codex real. |
| 21 | `skill_workshop` | Cerrado el recorrido local de creación, archivo, restauración y edición de recursos declarados. Quedan abiertos otros catálogos y la cualificación con Codex real. |
| 22 | `subagents` | Cerrado el recorrido local de lista, espera, dirección y cancelación de hijos directos, con delegación hasta una segunda generación y revisión del dueño. Quedan abiertos los trabajadores remotos y la cualificación con Codex real. |
| 23 | `theme` | Cerrado el recorrido de consulta, importación, revisión y aplicación de temas nativos de perfil. Quedan abiertas otras fuentes de importación y la cualificación con Codex real. |
| 24 | `tts` | Cerrado el recorrido de síntesis con voz instalada y entrega revisada de un WAV en el chat de origen. Quedan abiertas la comprobación con Codex real y la entrega a canales. |
| 25 | `web_search` | Implementada la búsqueda estructurada con Tavily básico, referencia elegida en la bóveda y aprobación de cada consulta. Queda abierta la cualificación con Tavily y Codex reales. |

## Herramientas sujetas a decisión o aplazadas

| Herramienta | Estado y condición |
| --- | --- |
| `code_execution` | Decisión sobre el modo experimental para componer herramientas en un programa controlado (A-32). |
| `decision_evaluate` | Decisión sobre evaluación, revisión y asistencia automatizadas (A-77). |
| `image_generate` | Elección de proveedor de generación de imágenes (A-57). |
| `music_generate` | Elección de proveedor de generación de música (A-57). |
| `video_generate` | Elección de proveedor de generación de vídeo (A-57). |
| `transcripts` | Elección de integración para capturar e importar reuniones. Jarvis ya transcribe audio adjunto autorizado (A-66). |
| `x_search` | Elección de proveedor y credencial para la búsqueda en X. |
| `mobile_ui` | Aplazada. El dueño dejó iPhone para otra ocasión y Android sigue pendiente de decisión (A-74). |

## Las 12 familias de la matriz general sin implementación

Estas familias dependen de elegir un proveedor o plataforma, o de adoptar una
capacidad opcional. Se conservan sus IDs para rastrear decisiones posteriores.

| Familia | Capacidad |
| --- | --- |
| A-22 | Proveedores de IA alternativos y selección de modelo entre ellos. |
| A-27 | Motores opcionales de memoria, wiki y migración de corpus. |
| A-32 | Modo de código y llamadas compuestas. |
| A-57 | Generación de imágenes, música y vídeo. |
| A-65 | Tablero de trabajo con tareas y coordinación persistente. |
| A-66 | Reuniones, telefonía, correo y bitácora. |
| A-67 | Trabajadores remotos, entornos, sesiones en la nube y escritorio remoto. |
| A-74 | Clientes y nodos iOS y Android. |
| A-75 | Distribuciones para Linux y Windows, modo sin interfaz y alojamiento. |
| A-76 | Claws y catálogo, creación e incorporación de agentes. |
| A-77 | Asesoría, revisión automática de cambios y asistencia de decisión. |
| A-78 | Importadores y migración desde sistemas externos. |

Fuera del catálogo de herramientas, la matriz conserva pendientes concretos
como compactación de conversaciones por el modelo (A-12), guardado automático
de memoria desde conversaciones y cifrado integral (A-24 a A-28), parches
binarios y cambios de modo Git (A-29), ejecución multiproceso (A-30 y A-31),
variantes de MCP (A-39 a A-41), voz en segundo plano (A-54 y A-55), y
actualización pública firmada (A-71 y A-72). Los límites y el criterio de
cierre de cada familia siguen en la [matriz general](OPENCLAW_BASELINE_PARITY.json).

La **validación física pendiente** incluye el gateway y los nodos en dos Macs
(A-04, A-37 y A-51 a A-53), con emparejamiento, permisos TCC, superficies,
cámara, ubicación, transferencia y reconexión. Estas capacidades ya tienen
código. Los nuevos recorridos de verificación de credenciales de GitHub y envío
directo de Telegram se probaron en CI con datos sintéticos. La PR real y las
pruebas anteriores de Telegram conservan sus propios recorridos y resultados.
[Nodos](PHASE_A_REMOTE_NODES.md) · [Producto y GitHub](PHASE_A_PRODUCT_COORDINATION.md) ·
[Telegram](PHASE_A_TELEGRAM_VOICE_MEDIA.md)

## Cómo retomar el trabajo

1. Leer este punto de reanudación, [las reglas del repositorio](../../AGENTS.md),
   [el cruce](OPENCLAW_TOOL_CROSSWALK.md), [la matriz](OPENCLAW_BASELINE_PARITY.json)
   y la evidencia enlazada del punto activo. Verificar el commit actual y
   distinguir el estado vigente de los hitos históricos.
2. Elegir un pendiente concreto dentro del alcance acordado. Al recibir una
   instrucción general de continuar, retomar el punto activo. Si no hay punto
   activo, seguir el orden de la tabla y tomar la primera parte aplicable que
   pueda avanzarse. Registrar cualquier dependencia que obligue a posponerla.
3. Antes de cambiar código, anotar el ID, la conducta observable que falta, el
   flujo de Jarvis que se ampliará, la fuente de OpenClaw fijada y el criterio
   de aceptación. Si la evidencia disponible deja una duda, revisar esa parte
   de la referencia con REA. Registrar fuente, huella, ID de evidencia y
   qué sigue sin confirmarse.
4. Implementar ese criterio con código propio y reutilizar los contratos de
   Jarvis. Mantener la revisión de efectos y permisos del dueño. Para los
   efectos que se amplíen, comprobar el caso permitido y los casos aplicables
   de denegación, cancelación, revocación o resultado incierto. Los
   proveedores, canales, plataformas y experimentos por elegir siguen en sus
   apartados hasta que haya una decisión explícita.
5. Registrar por separado **implementación**, **prueba sintética en CI** y
   **comprobación real** cuando se requiera una cuenta, TCC o hardware. La CI
   de producto corresponde al SHA probado. Usar los controles del repositorio
   y publicar desde `main`. Las suites completas se ejecutan en GitHub Actions.
6. Actualizar el cruce, la matriz y el punto de reanudación según la evidencia.
   Cerrar sólo el criterio observado. Conservar las variantes restantes, las
   omisiones y los fallos relevantes. La fase B se retoma cuando el alcance
   acordado de la fase A esté acreditado.

## Punto de reanudación

- **Cerrado**. `agents_wait`, punto 1. El turno del dueño en el mismo chat
  privado y persistente espera un objetivo admitido y recupera su resultado
  correlacionado. La consulta no vuelve a iniciar la tarea.
- **Referencia**. OC-38A analizó dos fuentes TypeScript fijadas. REA observó
  la estructura del colector, la selección por identidad y la espera acotada.
  Las relaciones con módulos externos a esa selección y el comportamiento del
  runtime de OpenClaw quedan fuera de la evidencia.
  [Registro REA](REA_COVERAGE.json)
- **Implementación y aceptación**. `agents_delegate` admite `background: true`
  bajo aprobación exacta y con un objetivo de segundo plano por chat sin
  presupuesto configurado. Los chats con presupuesto conservan la delegación
  normal y la consulta de objetivos desde turnos posteriores.
  `agents_wait` consulta o espera el par exacto `parent_run_id` y `goal_id`
  hasta 25 segundos. El resultado se conserva en el registro de la delegación.
  El plazo, la cancelación y una consulta rechazada conservan la ejecución
  del objetivo.
  [Casos de integración](../../tests/test_agents_wait.py)
- **Validación**. CI de `164f2993df2517d67e492601d43c9c36de80a2ef` aprobada.
  Python registró 4.318 casos aprobados y 48 omitidos en Ubuntu, y 4.365
  aprobados y uno omitido en macOS. Swift registró 748 casos, uno omitido y
  cero fallos. También pasaron el bundle autocontenido de macOS y la
  instalación aislada de wheel y sdist. Los casos nuevos usan perfiles
  sintéticos y un proveedor simulado.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42625307740)
- **Cerrado**. `automations`, punto 2 (A-46). Contrato fijado de OpenClaw
  `1e3ff30`, selección OC-38B. Ampliar el programador existente para que
  el dueño pueda aprobar una continuación de una sola vez en el chat
  privado de origen. Aceptación: la ocurrencia retoma ese chat y su agente
  y carpeta. Sólo la ocurrencia activa puede proponer `next_check` con
  una aprobación nueva. El rearme conserva la tarea y el recibo anterior,
  y abre otro vencimiento tras un cierre limpio y conocido. La denegación,
  la revocación, el conflicto de revisión y el cierre incierto impiden
  publicar ese vencimiento.
  [Alcance y referencia](PHASE_A_AUTOMATION.md#continuaciones-y-rearme-desde-el-chat)
  · [Casos de integración](../../tests/test_model_automations.py)
- **Validación de `automations`**. CI de `9e18243c310778a75e93c1545d6ee8c7563f1fba`
  aprobada. Python registró 4.339 casos aprobados y 48 omitidos en Ubuntu,
  y 4.386 aprobados y uno omitido en macOS. Swift registró 749 casos, uno
  omitido y cero fallos. También pasaron el bundle autocontenido y la
  instalación aislada del paquete Python. Los casos nuevos usaron perfiles
  sintéticos y un proveedor simulado. La matriz conserva A-46 como parcial.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42630299813)
- **Cerrado**. `browser`, punto 3 (A-34 y A-35), referencia `1e3ff30`,
  selecciones REA OC-38C/D. Ampliar el trabajador nativo con una carga
  de archivo del workspace ligada a huella, formulario y campo exactos,
  una respuesta a diálogo WebKit ligada al clic que lo abre y un lote
  ordenado de acciones sobre la misma observación. Aceptación: la aprobación
  es nueva y se comprueba antes de cada efecto. Un cambio de archivo,
  destino, documento o permiso impide el siguiente efecto. El lote conserva
  los pasos confirmados y se detiene ante una respuesta incierta.
  [Alcance y referencia](PHASE_A_BROWSER_AUTOMATION.md#archivos-diálogos-y-lotes-revisados)
- **Validación de `browser`**. CI de `6eaa2d6a3ae9234b63bb6e3fd6a265b40f63bd48`
  aprobada. Python registró 4.365 aprobados y 48 omitidos en Ubuntu, y 4.412
  aprobados y uno omitido en macOS. Swift registró 755 casos, uno omitido y
  cero fallos. También pasaron el bundle autocontenido y la instalación
  aislada del paquete. Los casos nuevos usan páginas sintéticas en WebKit
  real, un transporte CDP simulado y decisiones sintéticas. Las familias
  A-34 y A-35 conservan sus límites de equivalencia amplia.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42645705677)
- **Intento anterior**. En `66660b4` falló la confirmación de WebKit.
  `6eaa2d6` ajustó el orden de admisión y la comparación Unicode. La prueba
  corregida acredita confirmación, mensaje diferente y revocación.
  [Diagnóstico anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42643151242/job/129249463703)
- **Cerrado**. `canvas`, punto 4 (A-52 y A-62). OpenClaw `1e3ff30`,
  selección REA OC-38E. Jarvis muestra, navega y oculta una ventana WebKit
  aislada en la sesión de un nodo admitido. El chat y el nodo aprueban
  cada orden. La referencia liga dueño, chat, destino y conexión, y el
  nodo exige la revisión vigente. La revocación durante una carga
  impide mostrarla, y el cierre sigue disponible cuando el trabajador
  alcanza su límite de cargas.
  [Alcance y evidencia REA](PHASE_A_REMOTE_NODES.md#canvas-remoto)
- **Validación de `canvas`**. CI de `4e2dc489b3a86a2c9ffac5e505bcf4dd5830a121`
  aprobada en Ubuntu y macOS. Pasaron las suites Python y Swift, el bundle
  autocontenido y la instalación aislada de wheel y sdist. Los casos
  nuevos verifican el transporte TLS firmado en loopback, el renderizado
  en WebKit real con páginas sintéticas, el aislamiento entre chats, la
  caducidad, la revocación y la ampliación revisada del emparejamiento.
  A-52 y A-62 siguen parciales. La comprobación en dos Macs físicos
  permanece abierta.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42656133473)
- **Intento anterior**. La prueba de Ubuntu sobre `c99f3df` detectó que
  el cliente Python bloqueaba el nuevo método firmado `check` antes de
  enviarlo. `4e2dc48` añadió el método al cliente y pasó el mismo recorrido.
  [Diagnóstico anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42654034803/job/129287883334)
- **Cerrado**. `computer`, punto 5 (A-36 y A-37). OpenClaw `1e3ff30`,
  selección estática REA OC-38F. Jarvis registra hasta ocho acciones AX
  verificadas en una ventana. El plan en memoria queda ligado al chat y
  caduca a los tres minutos del inicio. La reproducción requiere aprobar
  el plan exacto y volver a comprobar ventana, estado y autoridad antes
  de cada efecto. La cancelación o un resultado incierto detienen los
  pasos siguientes y conservan el tramo ya confirmado.
  [Alcance y evidencia REA](PHASE_A_MAC_AUTOMATION.md#secuencias-de-interacción)
- **Validación de `computer`**. CI de `4b28955e0b2f79d2da3fc112dfa9e2849f23e419`
  aprobada. Python registró 4.418 aprobados y 48 omitidos en Ubuntu,
  y 4.465 aprobados y uno omitido en macOS. Swift registró 768 casos,
  uno omitido y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada de wheel y sdist. Los casos nuevos verifican la
  revisión renderizada, un campo AppKit con controlador sintético y
  el protocolo firmado. A-36 y A-37 siguen parciales. La comprobación
  física con permisos de Accesibilidad de una app externa permanece abierta.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42663981737)
- **Intento anterior**. La CI de `2e3ccbc` encontró un error de visibilidad
  en métodos Swift que reciben o devuelven tipos privados. `4b28955`
  declaró esos métodos privados y pasó la compilación y las pruebas.
  [Diagnóstico anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42663278779/job/129320155493)
- **Cerrado**. `conversations_turn`, punto 6 (A-50). OpenClaw `1e3ff30`,
  selección estática REA OC-38G. Jarvis revisa destino, texto y plazo en
  una ruta Telegram admitida y correlaciona una respuesta directa con
  el identificador confirmado por Telegram, el mismo chat y el tema.
  El texto vuelve al turno de origen como contenido externo. Las
  respuestas ajenas o tardías conservan el recorrido normal del canal.
  El recibo distingue el envío confirmado del incierto.
  [Alcance y evidencia REA](PHASE_A_TELEGRAM_VOICE_MEDIA.md#intercambios-correlacionados)
- **Validación de `conversations_turn`**. CI de `16e63dc07a1706d926f8d5fb43cf976f3773c45a`
  aprobada en Ubuntu y macOS.
  Ubuntu registró 4.437 aprobados y 48 omitidos. macOS registró 4.484
  aprobados y uno omitido en Python, y 770 casos Swift con una omisión
  y cero fallos. Pasaron el bundle autocontenido y la instalación aislada
  de wheel y sdist. Las pruebas usan transporte sintético y un cliente
  local firmado. Verifican la respuesta antes del acuse, el aislamiento,
  la deduplicación, la caducidad y la cancelación o revocación tras el envío.
  A-50 conserva pendiente la equivalencia entre gateways y la comprobación
  de este recorrido con un bot real.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42675597188)
- **Intento anterior**. La primera ejecución terminó sin trabajos y su
  relanzamiento creó sólo el trabajo de macOS, que aprobó. Una ejecución
  manual del mismo SHA validó los dos sistemas con el workflow existente.
  [Ejecución anterior](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42672096491)
- **Cerrado**. `dashboard`, punto 7 (A-61). OpenClaw `1e3ff30`, selección
  estática REA OC-38H de seis fuentes. El panel nativo permite crear,
  ordenar y enfocar pestañas y mover o redimensionar widgets. Jarvis
  guarda el foco por panel y conserva identidad y contenido. El modelo
  consulta la distribución con `dashboard_read` y cada mutación con
  `dashboard` exige aprobación nueva y revisión exacta. El IPC firmado
  conserva el aislamiento por chat y ejecución.
  [Alcance y evidencia REA](PHASE_A_PRODUCT_COORDINATION.md#pestañas-y-distribución-del-panel)
- **Validación de `dashboard`**. CI de `3e7125e69ed50888e97636dca5963970efc9cce0`
  aprobada. Python registró 4.468 aprobados y 48 omitidos en Ubuntu y
  4.515 aprobados y uno omitido en macOS. Swift registró 775 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. Las pruebas sintéticas incluyen IPC firmado,
  permisos, revisiones obsoletas, persistencia, aislamiento y renderizado
  en dos anchos de inspector. A-61 sigue parcial para la equivalencia
  productiva amplia de dashboards y widgets de plugins.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42680161456)
- **Cerrado para el alcance local**. `gateway`, punto 8. OpenClaw `1e3ff30`,
  selecciones REA OC-38I y OC-38J de siete fuentes. `gateway_config`
  conserva la consulta por sección y añade valores públicos y esquema
  por ruta. `gateway` y los controles del dueño reinician el listener TLS
  o cierran recursos de red retenidos con revisión exacta. Recuperación
  revisa y aplica un paquete local seleccionado por el dueño con el perfil
  inactivo, respaldo verificado y aprobación. La equivalencia amplia del
  gateway sigue parcial, incluida la actualización iniciada por el modelo
  y la retirada de copias de rollback.
  [Alcance y evidencia REA](PHASE_A_REMOTE_NODES.md#consultas-y-mantenimiento-del-gateway)
- **Validación de `gateway`**. CI de `3914cb9502fa97f9e2fb6782bc89cfa01a2d0467`
  aprobada. Python registró 4.490 aprobados y 48 omitidos en Ubuntu y
  4.537 aprobados y uno omitido en macOS. Swift registró 776 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. Los casos sintéticos cubren TLS local, IPC
  firmado, denegación, revocación, custodia, bloqueo por mantenimiento
  y selección de una versión con recibo durable.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42688491882)
- **Ajustes de CI**. `8324087` reveló que la prueba de inventario del
  coordinador necesitaba incluir los nuevos RPC de actualización.
  `acca288` añadió esa cobertura y comprobó que ambos RPC se detienen
  ante un corte activo. La suite de `acca288` reveló una carrera en una
  prueba Swift de delegación que leía el estado antes del refresco.
  `3914cb9` esperó el estado exacto con plazo mientras el fixture retenía
  la limpieza. Ambas correcciones pasaron en la CI final.
  [Primer intento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42684971657) ·
  [Diagnóstico Swift](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42686196353/job/129393751973)
- **Cerrado para el repositorio admitido**. `github_publish`, punto 9
  (A-64). OpenClaw `1e3ff30`, selecciones REA OC-38K y OC-38L de once
  fuentes. Jarvis crea ramas y publica archivos seleccionados con HEAD
  local, manifiesto y destino remoto exactos. Puede continuar una PR del
  mismo repositorio, cambiar o incorporar su base, editarla, pedir revisión,
  enlazar evidencia de un commit, marcarla lista, cerrarla o fusionarla.
  Cada efecto exige aprobación nueva. La recepción HTTP 202 y un efecto
  incierto quedan diferenciados del resultado confirmado.
  [Alcance y evidencia REA](PHASE_A_PRODUCT_COORDINATION.md#publicación-local-y-pr-existentes)
- **Validación de `github_publish`**. CI de `a6e155a929b9a824d81d36577e37c757fa1b9f73`
  aprobada. Python registró 4.525 aprobados y 48 omitidos en Ubuntu y
  4.572 aprobados y uno omitido en macOS. Swift registró 778 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. Las escrituras se probaron con GitHub sintético.
  Git real verificó selección, exclusión de ignorados y conservación del
  índice y HEAD. A-64 conserva pendiente la cualificación real de las
  acciones nuevas, la adopción automática, los forks y los adjuntos nativos.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42710087009)
- **Ajuste de CI**. Ubuntu detectó en `c18e16e` que `git check-ignore`
  rechaza `--literal-pathspecs`. `a6e155a` usa una ruta relativa explícita
  y verifica también que un archivo ignorado se rechace con Git real.
  [Primer intento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42708199917/job/129470504465)
- **Cerrado para destinos admitidos de Telegram**. `message`, punto 10.
  OpenClaw `1e3ff30`, selecciones estáticas REA OC-38M y OC-38N de once
  fuentes. Jarvis lista destinos y mensajes observados con referencias
  opacas. El dueño puede revisar hasta ocho temas adicionales de sólo
  salida por ruta de supergrupo con tema. `message` permite enviar texto
  y adjuntos, responder, publicar encuestas anónimas, editar, borrar,
  reaccionar, fijar y desfijar. Cada acción requiere aprobación nueva y
  revalida bot, ruta, tema y los argumentos revisados antes del efecto.
  Los acuses son externos y el canal se pausa si un efecto queda incierto.
  [Alcance y evidencia REA](PHASE_A_TELEGRAM_VOICE_MEDIA.md#acciones-y-destinos-de-message)
- **Validación de `message`**. CI de `034cfd927bfdf5db0bca92b1dd6c8ce01b1604ea`
  aprobada. Python registró 4.575 aprobados y 48 omitidos en Ubuntu y
  4.622 aprobados y uno omitido en macOS. Swift registró 782 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. La selección local supervisada pasó 76 casos
  con un pico de 3,7 MiB y limpieza confirmada. Los perfiles sintéticos
  cubren enlace del supergrupo, aislamiento de temas, aprobación exacta,
  cambio de adjunto tras aprobar y acuse incierto. A-48/A-49 conservan
  pendiente la cualificación de las acciones nuevas con un bot real.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42715228684)
- **Cerrado para nodos Mac vinculados**. `nodes`, punto 11. OpenClaw
  `1e3ff30`, selecciones estáticas REA OC-38O/P con 14 lecturas de fuentes.
  `node_describe.device_targets` publica destinos por comando ligados al
  chat y a la conexión. `nodes` habilita una foto, un cuadro de pantalla,
  una lectura de ubicación y el envío y la recepción de un archivo de
  hasta 96 KiB. El chat y el nodo aprueban por separado. La comprobación
  firmada posterior a ambas decisiones entrega los bytes salientes,
  verifica la huella y conserva los archivos existentes. Las imágenes
  entran como adjuntos del chat. El dueño puede guardar el archivo
  recibido desde el recibo del nodo.
  [Alcance y evidencia REA](PHASE_A_REMOTE_NODES.md#cámara-pantalla-ubicación-y-archivos-desde-el-chat)
- **Validación de `nodes`**. CI de `17bf1c5b277e48444722ace602863d4f9b66a3e7`
  aprobada. Python registró 4.598 aprobados y 48 omitidos en Ubuntu y
  4.645 aprobados y uno omitido en macOS. Swift registró 787 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. La selección focal supervisada pasó 59 casos
  con un pico de 3,8 MiB y limpieza confirmada. La prueba sintética usó
  IPC firmado y TLS con huella fijada para comprobar ambas decisiones,
  revocación, caducidad, aislamiento y custodia. A-51/A-52/A-53 conservan
  pendiente la comprobación de TCC y efectos físicos entre dos Macs.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42720462855)
- **Cerrado para el asistente propio**. `openclaw`, punto 12 del cruce.
  OpenClaw `1e3ff30`, selecciones estáticas REA OC-38Q/R con 12 lecturas
  de fuentes. `jarvis_setup` orienta desde el chat local del dueño.
  En Mantenimiento, el asistente revisa y cambia la carpeta
  predeterminada con aprobación del cliente firmante y comprobación de
  la identidad física y la revisión de configuración. El diagnóstico
  usa Doctor y guía hacia las reparaciones de Recuperación. Cada
  reparación admitida genera una copia nueva y conserva el original.
  [Alcance y evidencia REA](PHASE_A_SYSTEM_ASSISTANT.md)
- **Validación del asistente**. CI de `14d22054022e6bf072d5c0904cc98dbc68c07912`
  aprobada. Python registró 4.613 aprobados y 48 omitidos en Ubuntu y
  4.660 aprobados y uno omitido en macOS. Swift registró 792 casos, una
  omisión y cero fallos. Pasaron el bundle autocontenido y la instalación
  aislada de wheel y sdist. La selección focal de la revisión final
  pasó 73 casos con un pico de 9,7 MiB y limpieza confirmada. Los
  perfiles sintéticos comprobaron rechazo, caducidad, revocación,
  sustitución de carpeta, cambio concurrente de configuración,
  publicación incierta sin reintento y verificación de la copia reparada.
  A-69 conserva pendiente la prueba de primera instalación con cuenta real.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42729219951)
- **Ajuste de CI**. En `7a3a0fb` las cinco pruebas Swift del asistente
  pasaron y la prueba de actualización y rollback falló. El fixture
  incluyó una aprobación temporal en el manifiesto de recibos
  durables. `14d2205` usa el catálogo del journal durable y añade
  una prueba de exclusión de la aprobación temporal.
  [Diagnóstico del primer intento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42727443941/job/129536599168)
- **Cerrado para un PDF de URL pública directa**. `pdf`, punto 13.
  OpenClaw `1e3ff30`, selecciones estáticas REA OC-38S/T con 11 lecturas
  de fuentes. `pdf` descarga hasta 16 MiB mediante un GET HTTPS con
  DNS público y TLS fijado a la dirección admitida y al nombre revisado.
  Rechaza consultas, redirecciones, respuestas parciales y MIME ajeno.
  El adjunto conserva la URL aprobada y el SHA-256 en el chat de origen.
  `media_inspect` exige otra aprobación para leer texto o preparar las
  vistas de páginas. Los resultados conservan su condición de externos.
  [Alcance y evidencia REA](PHASE_A_PUBLIC_PDF.md)
- **Validación de `pdf`**. CI de `d1e1e8dd3aeecf4416c4157a91406a39a18b2108`
  aprobada. Python registró 4.658 aprobados y 48 omitidos en Ubuntu y
  4.705 aprobados y uno omitido en macOS. Swift registró 796 casos,
  una omisión y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada de wheel y sdist. La selección focal supervisada
  pasó 61 casos con un pico de 3,7 MiB y limpieza confirmada. Los
  fixtures cubren TLS local, direcciones privadas, redirección,
  procedencia, aislamiento, cancelación, revocación y la inspección
  firmada por separado. A-56/A-58 conservan la cualificación con un PDF
  público real y la lectura nativa en otros proveedores.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42734361058)
- **Cerrado para el catálogo y las extensiones declarativas de Jarvis**.
  `plugins`, punto 14. OpenClaw `1e3ff30`, lotes estáticos REA OC-38U/V.
  Jarvis pide revisiones separadas para consultar el catálogo público,
  descargar una versión ZIP o TAR del mismo origen y aplicarla. Fija el
  SHA-256 del catálogo y del archivo, conserva su procedencia y permite
  instalar, actualizar, configurar por agente, revertir y retirar. Las
  habilidades, prompts, hooks y descriptores MCP se pueden desactivar por
  separado. Los servidores MCP autorizados aparte conservan su propia
  revocación. [Alcance y evidencia REA](PHASE_A_PLUGIN_CATALOG.md)
- **Validación de `plugins`**. CI de `8d3c29b8ddce57a60551bfab02945068ebce5a23`
  aprobada. Python registró 4.719 aprobados y 48 omitidos en Ubuntu y
  4.766 aprobados y uno omitido en macOS. Swift registró 799 casos,
  una omisión y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada de wheel y sdist. Las selecciones focales iniciales
  pasaron 90 y 31 casos. La selección posterior al ajuste TAR pasó 72,
  con un pico de 4,0 MiB y limpieza confirmada. La primera ejecución
  detectó que Python 3.11.18 en Ubuntu evitaba el filtro de cabeceras
  extendidas. El ajuste comprueba el tipo antes de invocar el lector TAR
  y añade casos con la cabecera extendida después de una entrada regular.
  [CI aprobada](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42742618074) ·
  [Diagnóstico del primer intento](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42741315046/job/129582773444)
- **Límites de `plugins`**. La cualificación usó TLS y perfiles sintéticos.
  Quedan abiertos el recorrido con un catálogo público real y la equivalencia
  amplia de A-42/A-43, que incluye ClawHub, npm y extensiones ejecutables.
- **Cerrado para enlaces HTTP locales por chat**. `portal`, punto 15.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-38W/X. Jarvis abre,
  lista y cierra enlaces temporales a un puerto y una ruta exactos
  de `127.0.0.1`. La apertura y el cierre requieren revisión.
  El panel nativo recupera la URL privada sólo por acción explícita
  del dueño en el chat de origen. El plazo de 15 a 900 segundos,
  la revocación, el archivado y el borrado cierran las conexiones
  de ese enlace. El servicio de origen y los otros enlaces siguen
  funcionando. [Alcance y evidencia REA](PHASE_A_PORTAL.md)
- **Validación de `portal`**. CI de `1c0b827e4df36e66b3ee6282516acf1b8909662d`
  aprobada. Python registró 4.783 aprobados y 48 omitidos en Ubuntu y
  4.830 aprobados y uno omitido en macOS. Swift registró 805 casos,
  una omisión y cero fallos, con los seis casos de portales aprobados.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 73 casos, con un pico de 3,6 MiB
  y limpieza confirmada. Los fixtures usaron sockets de loopback,
  IPC firmado, sesiones y servicios sintéticos.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42746045261)
- **Límites de `portal`**. La cualificación amplia de A-62 y los recorridos
  con navegador y servicios reales, WebSocket, subrecursos, LAN e
  ingress o nodos remotos quedan abiertos.
- **Cerrado para dos paneles y superficies nativas**. `screen`, punto 16.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-38Y/Z. Jarvis puede dividir
  a la derecha o abajo, enfocar ambos paneles, cerrar el secundario y
  navegar a sesiones admitidas. El secundario es de lectura. El principal
  conserva el compositor y deja las ejecuciones anteriores en su chat.
  La barra de sesiones, Procesos, navegador, escritorio y Portales se
  pueden mostrar u ocultar. El trabajador firmado exige la ventana
  activa, la sesión de origen, la revisión exacta y aprobación de un uso.
  El acuse comprueba el estado del controlador nativo.
  [Alcance y evidencia REA](PHASE_A_SCREEN.md)
- **Validación de `screen`**. CI de `11855d945ac79a70c3e792ffb8520a55fca8426a`
  aprobada. Python registró 4.807 aprobados y 48 omitidos en Ubuntu y
  4.854 aprobados y uno omitido en macOS. Swift registró 814 casos,
  una omisión y cero fallos, con los nueve casos nuevos aprobados.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. El focal final pasó 35 casos con un pico de 3,4 MiB y limpieza
  confirmada. En la primera CI falló un caso de Telegram que intentaba
  observar el enlace dentro de 120 ms. El ajuste de prueba avanza
  el reloj monotónico tras observar el estado y conserva las
  comprobaciones de expiración.
  [CI aprobada](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42751979577) ·
  [Diagnóstico de la primera ejecución](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42749709513/job/129610281499)
- **Límites de `screen`**. Se verificaron IPC, permisos y estado nativo
  con fixtures. Quedan pendientes el recorrido visual real, las
  disposiciones de más paneles y la equivalencia amplia de A-60.
- **Cerrado para la bóveda local y dos adaptadores**. `secrets`, punto 17.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39A/B. Jarvis guarda
  credenciales cifradas por perfil, comienza bloqueado y separa la
  revisión de escritura de la revisión para conectar. El modelo recibe
  referencias opacas y metadatos. GitHub y Telegram resuelven cada
  referencia dentro del adaptador para el repositorio o bot revisado.
  Bloquear, rotar y revocar invalidan las autorizaciones asociadas.
  [Alcance y evidencia REA](PHASE_A_SECRETS.md)
- **Validación de `secrets`**. CI de `c0be625493d4046a355582294b6c92a8fda008ed`
  aprobada. Python registró 4.839 aprobados y 48 omitidos en Ubuntu y
  4.886 aprobados y uno omitido en macOS. Swift registró 822 casos,
  una omisión y cero fallos, con los ocho casos de la bóveda aprobados.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 41 casos con un pico de 3,5 MiB y
  limpieza confirmada. Se verificaron el reinicio bloqueado, el rechazo
  de destinos y la revocación antes del despacho.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42758351599)
- **Límites de `secrets`**. Se usaron credenciales y transportes
  sintéticos. Quedan abiertos la comprobación con cuentas reales,
  el Llavero de macOS, los orígenes `env`, `file` y `exec`, la salida
  genérica y la equivalencia productiva amplia de A-38. La revocación
  retira la autorización local y la credencial conserva su ciclo en
  el emisor.
- **Cerrado para fijación y grupos en lote y asignación de responsabilidad**.
  `sessions`, punto 18. OpenClaw `1e3ff30`, lotes estáticos REA OC-39C/D.
  Desde un chat privado durable del dueño, Jarvis pide aprobación nueva
  para consultar metadatos del mismo espacio y aplicar cambios a hasta
  ocho chats inactivos. El lote comprueba títulos y revisiones exactos y
  se confirma en una transacción. El catálogo permite crear, renombrar
  y eliminar grupos sin borrar sesiones. La responsabilidad se puede
  asignar a un cliente local admitido o a un agente configurado. El
  acceso y la membresía conservan sus permisos.
  [Alcance y evidencia REA](PHASE_A_SESSIONS.md)
- **Validación de `sessions`**. CI de `4b98ce67c6978fdf5b4ee58f3c3204dc06ceaed0`
  aprobada. Python registró 4.863 aprobados y 48 omitidos en Ubuntu y
  4.910 aprobados y uno omitido en macOS. Swift registró 829 casos,
  una omisión y cero fallos, con las siete revisiones nuevas aprobadas.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 86 casos, con un pico de 14,4 MiB y
  limpieza confirmada. Cubrió rechazo, cancelación, cambios concurrentes,
  aislamiento y recuperación inerte con respaldos de coordinación v1/v2.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42823735525)
- **Límites de `sessions`**. Se usó un proveedor sintético con clientes
  firmados. Quedan pendientes el recorrido con Codex real, los demás
  campos de configuración y el orden y los valores predeterminados del
  catálogo de referencia. El almacén anterior se abre y migra a v2.
  Un ejecutable anterior requiere una copia de coordinación compatible.
- **Cerrado para turnos vinculados entre chats privados**. `sessions_send`,
  punto 19. OpenClaw `1e3ff30`, lotes estáticos REA OC-39E/F. Jarvis
  inicia un turno sin herramientas, guía un turno activo exacto o abre
  un sucesor de un envío ya asentado. La reanudación consume ese
  antecedente una vez. Cada llamada exige aprobación nueva. El registro
  vincula el envío con origen, destino y ejecución, separa el acuse de
  guía de la respuesta y conserva los resultados inciertos sin repetirlos.
  El plazo de hasta 30 segundos permite cancelar el turno iniciado por
  el envío. Un turno preexistente conserva su control independiente.
  [Alcance y evidencia REA](PHASE_A_SESSIONS_SEND.md)
- **Validación de `sessions_send`**. CI de `6f4f59960cce89df1aa02d3bb6a8ae9714493120`
  aprobada. Python registró 4.882 aprobados y 48 omitidos en Ubuntu y
  4.929 aprobados y uno omitido en macOS. Swift registró 834 casos,
  una omisión y cero fallos. Pasaron el bundle autocontenido y la
  instalación aislada de wheel y sdist. La selección focal pasó 50 casos
  con un pico de 5 MiB y limpieza confirmada. Cubrió aislamiento,
  rechazo, destino obsoleto, reanudación única, cancelación, plazo y
  revocación mientras la escritura al proveedor esperaba.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42829585609)
- **Límites de `sessions_send`**. Se usaron clientes firmados y un
  proveedor sintético. La continuación parte de una ejecución asentada.
  Quedan abiertas la pausa del proveedor, la cualificación con Codex
  real y los destinos externos.
- **Cerrado para la cesión y continuación entre chats privados**.
  `sessions_yield`, punto 20. OpenClaw `1e3ff30`, lotes estáticos REA
  OC-39G/H. Jarvis congela el contexto textual del chat, la entrada
  original, las correcciones aceptadas y los metadatos de efectos.
  Termina el turno cuando el proveedor confirma la interrupción exacta.
  El recibo nativo identifica la cesión y el chat autorizado. Ese chat
  puede consumirla una vez, tras aprobación nueva, y abrir un sucesor
  sin herramientas en el chat que cedió. Se conserva el resultado de la
  ejecución exacta. El origen y el controlador se revalidan junto con el
  plazo y el corte de contexto. [Alcance y evidencia REA](PHASE_A_SESSIONS_YIELD.md)
- **Validación de `sessions_yield`**. CI de `113b6f1bd80cd5b6767e11efc255bfe93c90fe26`
  aprobada. Python registró 4.914 aprobados y 48 omitidos en Ubuntu y
  4.961 aprobados y uno omitido en macOS. Swift registró 838 casos, una
  omisión y cero fallos, con los cuatro casos nuevos aprobados. Pasaron
  el bundle autocontenido y la instalación aislada de wheel y sdist.
  La selección focal pasó 60 casos, con un pico de 4,6 MiB y limpieza
  confirmada. Cubrió cierre exacto, acuse sin cierre, cancelación,
  aislamiento, caducidad, reinicio y consumo único. El cliente oficial
  de Jarvis se probó contra un servidor de protocolo sintético.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42836287552)
- **Límites de `sessions_yield`**. La continuación usa un hilo nuevo del
  proveedor con el contexto conservado. Quedan abiertos la suspensión
  del mismo turno remoto, el despertar automático por tareas hijas y
  la comprobación con Codex real.
- **Cerrado para el taller local del agente**. `skill_workshop`, punto 21.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39I/J. Jarvis crea y
  restaura habilidades deshabilitadas, archiva sin borrar sus versiones
  y escribe o retira recursos declarados de texto UTF-8. Cada llamada
  del modelo requiere aprobación nueva. La edición fija agente,
  revisión, huella del manifiesto y huella del recurso. Las versiones
  anteriores conservan la reversión. La biblioteca nativa muestra el
  estado archivado y permite cambiarlo con revisión del dueño.
  [Alcance y evidencia REA](PHASE_A_SKILL_WORKSHOP.md)
- **Validación de `skill_workshop`**. CI de `aa9b70b29a7c8cfe13878ef338d08460c5a64ebd`
  aprobada. Python registró 4.931 aprobados y 48 omitidos en Ubuntu y
  4.978 aprobados y uno omitido en macOS. Swift registró 843 casos, una
  omisión y cero fallos, con los cinco casos nuevos aprobados. Pasaron
  el bundle autocontenido y la instalación aislada de wheel y sdist.
  La selección focal pasó 47 casos con un pico de 4 MiB y limpieza
  confirmada. Cubrió huellas obsoletas, aislamiento, revocación en el
  corte de publicación, pérdida del acuse y reversión del recurso.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42842488844)
- **Límites de `skill_workshop`**. Se usaron clientes firmados y un
  proveedor sintético. Quedan abiertos la cualificación con Codex
  real, la edición de binarios y otros catálogos o carpetas. Los
  registros nuevos requieren un binario compatible para abrirse.
- **Cerrado para coordinación local**. `subagents`, punto 22.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39K/L. Jarvis lista y
  espera hijos directos de un objetivo exacto, dirige su turno activo
  y solicita cancelar un hijo y su rama. Cada llamada exige aprobación
  nueva. La delegación anidada conserva propietario, carpeta, plazo y
  presupuesto y espera los recibos de los nietos. El chat raíz muestra
  sus aprobaciones pendientes. Un acuse de dirección o cancelación
  queda separado del resultado final.
  [Alcance y evidencia REA](PHASE_A_SUBAGENTS.md)
- **Validación de `subagents`**. CI de `222a366aac802433d6c8b7bfcd0c75fc06201e88`
  aprobada. Python registró 4.951 aprobados y 48 omitidos en Ubuntu y
  4.998 aprobados y uno omitido en macOS. Swift registró 848 casos,
  una omisión y cero fallos, incluidos los cinco casos nuevos.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 81 casos con un pico de 4,04 MiB y
  limpieza confirmada. Incluyó aprobación y revocación, aislamiento,
  plazo, cancelación en cascada y pérdida de recibo sin reejecución.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42855155814)
- **Límites de `subagents`**. Dos generaciones locales bajo el origen
  y un objetivo síncrono por hijo elegible. Se usaron clientes
  firmados y un proveedor sintético. La cualificación con Codex real
  y los trabajadores remotos siguen abiertos.
- **Cerrado para temas nativos de perfil**. `theme`, punto 23.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39M/N. Jarvis lista e
  inspecciona temas, importa una definición con paletas clara y oscura
  y permite guardarla o activarla en una sola escritura. La tarjeta
  muestra ambas paletas y el modo, y el cambio requiere una aprobación
  nueva sobre la revisión exacta del perfil. Rechazar la propuesta o
  detectar un conflicto conserva la selección vigente.
  [Alcance y evidencia REA](PHASE_A_THEME.md)
- **Validación de `theme`**. CI de `3b5aad16f1edf09e80015372b2bfd8c2a0cd6c08`
  aprobada. Python registró 4.971 aprobados y 48 omitidos en Ubuntu y
  5.018 aprobados y uno omitido en macOS. Swift registró 854 casos,
  una omisión y cero fallos, incluidos los seis casos nuevos.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 25 casos con un pico de 3,60 MiB y
  limpieza confirmada. Incluyó contraste, alcance, revocación,
  persistencia, revisión obsoleta y guardado sin acuse.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42870552756)
- **Límites de `theme`**. Se usaron clientes firmados y un proveedor
  sintético. Quedan abiertas la comprobación en la app con Codex real
  y la importación desde archivos, URLs y plugins. Los perfiles con
  temas guardados requieren un binario compatible con el campo nuevo.
- **Cerrado para síntesis local y adjunto**. `tts`, punto 24.
  OpenClaw `1e3ff30`, lotes estáticos REA OC-39O/P. Jarvis revisa
  el texto y el idioma exactos, genera WAV PCM16 mono con una voz
  instalada de macOS y verifica formato, tamaño y SHA-256 antes
  de adjuntarlo al chat. La síntesis no reproduce el audio. El dueño
  puede abrir la vista previa o guardar una copia con un nombre nuevo.
  Una publicación incierta conserva su identidad sin repetición y un
  cierre nativo sin confirmar mantiene la custodia hasta la desconexión
  confirmada del trabajador.
  [Alcance y evidencia REA](PHASE_A_TTS.md)
- **Validación de `tts`**. CI de `7d80ff12987b1f586ff76ef404879a72d308278f`
  aprobada. Python registró 4.992 aprobados y 48 omitidos en Ubuntu y
  5.039 aprobados y uno omitido en macOS. Swift registró 861 casos,
  una omisión y cero fallos. Los siete casos nuevos pasaron, incluido
  un WAV generado con una voz Apple instalada en el runner. La primera
  ejecución pasó la síntesis y detectó una expectativa antigua del
  plazo nativo. La revisión final verifica 24 s para las acciones
  ordinarias, 45 s para síntesis y 180 s para inspección de medios.
  Pasaron el bundle autocontenido y la instalación aislada de wheel y
  sdist. La selección focal pasó 22 casos con un pico de 3,58 MiB y
  limpieza confirmada. Incluyó aislamiento, revocación, huellas, cierre
  incierto y pérdida de acuse.
  [Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42879531740)
- **Límites de `tts`**. El WAV generado en CI prueba el sintetizador
  nativo. La coordinación entre cliente y herramienta se probó con
  IPC firmado y un proveedor de modelo sintético. Quedan abiertos el
  recorrido desde Codex real, la escucha física y el envío a canales.
- **Implementado**. `web_search`, punto 25. OpenClaw `1e3ff30`, lotes
  estáticos REA OC-39Q/R. Jarvis ofrece Tavily básico en el chat
  privado y persistente del dueño tras seleccionar una referencia
  en la bóveda. Cada búsqueda requiere aprobación de la consulta,
  el destino y el límite exactos. El recibo conserva títulos, URL
  y extractos como datos externos sin verificar. Un envío incierto
  conserva ese estado y no se repite automáticamente.
  [Alcance y evidencia REA](PHASE_A_WEB_SEARCH.md)
- **Validación focal**. 32 casos aprobados de transporte Tavily,
  IPC firmado y cruce REA. Pico temporal de 3,65 MiB y limpieza
  confirmada. Las suites y el bundle se cualifican en GitHub Actions
  para la revisión exacta.
  [CI de `main`](https://github.com/GuillerJr/AsistenteInteligente/actions/workflows/ci.yml?query=branch%3Amain)
- **Cualificación abierta**. Falta recorrer `web_search` desde Codex
  real con una clave Tavily del dueño en un perfil de prueba y
  comprobar que una fuente del recibo abre el enlace citado.
- **Siguiente**. Reconciliar los 25 puntos con el cruce y la matriz
  de fase A. Separar las cualificaciones reales pendientes, las
  variantes sin implementar y las decisiones del dueño. Continuar
  con el primer recorrido aplicable que siga abierto antes de fase B.

Al avanzar, sustituir este registro por el punto que se pueda retomar:

| Campo | Qué anotar |
| --- | --- |
| Pendiente activo | ID y conducta concreta que falta. |
| Alcance y aceptación | Recorrido que se verificará y resultado observable esperado. |
| Referencia | Revisión, fuente o ID de evidencia REA y dudas abiertas. |
| Implementación | SHA y rutas que contienen el cambio. |
| Validación | SHA y enlace de CI, casos sintéticos, comprobación real y su alcance. |
| Bloqueo o decisión | Dependencia concreta y quién puede resolverla, si corresponde. |
| Próxima acción | Primer paso que puede ejecutar la siguiente sesión. |
