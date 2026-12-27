# Variante propia inspirada en OpenClaw — base limpia

Para continuar, leer el [punto de reanudación](PHASE_A_BACKLOG.md#punto-de-reanudación)
y la [auditoría por familia](OPENCLAW_BASELINE_PARITY.md). El estado de
entrega figura en `delivery_review` dentro de la [matriz](OPENCLAW_BASELINE_PARITY.json).
Los informes de cada incremento conservan sus cifras y pendientes históricos.

## Antecedentes de la base

El [cierre de A-23](REA_OC31_A23_CODEX_USAGE_LIMITS.md#cualificación-de-a-23)
acredita límites de uso en Jarvis con Codex real y revocación durante una
ejecución con el peer sintético de CI. En ese checkpoint hubo 60 familias
parciales, 18 sin implementar y dos cualificadas con límites, A-21 y A-23.

El [seguimiento del motor PDF de OpenClaw](REA_OC26_PDF_ENGINE_FOLLOWUP.md)
completa con REA la parte del plugin extractor que faltaba en OC-26: el código
extrae texto y renderiza páginas para un modelo con visión; no ejecuta el OCR
Apple de Jarvis en ese recorrido. En Jarvis el fallo OCR bloquea también la
imagen aprobada en el contrato anterior. Por decisión posterior del dueño,
la [ruta nueva](PHASE_A_MEDIA_VISUAL.md) ya separa texto embebido y vistas
aprobadas sin OCR Apple. Los casos nativos V e Y acreditan esa ruta con
Codex real para un PNG, dos páginas raster de PDF y tres muestras de vídeo.
La [CI completa de `842e20c`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42423151572)
aprobó Ubuntu y macOS. El [registro visual](PHASE_A_MEDIA_VISUAL.md#caso-nativo-y)
delimita el alcance observado.

Seguimiento del 4 de noviembre: la [CI completa de `46c10a1`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41890910372)
terminó **fallida**, con Swift como único paso fallido. Ubuntu aprobó 4062
pruebas Python (47 omitidas) y macOS 4109. Swift ejecutó 725 casos, una omisión
y siete fallos en cuatro métodos (213,929 s). El bundle y los restantes pasos
no convierten esos fallos en una cualificación aprobada.

La [comparación local con REA](qa/native-media-local-comparison-20261104/REA_SUMMARY.json)
conserva exactamente la misma identidad completa de fuentes: las 26 pruebas
reales pasaron en modo host sin Seatbelt, pero el control con Seatbelt volvió a
fallar con ocho afirmaciones. Ambos conservaron fuentes y cerraron grupo/cuota.
La diferencia observada es del aislamiento agregado local: no identifica una
regla concreta ni la causa de CI. Host mantiene cuota, plazo y recibo, pero
**no confina filesystem, red ni XPC**; no se presenta como sandbox.

El rápido de revisión 3 sí reconoció el marcador en la CI nueva, con callback
sin error y con resultados; el preciso devolvió `objc_missing_error` código 0,
con callback sin error ni resultados. Eso difiere del control Seatbelt físico,
donde el rápido devolvió Vision 8 (`VNErrorNotImplemented`). El Mac/SDK local
27.2 y CI macOS 27.0.1/SDK 27.0 difieren; la causa remota sigue sin atribuirse.
El selector optativo `predeterminado`/`27.2` del workflow focal tenía once
pruebas aprobadas (ocho nuevas). Su ejecución remota 27.2 ya terminó fallida:
macOS 27.0.1, Xcode 27.2 build 27B48, SDK 27.2; 26 casos y siete fallos.
Cambiar sólo el SDK no resolvió el fallo preciso. El comparador admite además
`macos-26` por elección cerrada; 58 casos focales pasaron con cuota y recibo.
La CI principal y la política OCR del producto no se han cambiado.

Pasaron 146 regresiones focales del supervisor en grupos de 89 y 57; los once
casos del selector se registran por separado, con sus propios árboles y recibos.
Son comprobaciones focales, no una suite completa ni aprobación del SHA futuro.
Se mantienen los fallos previos y la concesión IOSurface retirada por ineficaz.

[H](qa/product-background-native-20261104-h/SNAPSHOT.json) ya se ejecutó como
diagnóstico independiente. Un único run terminó conocido, limpio y sin
herramientas; B quedó vacío. El watcher falló su límite agregado: 263.399 frente
a 262.144 bytes. La UI observó inicialmente B vacío/desactivado durante A, pero
luego mostró A seleccionado sin retorno intencional del root; la causa sigue
sin resolver. El cierre GUI a los 492,207 s fue normal: seis identidades conocidas
ausentes, mismo lease libre y un desmontaje sin fuerza, sin señales a la app
ni incidencias registradas.
H **no está cualificado**. El metadato de dos cachés no cambió desde después del
arranque y antes del run; no acredita supresión universal al iniciar.

La [plantilla G](qa/product-background-native-20261104-g-template/SNAPSHOT.json)
permanece **NOEXEC**, sin cambios. Las suites completas siguen en CI y el dueño
autorizó el fallback local focal. En ese checkpoint quedaban abiertas la
cualificación nativa y la dependencia OCR/visión. La fase A sigue abierta y B aplazada: **62 familias
parciales, 18 sin implementar y ninguna completa; REA 50 lotes y 216 rutas**.

Se conservan los antecedentes de `e61c912`/`4d5c3e1`, la compilación fallida
de tests de `e8bb033` y los intentos macOS 26 sin runner de `c41378a`. No se
convierten en resultados aprobados. La última CI completamente verde anterior
sigue siendo la de `2c8259de`; el cambio de SO/SDK requiere cualificación propia.

El incremento de [producto y coordinación avanzada](PHASE_A_PRODUCT_COORDINATION.md)
está implementado y conectado. La [CI completa de `2c8259de`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41842491175)
aprobó 3980 casos Python en Ubuntu (47 omitidos), 4027 en macOS y 710 Swift
(una omisión, cero fallos), paquetes, bundle/helper/EOF y 25 casos nuevos del
exportador nativo. La QA de octubre del artefacto `1b0a7ead` acredita el clic físico OS
confirmado por el dueño y la navegación desde B al chat A; el mismo aviso pasó
de `delivered` revisión 3 a `resumed` revisión 4. Un único run de Codex completó
con limpieza confirmada y cero herramientas. El cierre fue normal, sin señales,
con cuatro identidades conocidas ausentes, el mismo lease libre y ambas cuotas
desmontadas normalmente al primer intento.
El intento sigue parcial: un índice AX inválido y la respuesta rápida dejaron
sin observar B mientras A estaba activo. El nuevo caso independiente E tampoco
cubrió ese paso: el único run real terminó sin la pregunta canónica ni otra
herramienta. Se observaron A/B antes y después. F añadió B desactivado mientras
A seguía activo, tanto en CUA como en IPC firmado, pero el límite del proveedor
interrumpió su cierre; falta un recorrido completo con cierre normal. Se conservan los
fallos `3c35fa0`/`c403ba7` y el intento `4686f25`, cuyo «Ver chat» interno no
acreditaba un clic OS. Clientes, Git, preguntas y paneles conservan sus recorridos
finitos. J5 verificó en la app que B seguía vacío y conservaba sus avisos
apagados mientras Codex esperaba en A y después de responderle. La respuesta
final se vio en A. En Z5 el dueño aprobó en Jarvis una PR real en un repositorio
privado de prueba. GitHub y el recibo durable confirmaron la publicación. La
[revisión OC-28](REA_OC28_PRODUCT_COORDINATION.md) conserva sus fuentes y límites.
Desde el cierre de A-21 (06-11-2026, [plan](PHASE_A_A21_QUALIFICATION_PLAN.md)) la matriz
quedó entonces en **61 familias parciales, 18 sin implementar y una completa (A-21, con límites)**. REA registró **51 lotes y 231 rutas TS/JS únicas** seleccionadas hasta [OC-31](REA_OC31_A23_CODEX_USAGE_LIMITS.md).
La fase A sigue abierta y B aplazada.

La reanudación del 4 de noviembre conserva tres preparaciones fallidas y cerradas
sin abrir la app. La CI exacta aprobó después un artefacto nativo ligero de
7.698.129 bytes, con dependencias externas de desarrollo explícitas. D falló al
admitir los metadatos del proceso y cerró por recuperación GUI; E llegó al modelo
real y salió normalmente, con doce identidades conocidas ausentes, el mismo
lease libre y la cuota desmontada sin fuerza. Sus preferencias observadas no
cierran el caso incompleto de pregunta/aislamiento durante A. El registro
conserva los snapshots saneados de [D](qa/product-background-native-20261104/SNAPSHOT.json)
y [E](qa/product-background-native-20261104-e/SNAPSHOT.json), sin perfiles
ni credenciales. Este paquete de desarrollo no acredita distribución autocontenida.

F identificó crecimiento del catálogo remoto y del repositorio temporal de plugins
del cliente oficial. Se añaden `features.plugins=false` y
`features.remote_plugin=false`, además de `apps=false`, con regresiones en los
peers de autenticación y herramientas. Esta corrección queda pendiente de su CI
exacta y de un caso nativo nuevo; no amplía el presupuesto del F detenido.

El incremento de [distribución autocontenida y servicio residente](PHASE_A_DISTRIBUTION_RESIDENT.md)
incorpora el runtime base completo, verificación del manifiesto cuyo pin está en
Info.plist firmado, preparación offline del modelo y arranque optativo de la app
en la sesión del usuario. La [CI exacta de `29b730c`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41069453178)
aprobó suites, paquete, traslado y cierre por EOF; el
[registro detallado](PHASE_A_DISTRIBUTION_RESIDENT_QUALIFICATION.json) conserva la
cualificación nativa aprobada con ChatGPT real, residencia al cerrar ventanas y salida sin procesos retenidos. No se registró un Login Item real ni se probó
macOS 14. Developer ID/notarización y actualización pública siguen pendientes;
los servidores MCP externos pueden necesitar sus propios programas y runtimes.
Este avance no completa la fase A ni adelanta B.

El [incremento de automatización](PHASE_A_AUTOMATION.md) está cualificado en
su alcance elegido: cron/heartbeat/wake, eventos, webhook HMAC loopback y flujos
con checkpoints. Los recorridos nativos y cierre del bundle d474 se relacionan
con el producto idéntico de 1481983; su [CI exacta](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/40877800263) pasó completa.
El [registro](PHASE_A_AUTOMATION_QUALIFICATION.json) y el
[cierre](PHASE_A_AUTOMATION_CLOSEOUT.md) conservan los fallos anteriores.
REA mantiene 45 lotes y 171 rutas TS/JS seleccionadas; no es revisión exhaustiva.
La matriz conserva 54 familias parciales y 26 sin implementar: este cierre no
completa la fase A ni inicia B.

Dentro de **Telegram, voz, documentos y multimedia**, el incremento elegido de
documentos y medios locales está cualificado al checkpoint
[450621f](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/40951214228):
CI completa, corpus finito con Codex real, rechazos de PDF cifrado/tamaño excesivo,
retirada y reproductor nativo con pausa, búsqueda, dos salidas físicas observadas
y desconexión sin fallback. Se conservan el OCR fallido de una tipografía y su
positivo legible; el vídeo declara sus muestras, no análisis universal. El
[registro integrado](PHASE_A_TELEGRAM_VOICE_MEDIA_QUALIFICATION.json) conserva
fuentes, huellas, límites y fallos anteriores.

El [incremento conjunto elegido](PHASE_A_TELEGRAM_VOICE_MEDIA.md) está
cualificado en su alcance finito de Telegram, voz local, documentos y multimedia.
Telegram acreditó el recorrido privado controlado A/B: envío como notas nativas,
reingreso con secuencias 3/4 y huellas coincidentes, selección de la última y una
única inspección aprobada con «73», su cita temporal y respuesta correlacionada.
El oráculo final pasó ocho comprobaciones. Los fallos de fidelidad de las notas
ambientales del grupo se conservan; el éxito privado no los cualifica.
Wake en 450621f no produjo el resultado esperado;
la causa del origen/prefijo sigue sin establecerse. Talk acreditó tres turnos
conocidos, las respuestas «4» y «6» audibles, cero herramientas y entrada/salida
inactivas tras detenerse; no cierra la activación por frase.
La [CI completa de `9d4edfb`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/40982348625)
aprobó 3526 casos Python en Ubuntu (46 omitidos), 3572 en macOS y 634 Swift
(uno omitido, cero fallos), bundle/helper, paquetes y smoke. Incluye el oráculo de
recuperación corregido y el diagnóstico de wake ligado a su chat. Wake controlado
conservó el borrador, retiró el prefijo y añadió sólo «el marcador es 42.» sin
crear mensajes; el cambio de chat ocultó el diagnóstico ajeno. Se conservan el
caso de dos menciones que el dueño confirmó y el fallo histórico 450, cuya causa
no se establece retroactivamente.
La copia 9d terminó con Salir antes del plazo; supervisor cero, sin señales,
siete identidades ausentes y mismo lease libre. El pico observado fue 384,56 MiB
del nuevo presupuesto de 448 MiB, sin ampliar el recorrido 450 de 384 MiB. Una
instancia sintética adicional observada tras otra consulta de interfaz se cerró
y reconcilió por separado; el mecanismo interno exacto de apertura no está trazado.
Se conservan el intento incierto de LaunchServices y el cierre por plazo de 450,
sin presentarlo como Salir normal. Este cierre no acredita cobertura universal,
la fidelidad de las notas ambientales fallidas del grupo ni toda la familia amplia.
La matriz mantiene 54 familias parciales y 26 sin implementar; la fase A sigue
abierta y la fase B continúa aplazada.

Decisión del dueño, 24-10-2026: construir la nueva variante de Jarvis **en este
repositorio**, con implementación propia y arquitectura informada por el estudio
de OpenClaw. El clon externo es material de referencia. El producto nuevo no será
un fork ni una personalización de ese clon y no requerirá ejecutar OpenClaw.

El dueño precisó el orden: **fase A, variante completa funcional de OpenClaw con el nombre Jarvis;
fase B posterior, mejoras y herramientas adicionales de Jarvis**. El inventario de Jarvis preserva el alcance de
esa segunda fase y no autoriza adelantar su integración. Las herramientas, memoria, audio, nodos y canales que ya pertenecen a la base
OpenClaw se incluyen en A. Coincidir con un módulo histórico no las desplaza a B.
La [matriz de paridad](OPENCLAW_BASELINE_PARITY.md) sustituye el alcance reducido
del primer prototipo. Un chat funcional no cierra esta fase.

El árbol anterior fue retirado por petición del dueño. Ver [inicio limpio](CLEAN_START.md).
Los inventarios históricos están congelados; el código previo vive en Git.

Desde el 27-10-2026 las suites completas se cualifican en CI remota por elección
del dueño. Las comprobaciones locales requieren selección y presupuesto; los
hooks verifican fuentes e identidad sin repetir suites ni builds completos.
Ver [límites de pruebas y evidencia](TEST_RESOURCE_LIMITS.md).

El [bloque de memoria local](PHASE_A_MEMORY_INTELLIGENCE.md) añade MiniLM CPU,
búsqueda semántica/combinada, indexación de notas aprobadas y contexto por turno.
Su [registro de cualificación](PHASE_A_MEMORY_QUALIFICATION.json) conserva
intentos fallidos, pruebas con pesos reales y el recorrido nativo con ChatGPT.

El [bloque de MCP y extensiones](PHASE_A_MCP_EXTENSIONS.md) conecta transportes
HTTP/SSE, OAuth, recursos/prompts, Apps, relay, paquetes propios y versiones de
skills. Conserva separados implementación, pruebas focales y cualificación nativa.
El incremento elegido está cualificado (`qualified_selected_increment`): OAuth, SSE, servidor público, App/puente/retiro, relay independiente y versiones
de plugins/skills tienen oráculos separados. El [registro saneado](PHASE_A_MCP_EXTENSIONS_QUALIFICATION.json)
y el [cierre narrativo](PHASE_A_MCP_EXTENSIONS_CLOSEOUT.md) conservan CI, hashes,
fallos históricos y límites. La matriz actual, incluido el reproductor de medios, mantiene 54 familias
parciales, 26 sin implementar y ninguna familia amplia completa; la fase A sigue abierta y B no ha comenzado.

Se conservan el nombre de producto Jarvis, los identificadores técnicos `jarvis`,
la interfaz en español y las reglas de privacidad/aprobación. La primera conexión
de inferencia continúa siendo Codex con ChatGPT; NVIDIA está retirado del producto.
El cliente de la fase A será una app nativa de macOS en SwiftUI, con ventana propia,
Dock, barra de menús y atajo. Ver [contrato de escritorio](DESKTOP_APP.md).

## Registro que evita perder capacidades

| Registro | Contenido y límite |
| --- | --- |
| [Inventario backend](JARVIS_BACKEND_INVENTORY.md) | Dominios Python, herramientas fijas y dinámicas, canales, dispositivos, memoria, seguridad, CLI e integraciones. La presencia de código no demuestra configuración ni funcionamiento real. |
| [Inventario nativo](JARVIS_NATIVE_INVENTORY.md) | Módulos SwiftUI, productos SwiftPM, contratos, recursos, distribución, TCC, permisos y recorridos de paridad. |
| [Snapshot de declaraciones](JARVIS_DECLARATIONS.json) | Censo histórico con hashes y sitios AST de `ToolDefinition`; no describe herramientas activas en la base limpia y no se regenera en su lugar. |
| [Inventario OpenClaw](OPENCLAW_TREE_INVENTORY.json) | Identidad del árbol Git y recuento de todos sus archivos y ámbitos. Inventariar no significa revisar su código. |
| [Cobertura REA](REA_COVERAGE.json) | Partes examinadas, fuentes exactas, Evidence IDs, límites, incógnitas y partes pendientes. La cobertura global permanece parcial. |
| [Referencia de comportamiento](OPENCLAW_BEHAVIORAL_REFERENCE.md) | Observaciones trazables y contratos propios que orientan el diseño. No incorpora implementación de OpenClaw. |

Las capacidades heredadas no se borran de estos registros al cambiar de arquitectura.
Cada una necesita una decisión explícita: reconstruir, integrar, conservar tras
auditoría, dejar pendiente de configuración o retirar con motivo documentado. Un
estado «pendiente» nunca se presenta como función disponible.

Los snapshots históricos se conservan sin sobrescribir. Para generar un inventario
de investigación nuevo en una salida distinta, sin consultar credenciales ni historial:

```bash
.venv/bin/python script/research_inventory.py \
  --reference-root /ruta/al/material-de-referencia-openclaw \
  --output-directory /private/tmp/inventario-referencia-nuevo
```

## Arquitectura de la fase A

```mermaid
flowchart TD
    UI[App propia macOS: SwiftUI, ventana, Dock y barra] --> API[API propia y eventos tipados]
    API --> CORE[Núcleo propio: sesiones y ejecuciones]
    CORE --> MODEL[Conexión elegida: Codex con ChatGPT]
    CORE --> POLICY[Autoridad única de autorización]
    POLICY --> TOOLS[Contratos genéricos de herramientas y extensiones]
    TOOLS --> VERIFY[Recibos y resultados explícitos]
    CORE --> STATE[Persistencia y estado propios]
    VERIFY --> CORE
```

El núcleo decide el siguiente paso con un catálogo explícito. El modelo propone;
una única autoridad valida y autoriza el efecto. La interfaz, los proveedores y
los adaptadores no tienen rutas alternativas para eludir esa autoridad.

El diseño separa:

1. **Sesión:** identidad, contexto, modo plan y condición temporal. Una sesión
   temporal no adquiere persistencia ni memoria implícitas.
2. **Ejecución:** identificador, secuencia de eventos, presupuesto, estado visible y
   señal de asentamiento. Cancelar entrega un recibo; la limpieza puede continuar.
3. **Propuesta:** nombre ofrecido, argumentos validados y snapshot canónico. Una
   aprobación pertenece a esa propuesta exacta, conversación y ejecución.
4. **Efecto:** el adaptador ejecuta con señal de cancelación; la autoridad revalida
   permiso y parámetros inmediatamente antes de actuar.
5. **Resultado:** éxito técnico y resultado verificado son campos distintos.
   Un texto del modelo nunca prueba que una app cambió o una herramienta actuó.
6. **Recursos:** propietario y cierre de cada transporte, tarea, conexión MCP,
   observación y flujo de audio. La siguiente ejecución de una sesión espera que
   termine la limpieza anterior.

Estos contratos son decisiones propias. Se contrastan con la referencia mediante
especificaciones y pruebas, sin trasladar implementaciones ni recursos del proyecto externo.

## Primer núcleo ejecutable e integración de desarrollo

`src/jarvis_core/runtime.py` (`AgentRuntime`) contiene el prototipo propio del ciclo de ejecución.
Sus pruebas usan proveedores, herramientas y decisiones sintéticos. No tiene
acceso a la cuenta del dueño, TCC, herramientas del Mac ni datos personales.
Ahora se integra en el servicio propio `jarvis_core.service`, con SQLite, IPC
y Codex oficial. La app de desarrollo SwiftUI es nueva. Ninguno de esos hechos
acredita por sí solo una base completa ni cambia la app instalada del dueño.
Ver [verificación del recorrido inicial](BASELINE_VERTICAL_SLICE.md).
El siguiente bloque conecta herramientas, decisiones por operación, memoria local
y MCP a ese recorrido; su [registro](PHASE_A_TOOLS_MEMORY_MCP.md) distingue pruebas
de contrato, verificación con Codex y capacidades que siguen pendientes.

La [continuación de canales, voz local y web](PHASE_A_CHANNELS_VOICE_WEB.md) y su
[registro de cualificación](PHASE_A_CHANNELS_VOICE_WEB_QUALIFICATION.json) separan
controles previos, ajustes posteriores y recorridos reales todavía pendientes.
No declaran completa la fase A ni sustituyen la instalación anterior.

El [bloque de recuperación y diagnóstico](PHASE_A_RECOVERY.md) añade revisiones
del host, respaldo portátil, preparación de un perfil restaurado desarmado e
inspección sin reparación. Distingue los contratos y pruebas de la cualificación
en la app y de la distribución todavía pendiente en aquel checkpoint.
La [partición OC-18](REA_PART18_SUMMARY.json) continúa la lectura de adquisición
SQLite privada y limpieza retenida. Su [contrato propio WAL](PHASE_A_COLD_WAL_CONTRACT.md)
tiene un [primer incremento implementado](PHASE_A_WAL_RECOVERY.md) para respaldo y
diagnóstico de familias compatibles, con fuentes intactas. Su recorrido acotado
de respaldo y restauración GUI tiene evidencia independiente separada.

La [continuación de recuperación](PHASE_A_RECOVERY_COMPLETION.md) implementa seis
bloques: variantes WAL ausente/vacío/cabecera, journals SQLite compatibles,
archivos/artefactos de workspace, reparación FTS y de prefijo WAL, actualización
y rollback locales. Los motores y el host tienen pruebas con SQLite, archivos,
procesos y decisiones sintéticos. El [registro de cualificación](PHASE_A_RECOVERY_COMPLETION_QUALIFICATION.json)
acredita copia/restauración de archivos, respaldo con journal caliente, reparación
FTS/restauración e instalación/actualización/rollback con decisiones del dueño,
datos sintéticos y comprobaciones independientes. La v1 recuperada arrancó con su
pareja app/Python y cerró correctamente, sin cuenta conectada. Pasaron 2297 pruebas
Python, 249 Swift y controles de paquetes/bundle; las variantes y negativos no
repetidos en GUI conservan su límite explícito.
La reparación publica otra copia; la actualización conserva el perfil y exige
una copia verificada actual y esquemas compatibles. El arranque explícito valida
la pareja app/Python de un mismo CURRENT y los esquemas fríos; no admite un
perfil restaurado ni invierte migraciones de datos.

El [cierre nativo posterior](PHASE_A_RECOVERY_NATIVE_CLOSEOUT.md) completa los
puntos de variantes y negativas solicitados: 16 revisiones de la matriz finita y
tres rechazos desde la interfaz, publicaciones IPC con oráculos independientes
y prefijos publicados/restaurados en perfiles sintéticos con decisiones reales
y delegadas. El modo explícito `--recovery-only` evita consumir los WAL/journals
durante la carga automática de conversaciones y tareas. Se corrigieron la
localización y caducidad de las tarjetas, la prioridad entre operaciones y la
retirada de tickets tras perder el servicio. La [investigación de arranque](PHASE_A_STARTUP_ISOLATION.md)
acredita reproducciones controladas y aislamiento del intérprete elegido.
Estos recorridos no atribuyen retrospectivamente una causa de sistema precisa
al incidente histórico ni acreditan un canal de distribución completo.

La [continuación de activación, memoria y canales](PHASE_A_RECONCILIATION_CLOSEOUT.md)
amplía la copia de ámbitos a WAL/journals íntegros y añade reconciliación local
de rutas Telegram con la autoridad central. Habilitar o revocar una ruta conserva
su sesión e historia; no conecta el bot ni restaura permisos. La activación del canal
exige después un claim fresco del chat por nonce, con prueba sólo en RAM y
validación de conexión, ruta, agente y workspace. Se descarta el primer segundo
parcial de entrada para impedir consumir mensajes anteriores al arranque.
Las regresiones de activación amplían los negativos; la interfaz comprueba el
plazo de revisión además del ticket. Se registran 14 casos nativos, reinicios
desconectados, 2402 pruebas Python y 305 Swift aprobadas. La evidencia conserva
los fallos previos y sus correcciones. Los hooks vuelven a comprobar el árbol
congelado al publicar; las cifras anteriores siguen siendo checkpoints históricos.

Este canal `development` utiliza Python y Codex oficial externos. No acredita
autenticidad completa, distribución autocontenida, Developer ID, notarización o
canal remoto firmado. La instalación personal anterior permanece independiente.
El [cierre de núcleo y sesiones](PHASE_A_CORE_CLOSEOUT.md) añade identidad local
Ed25519 con admisión/revocación, recuperación del servicio sin reconexión ni
replay, compactación conservadora, ramas con CAS y recibos durables, objetivos
de hasta cuatro hijos y presupuestos, cola y corrección de turno exacto. Todos
tienen controles SwiftUI y pruebas Python/Swift integradas. Se comprobaron nueve
decisiones nativas delegadas, escritura hija por hash, recuperación con
Mantenimiento abierto y persistencia tras reabrir la app, usando sólo un perfil
y un peer de modelo sintéticos. Los controles integrados incluyen 2540 pruebas
Python y 332 Swift. Esto no repite la inferencia autenticada del recorrido inicial.
La CI inicial descubrió un fallo del smoke con caché nueva; el guard usa ahora
directamente el lock offline y tiene cuatro regresiones causales, sin alterar
las fuentes productivas ya cualificadas. El cierre conserva ese fallo y su corrección.

La investigación [OC-21A](REA_PART21A_CORE_SERVICE.json),
[OC-21B](REA_PART21B_SUMMARY.json) y [OC-21C](REA_PART21C_SUMMARY.json)
dejó el checkpoint de núcleo en 23 lotes y 90 fuentes TS/JS seleccionadas.
El [checkpoint de herramientas del Mac y navegador](PHASE_A_MAC_BROWSER_CLOSEOUT.md)
añade [OC-22A](REA_PART22A_SUMMARY.json), [OC-22B1/B2](REA_PART22B_SUMMARY.json)
y [OC-22C](REA_PART22C_SUMMARY.json): **27 lotes y 105 rutas TS/JS únicas**,
con incógnitas estáticas y dependencias sin revisar. No es revisión exhaustiva
ni ejecución de OpenClaw. Ese checkpoint conservaba 47 avances parciales y 33
sin implementación. Tras reconciliar MCP, plugins y Apps, la matriz registra
**52 avances parciales y 28 sin implementación**, ninguna familia completa;
esas cifras no son porcentajes de producto terminado. El registro REA vigente
incluye memoria, MCP y automatización: **41 lotes, 155 rutas TS/JS únicas** (153 TS).
A-71 y la fase A siguen abiertas y la fase B continúa aplazada.

Este incremento implementa parches multiarchivo con CAS, PTY confinada de un
solo proceso, observación/acciones AX de ventana exacta y frame sólo en RAM,
navegador WebKit no persistente, conexión CDP explícita, búsqueda configurada,
descarga al workspace y gestión nativa de permisos/revocación. Conserva una
autoridad y recibos independientes del texto del modelo. Cancelar no demuestra
terminar JavaScript ya despachado: callback y limpieza pendientes retienen el
lane sin replay. No se promete un shell arbitrario ni todos los sitios posibles.
El [registro JSON](PHASE_A_MAC_BROWSER_CLOSEOUT.json) fija los focales disponibles
y sus hashes: 151 Python de patch/PTY/custodia, 52 de broker/permisos, selección
integrada de 108 y 39 nativos de Mac/navegador/auditoría. Se solapan; no se suman.
La ejecución completa pasó **2672 Python** en 488,93 s, sin cambios Python
posteriores, y **392 Swift**, con una omisión opt-in y cero fallos, en 154,796 s.
Se conservan los checkpoints previos de 2670 y 382. La corrección AX posterior
separa ACK y postcondición: tiene cinco tests nuevos y un focal de 33 aprobado;
los 392 anteriores no la cubren. Chrome real pasó su caso opt-in en 2,945 s.
El [manifiesto](PHASE_A_MAC_BROWSER_SOURCE_MANIFEST.json) conserva 173 identidades
históricas Python, el checkpoint de 355 y las 356 actuales verificadas.

La app completó **55 operaciones por RPC firmado**, con WebKit y Chrome propios
reales, patch, descarga, PTY y una apertura pública HTTPS por el proxy sin
excepción sintética. No son 55 efectos exitosos: se conservan los negativos.
Un corte posterior inmutable de 13 operaciones prueba AX entre procesos con
texto Unicode/UTF-16, un frame real de 14.300 bytes y descarga publicada; el press
anterior sigue incierto pese al contador externo 1 y no se repite. El SDK es
sintético. La selección nativa de «Siempre» y su reutilización en otro chat ya
pasaron por CUA y un observador sin decisiones RPC. El bundle 04 verificó una
operación nueva 0→1 y frame de 12.352 bytes: el destino previo había salido y
su regla no se heredó. La regla nueva persistió al reiniciar los mismos bytes;
requiere resolver/ventana explícitos para revalidar handles nativos en RAM antes
de la lectura automática autorizada. Revocación UI y rechazo posterior pasaron
sin despacho; la limpieza dejó cero permisos y cero acciones sin resolver.
La identidad dedicada con TCC efectivo usa la excepción puntual explícita del
dueño y Touch ID suyo; las credenciales siguen reservadas al dueño.
Paquete/smoke y hooks finales, commit/push y CI se registrarán tras observarlos;
la estrategia usa el commit que contiene el cierre, sin autoatestiguar un SHA
futuro. Este cierre es el snapshot previo al propio commit; sus resultados Git/CI
posteriores figuran en los metadatos de hooks y la respuesta final. Este bloque
no cambia la instalación personal ni completa la fase A.

El prototipo original probaba serialización por sesión,
propuesta/validación/autorización, resultado explícito, cancelación y asentamiento.
Sus límites históricos no se atribuyen a los incrementos cualificados de arriba:
la identidad de clave local firmada ya no depende sólo del token. Esa identidad
no es atestación del binario por Apple ni aislamiento contra malware del mismo
usuario. El canal de desarrollo conserva sus rutas externas; el paquete
autocontenido posterior tiene su cierre y límites al inicio de este documento.

El Runtime actual incorpora límites de pasos/tiempo y conserva el propietario
mientras su limpieza o persistencia no se asientan. Un callback de confianza que
no termine puede seguir impidiendo el asentamiento; no se resuelve declarando
éxito o liberando su lane. La custodia de procesos cubre hijos cooperativos de
los adaptadores propios, no descendientes externos arbitrarios.
Los recibos sintéticos no son firmas IPC ni acreditan TCC o efectos físicos.
El texto final lleva procedencia `model`; los recibos de acciones se presentan
por separado y no verifican automáticamente las frases del modelo.

## Orden de implementación y cierre

La tabla siguiente describe el desglose inicial, **no el alcance completo**. La
matriz de paridad incluye las familias restantes y fija la condición de cierre.
Las mejoras específicas de Jarvis solo empiezan después de acreditar toda A.

| Etapa | Entregable y condición para pasar |
| --- | --- |
| A0 — Inventario y referencia | Catálogos conservados, identidad de referencia fijada y cobertura por partes sin declaraciones de exhaustividad falsas. |
| A1 — Núcleo propio | Pruebas adversariales del ciclo, cancelación, asentamiento, validación, autorización exacta y presupuesto. El prototipo actual cubre solo el contrato inicial. |
| A2 — Estado y recuperación propios | Sesiones, eventos, persistencia, temporalidad, reinicio y resultados inciertos; no reutilizar bases privadas del dueño para probar. |
| A3 — Proveedor y app de escritorio | Conexión oficial aislada del proveedor elegido, chat, catálogo, streaming, cancelación y consulta siguiente; cliente propio SwiftUI con ventana, Dock, barra y atajo, coherente con el estado real y sin panel web incrustado. |
| A4 — Extensibilidad de la base | Registro, contratos de plugins/MCP, propiedad de conexiones, política y recibos. Pruebas con herramientas de fixture, sin las integraciones específicas de Jarvis. |
| A5 — Cualificación de la variante base | Recorrido real de conversación y fixture de herramienta autorizado, reinicio, recuperación y aislamiento; paquete propio reproducible. La fase A todavía no está terminada. |
| B1 — Herramientas Jarvis | Solo después de A5: recuperar las familias de ambos inventarios con decisiones explícitas, adaptadores y pruebas reales por capacidad. |
| B2 — Memoria personal y producto nativo | Integrar cifrado, recuperación semántica, interfaz, Dot, proyectos, tareas, canales y dispositivos de Jarvis con migración reversible y paridad. |
| B3 — Computadora, navegador y audio | Integrar y verificar observación/acciones del Mac, navegador y cadena de voz de Jarvis. TextEdit con aprobación/revocación y nueva línea preservando contenido son casos obligatorios. |
| B4 — Sustitución del producto | Paridad real acreditada, migración ensayada con datos sintéticos, reversión y decisiones del dueño. Entonces se conecta e instala el producto nuevo. |

La referencia OpenClaw tiene decenas de miles de archivos. Se estudia por partes:
cada una fija fuentes/hashes, relaciones examinadas, incógnitas, comportamiento
observado y especificación resultante. Los archivos no examinados siguen pendientes.
El estado «complete-within-view» de REA describe una vista, nunca el proyecto entero.

## Qué cambia en la forma de verificar

- Cada módulo tiene contrato y recorrido observable antes de ampliar su alcance.
- Las pruebas unitarias y dobles se etiquetan como sintéticos.
- Las pruebas reales usan datos de prueba y registran evidencia del resultado.
- Se prueban variaciones de lenguaje, errores, cancelación, reinicio y revocación,
  además del caso feliz. Una frase específica que funciona no certifica una familia.
- El dueño introduce contraseñas, concede TCC y aprueba acciones reales. El agente
  nunca sustituye esas decisiones ni lee `auth.json` o el historial personal.
- Las incidencias y pendientes originales de [V1](../V1_PENDIENTES.md) conservan su
  trazabilidad. El inventario no marca resueltas esas incidencias por cambiar de núcleo.
