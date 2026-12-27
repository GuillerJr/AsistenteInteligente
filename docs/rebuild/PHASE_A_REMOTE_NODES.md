# Acceso remoto, superficies y nodos del Mac

Este incremento implementa las seis filas de base que estaban sin código. La
entrega inicial sigue siendo macOS Apple Silicon. La matriz amplia conserva
pendientes de cualificación nativa y la fase B sigue aplazada.

| Fila | Implementación en Jarvis | Alcance de la comprobación |
| --- | --- | --- |
| A-04 | Gateway de nodos TLS 1.3, huella del certificado, origen IPv4 limitado, Bonjour optativo, cliente nativo y CLI | TLS real con cliente nativo entre dos perfiles de un Mac, huella incorrecta, reinicio, reconexión y revocación. DNS-SD en loopback Ubuntu. Queda la LAN entre dos Macs y su autorización de red local. |
| A-37 | Elección explícita de monitor o ventana, vista de un frame, acción de traer la ventana elegida al frente y panel local | La acción conserva identidad de la superficie y no cambia de destino. Falta cualificar cambios físicos de pantalla, permisos TCC y las variantes móviles aplazadas. |
| A-51 | Alta de clave Ed25519, revisión de emparejamiento, lista de capacidades, revocación, invocación y recibos de trabajo | Emparejamiento, efectos nativos de canvas y archivos, y revocación observados entre perfiles. Queda repetirlo entre dos equipos físicos. |
| A-52 | Foto de cámara elegida, observación de una superficie, ubicación, aviso y transferencia de un archivo seleccionado | Entre perfiles de un Mac pasaron los selectores, las transferencias en ambos sentidos, la foto real y la captura de una ventana sintética. Ubicación devolvió un fallo cerrado. Quedan una lectura positiva de ubicación y el aviso nativo. [Verificación de sensores](#sensores-nativos-entre-perfiles). |
| A-53 | Catálogo explícito de sesiones alojadas, presencia con vencimiento y cola por nodo | Desconexión, reinicio, reconexión y entrega de trabajo en cola al panel nativo. Queda verificar la cola tras un corte de LAN entre equipos. |
| A-80 | Registro y estado del conector Telegram; inventario separado de entradas de referencia | Pruebas de catálogo y cancelación. Los casos anteriores de Telegram conservan su evidencia. No se eligen otros conectores por mostrar su nombre. [Detalle](PHASE_A_CONNECTOR_CATALOG.md). |

## Uso

En el Mac anfitrión, abre **Mac y navegador → Acceso remoto para nodos**.
Indica la dirección IPv4 privada de ese Mac, el rango de origen que podrá
conectarse y un puerto. El valor `0` elige un puerto libre. La revisión muestra
los valores que se autorizarán. Bonjour es opcional. El servidor se apaga al
cerrar el servicio y no se vuelve a abrir al reiniciar.

En el Mac que prestará las herramientas, abre **Dispositivo Mac** y elige el
modo remoto. Introduce la dirección, el puerto y la huella SHA-256 mostrada por
el anfitrión, obtenida por un canal de confianza. El anfitrión debe comparar el
ID de nodo con el que se muestra en el otro Mac antes de aprobar su
emparejamiento en **Administrar dispositivos**. El nodo comparte sólo
capacidades y una etiqueta de sesión. Desde ese panel el anfitrión elige la
sesión, revisa la operación y consulta el recibo. La CLI también permite
dejar trabajo pendiente para una sesión ya anunciada.
El dueño del anfitrión revisa el trabajo y el Mac que lo ejecutará también
muestra la operación antes del efecto. Una operación reclamada no se entrega
otra vez. Si la conexión se pierde tras autorizar, su efecto queda sin
confirmar hasta un recibo admisible y nunca se reintenta automáticamente.

El navegador, el historial, los modelos y las aprobaciones locales no son
métodos del gateway. El canvas tiene su propio contrato de órdenes de nodo.
Un candidato Bonjour anuncia versión y huella, sin nombre
personal, tokens ni acceso. La huella anunciada es una pista, nunca la
credencial que autoriza conectarse. Se puede consultar desde el CLI:

```sh
jarvis-nodes discover --interface 192.168.1.20
jarvis-nodes owner --state /ruta/perfil --identity-file /ruta/desktop.key nodes.list
```

El registro y la clave TLS se guardan junto a las claves del cliente,
fuera del respaldo portable. La clave de nodo del Mac es distinta de la
clave de dueño. Sin llave ni revisión no se registra un nodo. Cada desafío
se usa una vez y expira. Cada cola pertenece a una clave y una sesión, tiene
plazo y permanece atribuida al origen. Los archivos se limitan a 96 KiB y su
SHA-256 se compara antes de anunciar una transferencia terminada.

No se configura VPN, reenvío de puertos ni DNS de área amplia. Un despliegue
que ya tenga una red privada compatible puede elegir explícitamente su IPv4.
La aprobación del nodo no concede permisos de macOS. La app del iPhone y
los demás clientes móviles mantienen su decisión de alcance.

## Canvas remoto

En un chat del dueño, Jarvis obtiene de `node_describe` un destino vigente
para una sesión de un nodo conectado. Los nodos nuevos revisan las capacidades
de canvas al emparejarse. Un nodo ya emparejado conserva sus capacidades
previas y puede solicitar una ampliación para que el dueño del anfitrión la
revise. En el nodo, **Comprobar capacidades** actualiza el anuncio del vínculo.
Deja abierto **Dispositivo Mac** para recibir las revisiones.
Una versión anterior del servicio no puede abrir el registro de nodos del
mismo perfil después de que el registro incorpore capacidades o trabajos
de canvas.

La herramienta `canvas` permite mostrar una URL HTTPS pública, navegar a
otra URL aprobada y ocultar la ventana. Cada operación requiere una
aprobación nueva en el chat y en el Mac destinatario. La navegación y el
cierre requieren la referencia que entrega Jarvis y la última revisión
informada por el nodo. La referencia queda vinculada al dueño, al chat y a
la conexión del nodo. Tras una reconexión se abre un canvas nuevo.

La ventana usa WebKit aislado. La página principal se limita a la URL aprobada,
sin redirecciones y con JavaScript desactivado. Los recursos pasivos pasan
por el mismo filtro de red pública. Antes de cargar y antes de mostrar la
página, el nodo vuelve a comprobar el trabajo firmado. El recibo
registra la revisión, la visibilidad y la URL confirmadas por ese nodo.
Una conexión perdida después de la autorización puede dejar un efecto
incierto. Jarvis conserva ese estado y evita repetir la orden.
Cada instancia del trabajador admite hasta 512 intentos de mostrar o
navegar. El cierre sigue disponible al llegar a ese límite. Reiniciar la app
del nodo renueva el trabajador.

OC-38E observó en seis fuentes TypeScript la selección del nodo elegible,
el envío de las tres órdenes y la protección de la superficie ante
respuestas de un ciclo anterior. La selección es estática y registra
526 incógnitas en su grafo semántico. La comprobación física en dos Macs
permanece abierta. [Evidencia REA](REA_COVERAGE.json)

## Cámara, pantalla, ubicación y archivos desde el chat

OC-38O observó en seis fuentes de OpenClaw cómo el agente resuelve un nodo,
solicita un comando declarado y admitido, y le asigna una identidad de
invocación. El gateway vuelve a comprobar la autoridad justo antes del
despacho. Los comandos tipados separan los resultados de cámara, pantalla y
ubicación. OC-38P estudió ocho fuentes del complemento de transferencia.
Ese complemento comprueba la identidad de la ruta resuelta antes de
operar y exige revisar el destino si cambia. Los bytes transferidos se
acotan y se comprueban con SHA-256. Los lotes conservan 1.119 y 968
incógnitas semánticas. Se analizó código estático del commit fijado, con
dependencias no seleccionadas y ejecución de la referencia fuera de
alcance. [Huellas y Evidence IDs](REA_COVERAGE.json)

En Jarvis, `node_describe.device_targets` ofrece referencias opacas por
comando para una sesión conectada que anuncia la comprobación previa al
efecto. Las referencias pertenecen al dueño,
al chat y a la conexión. Con ellas `nodes` puede solicitar
`camera.snapshot`, `screen.snapshot`, `location.current`, `file.read` y
`file.write`. La cámara, la superficie y los archivos se eligen en el
Mac del nodo. El chat usa las referencias de esa selección. El dueño
revisa el nodo, la sesión, el comando y los argumentos en el chat y
después revisa el trabajo en el Mac destinatario. El trabajador
revalida el trabajo firmado antes del efecto y respeta los permisos
del sistema. La reconexión o revocación invalida los destinos previos.

Las capturas acotadas se conservan como adjuntos del chat de origen. El
modelo recibe su identidad y puede pedir después una inspección
separada. La ubicación es un reporte del nodo con sus coordenadas, sin
verificación independiente. Un archivo recibido se conserva
temporalmente para exportación por el dueño desde el recibo firmado.
Para enviar un archivo se selecciona un adjunto del chat por ID y SHA-256.
El envío se limita a 96 KiB. La cola de este recorrido conserva sólo los
metadatos de revisión del archivo saliente. El nodo recibe los bytes en
la comprobación firmada posterior a su aprobación local, vuelve a validar
la huella y crea sólo el archivo elegido sin sobrescribir. El resultado
incierto conserva su estado sin reintento automático.

La validación del chat utiliza nodos, archivos y decisiones sintéticas.
Las pruebas con la app del nodo y el servicio anfitrión se registran en
[Dos perfiles en un Mac](#dos-perfiles-en-un-mac) y en
[Sensores nativos entre perfiles](#sensores-nativos-entre-perfiles). La
verificación de permisos TCC y efectos físicos entre dos Macs permanece
abierta en A-51/A-52/A-53. Los clips, la grabación
continua, los controles PTZ, las transferencias de directorios y la
invocación genérica no quedan cubiertos por este incremento.

## REA por partes

La referencia fue OpenClaw `1e3ff306abaff29f03e7668d53b01c07f10294ac`, árbol
`197c70097790e30087bbef323b0f2cc5148ab9b7`. Se analizaron selecciones de fuentes
inertes extraídas con `git show`. Son referencia histórica fijada, aunque el
analizador de directorio use la etiqueta `shipped-artifact`. No se ejecutó la
referencia ni se importó su código. Sus contratos ayudaron a separar descubrimiento,
identidad, admisión, inventario de superficies y autorización antes del efecto.

| Parte | SHA-256 de la selección | Evidencia REA padre |
| --- | --- | --- |
| Descubrimiento, Bonjour y Tailscale | `171948b112b0f54897cb009fe102277dcb32a7015ccc0322ba2d65e3d0d4ca83` | `ev_6241b93dae4b481820ca5e009e55bf0e7b9fb7ac0bf0142df6ba6bf238f86e82` |
| TLS, origen de navegador y autenticación de equipo | `171948b112b0f54897cb009fe102277dcb32a7015ccc0322ba2d65e3d0d4ca83` | `ev_4db0343edeb82200f5bd5a39cc7d9d5045f89e97c1cda6589bac23f9ca3fed28` |
| Computadora, pantalla y móvil (A-37) | `3e585b34dc739b391f161631a0929a2561c3be5fc4de094ffa3d2823d491e262` | `ev_570888ee02b277d8609755f6133535efc792fbc951b165a155eb9b8d619a1f83` |
| Catálogo de dispositivos e invocación (A-52) | `d7887f9b94f99c996ea0cb1ee6c892364f74856483a30ee58e4b2068dc27f5c9` | `ev_2c91ab626dc5c0ccfcd76d42c757ad9b79354332c57dd982c3a2a24f9006604a` |

El [registro de cobertura](REA_COVERAGE.json) conserva rutas, huellas y
proyecciones de los lotes nuevos. Los módulos no seleccionados, la semántica
dinámica y el comportamiento en equipos físicos no quedan acreditados por REA.
La implementación de Bonjour fija Zeroconf 0.154.0. Se evitó incorporar las
versiones anteriores afectadas por los
[avisos de seguridad del mantenedor](https://github.com/python-zeroconf/python-zeroconf/security).

## Consultas y mantenimiento del gateway

OC-38I estudió la identidad de llamada, `config.get` y
`config.schema.lookup` en tres fuentes fijadas. OpenClaw proyecta una
configuración saneada, acota la respuesta y permite pedir un subárbol. La
consulta de esquema distingue una ruta desconocida. OC-38J examinó cuatro
fuentes fijadas sobre reinicio, actualización y limpieza de recuperación.
La referencia comprueba la autoridad del solicitante antes del efecto,
preserva la identidad del propietario del estado y separa admitir un
reinicio de observar su resultado. Los dos lotes registran 1.559 y 803
incógnitas semánticas. No ejecutaron OpenClaw ni incluyen todas sus
dependencias. [Evidencia REA](REA_COVERAGE.json)

Jarvis mantiene `gateway_status` y la consulta por sección de `gateway_config`.
El recorrido ampliado devuelve valores públicos y esquema por ruta, sin
exponer direcciones, rutas privadas o credenciales. No habilita edición de
la configuración. `gateway` admite `restart` para el listener TLS activo
y `cleanup` para cerrar recursos de red retenidos por un listener ya
detenido. Cada acción exige aprobación nueva y el valor opaco de
`expected_generation` devuelto como `maintenance.restart_generation` o
`maintenance.cleanup_generation`, respectivamente.
El control firmado del dueño usa `gateway.maintenance.status`,
`gateway.review` y `gateway.decide` para ambos efectos. Su alcance se
limita al listener de nodos y sus conexiones, sin reiniciar el servicio
Python ni la app o retirar archivos.

La actualización se aplica desde Recuperación mediante
`gateway.update.review` y `gateway.update.apply`, con una versión local
seleccionada, una copia verificada del perfil y la aprobación del dueño.
El corte de actualización exige que terminen los turnos activos y se
cierre el listener. La selección conserva originales y copias de rollback.
La retirada de una copia de desarrollo antigua requiere una revisión
independiente. El chat puede [proponer cambios de versión local](#propuestas-de-versión-local-desde-el-chat).
La descarga desde una fuente remota firmada sigue pendiente.
[Flujo de recuperación](PHASE_A_RECOVERY_COMPLETION.md)

La CI de `3914cb9502fa97f9e2fb6782bc89cfa01a2d0467` aprobó Ubuntu, macOS,
Swift y el bundle autocontenido. Las pruebas sintéticas verificaron el
reinicio del mismo destino TLS, el rechazo de revisiones viejas, la limpieza
de custodia y la actualización local firmada con recibo durable. La
comprobación física del gateway y los nodos en dos Macs sigue abierta.
[Ejecución de CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42688491882)

## Retirada revisada de una versión local

OC-40U cubre cinco fuentes de la referencia. En
`src/gateway/server-methods/update-cleanup.ts` se comprueba la autoridad
del dueño y se distingue una ejecución seleccionada de la simulación.
OC-40V cubre cuatro fuentes. En `src/commands/update-capture-cleanup.ts`
se protegen actualizaciones incompletas y se revalidan las identidades bajo
bloqueo antes de retirar una captura. Las dos selecciones son estáticas,
con 495 y 930 incógnitas semánticas respectivamente. Las huellas e
identificadores de evidencia están en [REA_COVERAGE.json](REA_COVERAGE.json).

Jarvis limita el recorrido a instalaciones locales de desarrollo. En
Recuperación se elige la instalación y se consulta `gateway.update.retained`.
El inventario usa los manifiestos y los recibos de actualización del mismo
perfil físico. Indica los archivos y bytes lógicos declarados, sin contar
el manifiesto. El espacio libre real del volumen puede variar.

1. Elegir explícitamente una copia antigua. La app protege su propio bundle.
   El servicio protege su código y excluye tanto la versión activa como
   la anterior indicada por `CURRENT`. Una instalación con solo esa pareja
   no ofrece candidatos.
2. `gateway.update.retire.review` exige la clave exacta, el SHA-256 y la
   verificación del respaldo actual. Comprueba el inventario completo, la
   identidad de los archivos y el recibo de instalación. Ambas versiones
   protegidas deben poder leer el nuevo propósito del diario. La antigua
   que se va a retirar puede preceder a ese formato.
3. `gateway.update.retire.apply` usa una revisión de un solo uso. El dueño
   aprueba una operación irreversible. Bajo `INSTALL.lock` se vuelve a
   verificar el perfil, el respaldo, los paquetes y la selección. Una
   publicación pendiente bloquea el procedimiento.
4. El servicio aparta una única carpeta mediante un cambio de nombre
   exclusivo. Vuelve a comprobarla y elimina únicamente entradas revisadas
   mediante descriptores. Conserva el manifiesto hasta el final y asienta
   el recibo antes de retirar la carpeta vacía. El mismo recibo de instalación
   ya consumido no permite retirar una copia repuesta a mano.

Antes de apartar la versión, la cancelación conserva la copia. Después de
ese límite, un fallo deja un resultado incierto. La operación interrumpida
puede haber retirado algunos archivos. La carpeta apartada se cuenta en el
inventario y reserva su clave aunque se reponga el paquete a mano. Si falta
la clave del marcador, se bloquean todas las altas y retiradas. Se conserva
el selector de arranque y se puede revisar una reversión. La reconciliación
de los restos es manual. El límite es de 16 carpetas de versión y 1.024
entradas al consultar recibos. Si no hay espacio para establecer una pareja
compatible, se elige otra carpeta vacía y se conserva la instalación
original. Quedan fuera la autenticación del editor y la detección de otros
procesos que estén usando esa instalación.

La cobertura automatizada usa paquetes sintéticos, IPC firmado y decisiones
de prueba.
[Recuperación y límites](PHASE_A_RECOVERY_COMPLETION.md)

### Comprobación nativa de la retirada

El paso 6 de A-71 contrasta OC-40U/V en la app de desarrollo para macOS del
[commit `5c5deeb5`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/51909174036).
El [acta de la prueba](qa/a71-retirada-nativa-5c5deeb5.json) identifica el
artefacto, las lecturas de REA sobre Jarvis y los recibos. Las tres versiones
tienen manifiestos distintos, el mismo ejecutable y las mismas fuentes.
Se usaron un perfil sintético sin cuentas, una carpeta de instalación vacía
y otra para la interrupción. El núcleo preparó los paquetes y se usó la
ventana de Recuperación para las decisiones de la instalación principal.

Con v3 abierta y v2 protegida solo apareció v1. La primera revisión falló
con un mensaje genérico tras verificar el respaldo previo al arranque.
Se creó y verificó otra copia desde Mantenimiento. El rechazo conservó v1,
los tres recibos previos y `CURRENT`. Una revisión nueva permitió retirar
v1 una vez. La huella de `CURRENT` siguió intacta. En la otra instalación
se simuló un corte después de apartar v1 y antes de borrar archivos.
Jarvis contó una retirada interrumpida, sin ofrecer otra vez el paquete.

La reversión seleccionó v2 y dejó v3 protegida. El recibo y el selector en
disco coincidían, pero el resumen y el plan de arranque mostraban v3 incluso
tras actualizar el estado. Inspeccionar corrigió el resumen y hubo que pedir
otro plan para ver v2. Tras cerrar v3, el lanzador de QA abrió la app y el
núcleo de v2 con el mismo chat. Esta prueba cubre la selección y el arranque
local. La [prueba posterior con Codex](#actualización-y-reversión-con-codex-real)
usó binarios distintos con el mismo árbol Python. Quedan la migración
entre esquemas y la distribución remota firmada.

La corrección posterior descarta el resumen, el inventario y el plan cuando
cambia la instalación o se revisa una versión. Cambiar la huella esperada o
el respaldo invalida el plan. Las respuestas desplazadas se siguen hasta su
cierre sin volver a mostrarlas. Si el núcleo detecta que el respaldo ya no
coincide con el perfil, el aviso indica cómo renovarlo. El código del primer
error del ensayo anterior no se registró, por lo que no se le atribuye
esa causa. Las pruebas de `RecoveryReleaseProposalTests` cubren cambios de
selección y generación, respuestas tardías y el diagnóstico. El caso
`testGatewayRetiresOneReviewedVersionWithoutLosingRollback` exige por IPC
que el nuevo plan seleccione v2 con otra huella.

### Repetición con la app corregida

En [`70680698`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/51913976290)
pasaron los cinco casos Swift nuevos y la integración ampliada. En una
segunda [prueba nativa](qa/a71-regresion-nativa-70680698.json) se abrió
v3 con otro perfil sin cuentas. Al editar la huella se retiró el plan.
Al cambiar a la carpeta con el corte desapareció el plan y el inventario
mostró una sola interrupción. Al regresar se descartó ese inventario.

Con el respaldo nuevo se retiró v1 y se consultó el plan de v3. Al revisar
la reversión desapareció ese plan. Tras aprobarla, la ventana mostró el
recibo de v2 sin lecturas antiguas. La inspección y el plan coincidieron en
v2. Su huella de `CURRENT` coincidió con el archivo en disco y el arranque
recuperó el chat. Las tres observaciones de REA se refieren a Jarvis.

La copia previa al primer arranque de esta segunda prueba carecía de
`schedules` y `product`, presentes en la creada desde la ventana. Ambas
pasaron la verificación de integridad. Seleccionar la primera invalidó
el plan y la siguiente consulta mostró que el perfil había cambiado e
indicó cómo renovar el respaldo. El selector y los recibos se conservaron.

## Reinicio del servicio local desde el chat

OC-40W contrasta cinco fuentes TS de la revisión fijada, entre ellas
`src/gateway/server-methods/restart.ts` y las pruebas de autoridad. Distingue
el acuse de programación del resultado de reiniciar el proceso y comprueba
el propietario de la instancia. OC-40X contrasta otras cuatro, en particular
`src/infra/restart-coordinator.ts` y `src/infra/restart-handoff.ts`, sobre
trabajo activo y relevo del supervisor. Las selecciones de REA son estáticas.
Se conservan 714 y 657 incógnitas semánticas y los hashes e identificadores
en [REA_COVERAGE.json](REA_COVERAGE.json).

En Jarvis, `gateway.restart` sigue operando sobre el listener TLS. Para
reiniciar el servicio del perfil, un turno local de un chat privado y
persistente consulta `gateway_config` con `config.get` y la ruta
`maintenance.service_restart_generation`. La acción `restart_service` de
`gateway` exige ese valor y autorización nueva. El primer recibo registra
la solicitud con `scheduled=true`, `restarted=false` y cinco minutos de
vigencia. El texto de la respuesta carece de autoridad.

1. El controlador solo ofrece la solicitud tras comprobar que el turno
   terminó, su limpieza quedó confirmada y su recibo coincide. El permiso
   queda asociado al cliente, conversación, turno, perfil, generación y
   proceso. Un cambio de generación, la revocación o la caducidad lo anula.
   El turno que programa el reinicio conserva su recibo en el chat y omite
   el aviso genérico de finalización. Así, la propia entrega del aviso no
   invalida la solicitud al escribir en el perfil. Los demás avisos y el
   control de revisiones del perfil se mantienen.
2. En el mismo chat, abrir Ajustes → Servicio → Consultar solicitud.
   Cerrar los chats temporales antes de solicitar el reinicio. Revisar o
   descartar desde la app. Las conexiones y credenciales en memoria se
   perderán. Los borradores persistentes siguen en la app sin enviarse.
3. Al confirmar, el IPC firmado comprueba que el perfil está libre,
   consume la solicitud una vez y cierra la admisión de trabajo nuevo
   durante diez segundos. La app tiene ocho segundos desde que empezó
   la reserva para iniciar el cierre de su propio hijo. Una denegación
   explícita por ocupación permite otra revisión manual. Si falta el
   acuse, el supervisor se abstiene de repetir la operación.
4. El supervisor exige un cierre limpio, el bloqueo de perfil libre y la
   misma carpeta física. El sucesor exige dispositivo e inodo al abrirla.
   Solo se confirma el resultado con el PID del nuevo hijo, una identidad
   de servicio nueva y la misma raíz. La solicitud es volátil y no se
   reconstruye desde el historial.

La cualificación inicial de procesos usó un perfil de prueba y un proveedor
sintético. El 26 de diciembre de 2026, el [recorrido en la app nativa](qa/relay-portales-reinicio-20261226.json)
con la base `2fde21fc` registró cinco solicitudes con Codex real. En las
cinco se revisó la generación exacta. El servicio siguió siendo el mismo al
terminar el turno, la solicitud coincidió con el recibo y el otro chat no
pudo consultarla.

- Se descartó una solicitud y otra quedó sin confirmar. Ninguna cuenta
  como reinicio.
- La confirmación posterior en la app produjo dos reinicios. En el segundo
  cambiaron el PID y la generación del perfil, con la misma carpeta raíz.
  Se conservaron los mensajes y turnos de ambos chats y no quedaron solicitudes.
  Se comprobó con una edición real que el borrador seguía intacto y no se
  había enviado de nuevo.
- Un portal activo en otro chat impidió el reinicio restante. La app avisó
  de la ocupación y conservó la solicitud, el portal y el borrador. No se
  observó tráfico al destino.

El aviso de pausa en la app no acredita que se haya revocado la sesión de
Codex. Este circuito cubre el servicio local administrado por la app. Las
[propuestas de versión](#actualización-y-reversión-con-codex-real) se probaron aparte.

## Propuestas de versión local desde el chat

**Punto 8, A-71.** En un chat privado persistente, pide a Jarvis que proponga
una actualización local o volver a la versión anterior. Cada acción tiene su
propia revisión en `gateway_config` y la herramienta `gateway` solo admite
la acción y la revisión. No recibe rutas, enlaces ni credenciales.

| Acción | Campo de `maintenance` | Elección en Recuperación |
| --- | --- | --- |
| `update_local` | `local_update_generation` | Carpeta del paquete y carpeta de instalación |
| `rollback_local` | `local_rollback_generation` | Carpeta de instalación. El registro local fija la versión anterior y su huella |

1. La primera aprobación genera una propuesta de cinco minutos. El recibo
   conserva `proposed=true` y `applied=false`. Espera al cierre confirmado del
   turno. El aviso genérico de fin de turno se omite para evitar que la
   entrega del aviso cambie la revisión del perfil.
2. En Mantenimiento, crea y verifica una copia que incluya el turno. En
   Recuperación, consulta la propuesta desde el chat que la originó. Puedes
   descartarla. Si continúas, elige las carpetas y marca el respaldo verificado
   tras comprobar su ruta y su SHA-256.
3. La consulta firmada comprueba cliente, perfil, generación, chat, turno,
   acción e ID de la propuesta. Una modificación del perfil, otro turno,
   la retirada de autoridad o el reinicio del núcleo invalidan la solicitud.
   Cambiar de chat descarta la selección local. Una vez admitida la revisión,
   se consume la propuesta aunque falle la comprobación del respaldo.
4. La revisión liga los datos de origen a las huellas del contenido y de la
   copia. Solicita la aprobación y comprueba la versión y el destino. La
   segunda decisión usa la autoridad de mantenimiento. Rechazarla conserva
   la selección anterior. La operación tiene su propio recibo y no arranca
   el paquete ni sustituye la app instalada ni modifica el perfil.

El respaldo admite el estado inicial vacío de interacciones si el primer
aviso estaba desactivado y SQLite deshizo la creación de las tablas de
producto. Se exige el esquema base exacto, su versión, su identificador,
integridad y ausencia de conversaciones. Se conservan los originales.

**Evidencia estática.** OC-40Y revisó cuatro fuentes de admisión, vigencia
y propiedad de la instalación. OC-40Z revisó cuatro de observación,
confirmación del intento y comprobación del informe. En la referencia se
observan comprobaciones de propietario y vigencia antes de delegar o enviar
un informe. Jarvis aplica estos criterios a su revisión local y no ejecuta
los instaladores ni publica informes de OpenClaw. Los 1.152 y 685 casos
semánticos sin resolver, identificadores y huellas se conservan en
[REA_COVERAGE.json](REA_COVERAGE.json). No se ejecutó la referencia.

**Validación.** Los casos de `tests/test_release_proposals.py` usan un
proveedor simulado, IPC firmado, un respaldo y dos versiones iniciales en
carpetas temporales. Cubren la actualización, la reversión, la negativa,
la cancelación, el vencimiento, el respaldo obsoleto y el aislamiento entre
dos clientes con rol de dueño. La [CI de `cc8fabfa`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52033453863)
ejercita con reloj controlado la caducidad de la tarjeta de mantenimiento.
La aprobación hereda el tiempo que reste de los 120 segundos de la
revisión. Se descuentan el cálculo de la huella y la espera del bloqueo.
Una revisión vencida se distingue de una negativa explícita. No se publica
un cambio al vencer ni se repite al consultar su resultado.

### Actualización y reversión con Codex real

**Punto 8, paso 8, A-71.** El [acta del 27 de diciembre de 2026 UTC](qa/a71-propuestas-nativas-20261227.json)
identifica los cuatro turnos del chat A. Cada uno leyó la revisión con
`gateway_config` y propuso un único cambio con `gateway`. Se comprobó
el recibo contra los eventos y la decisión. El chat no eligió carpetas
ni aplicó el cambio. Se creó un respaldo del perfil después de cada turno.

| Propuesta | Decisión de mantenimiento | Resultado comprobado |
| --- | --- | --- |
| Actualizar a v2 | Rechazo por IPC | Se conservó v1 sin alterar `CURRENT` |
| Actualizar a v2 | Aprobación en Recuperación | v2 seleccionada, v1 conservada |
| Volver a v1 | Rechazo por IPC | Se conservó v2 sin alterar `CURRENT` |
| Volver a v1 | Aprobación en Recuperación | v1 con el manifiesto inicial, v2 conservada |

El chat B no obtuvo la propuesta ni pudo descartarla o revisarla. El
servicio rechazó la huella alterada y la reutilización de la propuesta.
En las dos aceptaciones se verificó la copia en Mantenimiento y se
eligieron las carpetas mediante los selectores nativos. Se comprobó la
huella de la tarjeta antes de aprobarla. La ventana permaneció en A al
intentar seleccionar B durante la decisión. Los rechazos y los intentos
de reutilización se hicieron por IPC firmado en el perfil de prueba.

Se cotejaron el recibo durable, `CURRENT`, cada manifiesto y los 173
archivos de cada versión instalada. Los ejecutables de desarrollo
proceden de [v1](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52020134748)
y [v2](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52026193337).
Las copias de empaquetado tienen firma ad hoc y secciones de código
idénticas a su respectivo original. Comparten 169 archivos Python.
El arranque por separado de v1 desde el plan verificado conservó el
directorio físico y ambos chats. El nuevo servicio rechazó la propuesta
anterior. REA comprobó el ejecutable recuperado, pero no pudo acreditar
la hora de lanzamiento para observar su ventana. El cambio entre chats
en v1 se comprobó por accesibilidad. Tras fallar la primera orden de
cierre, se usó Salir, se verificó la salida completa y se desmontó el
volumen sin forzar.

**Corrección de la pantalla.** REA observó en el artefacto de v2 el
recibo de éxito y un texto que decía que la versión seguía igual.
Recuperación distingue ahora una propuesta ya revisada de una pendiente
de consulta. El aviso sigue al chat, turno, acción y solicitud de origen.
`RecoveryReleaseProposalTests` cubre la revisión descartada, el cambio
de contexto y las aprobaciones separadas. El recorrido con la cuenta
real precedió a este ajuste visual y al cambio de plazo. La prueba no
acredita una distribución pública firmada.

**Repetición en macOS.** En otro perfil, la app y el servicio de
[`e5ad244a`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52035866116)
usaron un proveedor sintético sin cuenta. REA observó el aviso de
propuesta revisada junto al éxito de v2. La app dejó de ofrecer la
consulta antigua. Para la reversión se esperó hasta que la revisión
mostró 29 segundos restantes. La tarjeta abierta entonces mostró 28
segundos y el servicio informó de 28,42. Se dejó vencer. Desapareció
la autorización, se registró `maintenance_review_expired` y se conservó
la misma huella de `CURRENT`. El volumen se retiró al terminar.

El ensayo también dejó el cambio de chat bloqueado hasta actualizar el
estado. La consulta externa del plan de arranque coincidió con el cierre
de la operación local. El seguimiento podía terminar aunque el último
estado observado aún incluyera otro trabajo activo. La corrección posterior
mantiene las consultas acotadas mientras haya un trabajo en ejecución.
`RecoveryExtensionTests` comprueba la liberación automática y el límite
de consultas sin adoptar ese trabajo ni decidir en su nombre. También
cubre un trabajo detectado al terminar de preparar una copia. La revisión
local debe seguir disponible cuando el servicio quede libre.

## Validación remota

La [primera ejecución, sobre `8b67b98`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42443902268),
encontró que el SDK de macOS marca `.authorizedWhenInUse` como no disponible.
El seguimiento conserva ese diagnóstico y usa el estado de autorización
disponible en macOS. Ubuntu probó el descubrimiento Bonjour real en loopback
y reveló que la biblioteca de direcciones admitía un origen sin prefijo
explícito. El gateway exige ahora el CIDR canónico en la revisión. Las suites
y el bundle se ejecutan en CI. Ninguna de
estas comprobaciones usa cuentas, conversaciones, cámara o permisos del Mac
del dueño.

## Dos perfiles en un Mac

El 11 de noviembre de 2026 se ejecutó una regresión focal en macOS 27.2,
con dos servicios Jarvis, sockets IPC firmados, claves y certificados
independientes y TLS real en `127.0.0.1`. El perfil B no pudo usar la
autoridad ni consultar el recibo del perfil A. Pasaron el rechazo de una
huella distinta, el alta aprobada, el reinicio con la misma huella, la
reconexión, la entrega única del trabajo en cola y el rechazo tras revocar.
Los archivos de prueba viajaron en ambos sentidos con bytes y SHA-256
comprobados. El trabajador de esta regresión simuló las decisiones y los
recibos de canvas y ejercitó las revisiones 1, 2 y 3 y el rechazo de una
revisión incorrecta. [Prueba reproducible](../../tests/test_node_profiles_loopback.py).

La ejecución focal usó 3.440.640 bytes de pico, con cierre confirmado y
recibo SHA-256
`8f9010c8cc854041b34270321a2a5c97ee5787d53675ac3ace10a04512b81d88`.

En el recorrido nativo se usaron un servicio anfitrión por IPC firmado
y la app macOS del nodo. Cada uno tuvo su propio proceso, estado y claves
en un volumen temporal. El bundle `20582123` se cerró dos veces al
consultar el estado del panel por accesibilidad tras el diálogo de enlace.
El informe del sistema mostró `EXC_BAD_ACCESS` y una pila recursiva de
SwiftUI y AppKit. Se sustituyó la etiqueta dinámica del texto seleccionable
por su texto accesible nativo y un identificador estable. En el bundle
`e871ee4e` se leyeron correctamente tanto el estado de enlace como el
error ante una huella incorrecta.
[Bundle y compilación remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43064655236).

- El anfitrión comparó el ID del nodo con la clave del perfil de destino
  y admitió el enlace. El nodo anunció `mac-desktop` por TLS. Tras
  desconectarlo, se dejó un trabajo en cola y se reinició el listener.
  El nodo volvió al mismo destino y huella, recibió el trabajo y lo
  rechazó localmente. El recibo quedó en `denied`, con efecto `none`.
- Se observaron dos páginas públicas en la misma ventana WebKit. Los
  recibos de apertura, navegación y cierre tuvieron revisiones 1, 2 y 3.
  Con un segundo canvas visible se revocó el vínculo. La ventana se
  cerró y el nodo rechazó un nuevo enlace incluso con la huella correcta.
- El selector nativo envió un archivo de 33 bytes al anfitrión y eligió
  el destino nuevo de otro de 35 bytes. Se cotejaron los bytes recibidos
  y el SHA-256 en ambos sentidos. Las órdenes partieron del IPC firmado
  del perfil sintético y cada operación se revisó en la app del nodo.

El supervisor encontró una lectura transitoria de metadatos al cerrar.
Una comprobación posterior confirmó que ambos procesos y sockets habían
terminado y que se podían adquirir los dos bloqueos del perfil. Se
desmontó el volumen y se retiró la imagen temporal. El acta conserva
SHA-256 `71e9caba61c829b4729ca77436b11414d6075e193201e099d5df76087144bf5f`.

El recorrido local dejó Bonjour desactivado. Con dos equipos físicos
queda probar el descubrimiento en una LAN privada con el permiso de red
local, confirmar la huella por separado en cada extremo, interrumpir y
restaurar esa red, y comprobar revocación y entrega única de la cola.
También queda observar el canvas, el cierre al revocar, las transferencias
y los permisos y efectos de cámara, pantalla y ubicación en el Mac
destinatario. El trabajo entre perfiles no cambia el estado de paridad
de A-04 ni de A-51 a A-53.

### Sensores nativos entre perfiles

El 16 de noviembre de 2026 se probaron dos perfiles nuevos en el mismo
Mac con macOS 27.2.1. El anfitrión usó el núcleo del commit `1094eb63`
y el nodo el bundle de CI `ed00cad2`. Los adaptadores nativos de los
sensores y sus paneles coinciden con los del árbol verificado. El único
cambio del driver AX se limita a validar el foco en la reproducción de
secuencias. [Compilación del bundle](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43244929459).

Los perfiles tuvieron sockets, claves y estados distintos. El anfitrión
comparó la identidad del nodo y usó TLS real en `127.0.0.1` con la huella
verificada y Bonjour apagado. Los trabajos entraron por IPC firmado del
anfitrión a la sesión `mac-desktop`. El dueño autorizó cada efecto en la
app del nodo. La prueba ejercitó el recorrido de administración directa.
Los contratos sintéticos del recorrido desde el chat conservan su propia
[cobertura](../../tests/test_device_node_model_effects.py).

- **Cámara**. Con el objetivo cubierto y el permiso concedido, el nodo
  tomó una sola foto. El anfitrión recibió un JPEG de 18.625 bytes y
  validó el SHA-256 contra el recibo de la misma orden.
- **Pantalla**. El permiso apareció disponible después de activar la
  copia exacta en Ajustes y relanzar el mismo bundle en la misma ruta.
  Se seleccionó únicamente «Ventana de prueba Jarvis 7319». El anfitrión
  recibió un JPEG de 8.572 bytes con SHA-256 correcto y el dueño confirmó
  en la vista previa el fondo verde con «JARVIS NODOS 7319».
- **Ubicación**. La primera orden terminó en `failed` con «Esta operación
  no está disponible en el Mac», tras conceder el permiso y aprobar la
  consulta. En el diagnóstico posterior la radio Wi-Fi figuró encendida.
  La segunda, tras relanzar,
  terminó en `failed` con «El permiso de macOS no está concedido o se
  retiró». El dueño no pudo habilitarlo en esa copia. Ambos recibos
  quedaron sin coordenadas. El mensaje de la primera orden no permite
  determinar la causa retrospectivamente. Sigue pendiente una lectura
  positiva tras recuperar el permiso.

Los recibos conservaron la procedencia `reported_unverified` del nodo.
El segundo perfil rechazó la lectura de los recibos probados y el
anfitrión rechazó su clave ajena. Los supervisores confirmaron el cierre
de los procesos y sockets, la liberación de ambos bloqueos y el desmontaje
y retirada de las imágenes cifradas de prueba. El pico máximo fue de
303.165.440 bytes. El acta omite imágenes, sus hashes y coordenadas.

## Diagnóstico de ubicación en el Mac que recibe la solicitud

**A-52, punto 11.** El recorrido de Dispositivo Mac debe indicar el estado
del permiso sin consultar la posición. Tras autorizar una lectura, debe
distinguir falta de permiso, vencimiento, muestra descartada y error de
Core Location. Si falla, el Mac conserva el detalle local y el recibo del
anfitrión sigue sin coordenadas, texto de excepciones ni datos del equipo.
Una cancelación conserva su tratamiento de efecto incierto tras el despacho.

**Referencia OC-41B** en [el registro de REA](REA_COVERAGE.json), revisión
`1e3ff306abaff29f03e7668d53b01c07f10294ac`. La interfaz de línea de
comandos diferencia el tiempo de adquisición del plazo de la invocación,
valida la precisión y acota la edad de una posición. El análisis estático
de dos fuentes TypeScript dejó 778 incógnitas semánticas. La lectura
complementaria de Swift muestra la distinción entre servicios desactivados,
timeout y fallo del delegado, y la resolución de solicitudes pendientes.
Los dos archivos Swift se estudiaron como texto, fuera del recuento de REA.

| Fuente Swift | Blob Git | SHA-256 |
| --- | --- | --- |
| `apps/macos/Sources/OpenClaw/NodeMode/MacNodeLocationService.swift` | `b4b58466aec3325a4eba3a86d805508d7a22e71f` | `a649164ad6f1059cdabb389bc6a34538fa72d3dd6e1265df532d23c5bb1fef2d` |
| `apps/macos/Tests/OpenClawIPCTests/MacNodeLocationServiceTests.swift` | `6317d1a902840c70597e99ab44e332c83524a871` | `dcb49301a266db2ed41b65f63f00e7c4d423bf5f4c40069fa4013ec3049deba2` |

No se ejecutó OpenClaw. Jarvis conserva su solicitud individual, su plazo de
ocho segundos y sus propios límites de aceptación. Queda contrastar con el
sistema real el diálogo de permiso, el resultado de una consulta y la
revocación antes de la siguiente solicitud.

**Implementación y comprobaciones focales del 13 de diciembre.** Al elegir
«Consultar ubicación», el panel comprueba la declaración del bundle, el
interruptor general de localización y el estado del permiso. Refresca esos
datos al volver a la aplicación. El botón de comprobación no pide una
posición. Si el dueño solicita permiso, macOS puede requerir un intento
de localización para presentar el diálogo. Ese gestor no entrega muestras.
Si no recibe una decisión en 45 segundos libera el botón sin reintentar.

La orden aprobada usa otro gestor. Solo acepta una muestra con coordenadas
válidas, precisión entre 0 y 100.000 m y diferencia horaria de hasta 30 s
en ambos sentidos. Usa la última válida, confirma de nuevo el permiso antes
de devolverla y desvincula al delegado al terminar. El panel diferencia
la red, la posición indeterminada y otros fallos de Core Location. El
anfitrión remite al Mac receptor para el diagnóstico de un fallo.

- [Gestor sintético](../../native/JarvisDesktop/Tests/DesktopCoreTests/MacDeviceLocationTests.swift).
  Nueve casos, incluidos vencimiento, cancelación, revocación al entregar
  la muestra, avisos sin decisión y mensajes privados del sistema.
- [Panel nativo](../../native/JarvisDesktop/Tests/AppLayoutTests/NodeApprovalTests.swift).
  AppKit midió la vista SwiftUI a 260 puntos de ancho para los estados del
  permiso. El montaje no activa los controles.
- [Núcleo y nodo de prueba](../../tests/test_device_node_model_effects.py).
  Sobre TLS local, un fallo con datos o texto privado se rechaza. El
  recibo vacío duplicado es idempotente. Una muestra posterior no lo
  reemplaza y la incertidumbre impide continuar el turno con el proveedor.

Estas pruebas usaron datos sintéticos. No solicitaron una ubicación real.

### Rechazo y vencimiento en el receptor nativo

El 27 de diciembre de 2026 (UTC) se probaron dos perfiles nuevos en un Mac.
La [ejecución 52042624169](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52042624169)
produjo el artefacto `17949531732` de `27655871`. Se comprobó su ZIP
(`fe0def8b55e951423c394984ea6d5e57decb06752f59038a9c07a93a6a6e140d`),
el manifiesto, la firma y las fuentes del núcleo de ese mismo commit.
El anfitrión usó IPC firmado sin modelo y escuchó solo en `127.0.0.1`.
Se compararon la huella TLS y el identificador completo del receptor.
El primer cliente de control perdió la conexión por inactividad antes de
emitir órdenes. En el recorrido nuevo se renovó el cliente entre consultas.

| Orden en el receptor | Observación | Recibo del anfitrión |
| --- | --- | --- |
| `location.current` | El permiso figuraba pendiente en el selector. Se rechazó la tarjeta. | `claimed → denied` |
| `notification.show` | Sin permiso, «Autorizar en este Mac» inactivo. Se rechazó la tarjeta. | `claimed → denied` |
| Otro `notification.show` | Sin decisión durante los 12 segundos de vigencia. Jarvis retiró la tarjeta y mostró la caducidad. | `claimed → expired` |

Se cotejaron nodo, sesión, trabajo, orden y plazo. Los tres recibos
terminales tuvieron `result=null` y `effect=none`. Se desconectó el
receptor y se cerraron ambos servicios. El volumen temporal supervisado
alcanzó 209.080.320 bytes de uso y se retiró. No hubo petición de
permisos, consulta de coordenadas ni entrega de avisos.

En esa versión, la tarjeta de ubicación ocultaba el diagnóstico y ofrecía
autorizar aun sin permiso. La corrección posterior usa el permiso de la
orden recibida, incluso si el selector local muestra otra operación.
El rechazo sigue disponible. Para terminar A-52, verificar el permiso
concedido, la lectura y entrega reales y la revocación antes de repetir.

El segundo recorrido usó la [app de QA de `aee62ab2`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52044950391)
del artefacto `17950633121`, ZIP con SHA-256
`ad0e13f8f6f4e74d482d12796b6e0da8c16d7319acbf39393c9313f707324fd0`.
Con la pantalla seleccionada, la orden de ubicación ofreció solicitar el
permiso de ubicación y mantuvo «Autorizar en este Mac» inactivo. Se pudo
rechazar. Con ubicación seleccionada, la orden de aviso pidió el permiso
de avisos, bloqueó la autorización y caducó a los 12 segundos. La ventana
retiró la tarjeta. El anfitrión confirmó `claimed → denied` y
`claimed → expired` para los trabajos exactos, ambos sin datos ni efecto.
Se desconectó el nodo y se cerraron los perfiles. El volumen llegó a
212.094.976 bytes y se retiró. No se obtuvo una posición ni se entregó
un aviso.

Si el aviso de ubicación no aparece, la versión posterior indica dónde
consultar Localización en Ajustes del Sistema. Al vencer la espera de
45 segundos sin decisión, ofrece volver a comprobar el permiso. No
interpreta el silencio como un rechazo ni vuelve a pedir acceso por sí sola.
Core Location puede intentar obtener una muestra al presentar el permiso.
El gestor de esa solicitud descarta las muestras y no entrega posiciones
al anfitrión. La lectura del nodo exige una orden y una aprobación aparte.

## Avisos del nodo Mac y comprobación de entrega

**A-52, punto 11, `node_notify`.** El recorrido que se amplía enlaza la
aprobación del chat con la revisión en Dispositivo Mac. La lectura de
los permisos del sistema es asíncrona. Antes de publicar, el Mac debe
comprobar que siguen vigentes el trabajo firmado, su plazo, el permiso
y la selección. Para reconocer una entrega debe encontrar el identificador
exacto en los avisos entregados. Ante una cancelación o pérdida de autoridad
posterior al despacho se conserva la incertidumbre y se evita repetirlo.
Una entrega informada por el nodo no acredita la lectura del aviso.

**Referencia OC-41C.** El [registro de REA](REA_COVERAGE.json) fija la
revisión `1e3ff306abaff29f03e7668d53b01c07f10294ac`, las fuentes y las
huellas del análisis estático. Las cuatro fuentes TypeScript muestran el
identificador de comando, la resolución del nodo, validación del contenido,
una clave por invocación y el control de comandos admitidos. El análisis
dejó 1.454 incógnitas semánticas. Para el tramo nativo se contrastaron
también estas fuentes Swift por lectura directa, fuera del recuento de REA.

| Fuente Swift | Blob Git | SHA-256 |
| --- | --- | --- |
| `apps/macos/Sources/OpenClaw/NodeMode/MacNodeRuntime.swift` | `e852436c540f1a6d616f962ea105d542f76f38f5` | `c2bf33307430244d7f02d59e45bf5af90555f0bda3b8682ebae93ad85383d4ba` |
| `apps/macos/Sources/OpenClaw/NotificationManager.swift` | `43f24be89095d8f772dea47a9f2e57f26546c83b` | `c41aaec76163c94f94b2ad9b3bae73e8ff57c8a3fbb1c56d0edbd33f64c50694` |
| `apps/macos/Tests/OpenClawIPCTests/MacNodePermissionTests.swift` | `2d38929312c367cb5b20da4d87169e95fab2c860` | `886c77a376b231d8d991663924d9ccc56a04d88d1bde7ea8e67e688afe573548` |

La referencia distingue una presentación superpuesta del aviso del sistema.
En el segundo caso, comprueba el permiso sin pedirlo durante la invocación
y reconoce la aceptación al encolar el aviso. Jarvis conserva la vía de
macOS con permiso explícito del dueño y exige además comprobar la entrega.
La superposición, sonido y prioridad quedan fuera de esta comprobación.
No se ejecutó OpenClaw.

### Implementación y pruebas de OC-41C

El destino que devuelve `node_describe` para avisos está ligado al dueño,
al chat y a la generación de la presencia. Retirar y volver a anunciar la
sesión invalida el destino anterior. El Mac comprueba el permiso, solicita
una comprobación firmada del trabajo y vuelve a consultar el permiso
antes de enviar. El botón de permiso es independiente de la aprobación.
La publicación usa un identificador nuevo con el prefijo `jarvis.device.`
separado de los avisos que abren chats.

El cliente busca el identificador en hasta diez consultas durante dos
segundos y vuelve a comprobar el permiso al encontrarlo. Si la entrega
queda sin confirmar, retira la solicitud pendiente y no vuelve a enviarla.
El recibo conserva la incertidumbre si se pierde la autoridad tras el
despacho. Los dos perfiles deben ejecutar la revisión actual para probar
este comportamiento. Un receptor anterior no hace la comprobación nueva.

Las selecciones supervisadas pasaron 136 casos Python, incluida una ruta
firmada por TLS local, con una omisión de multidifusión específica de
Ubuntu. Los 40 casos Swift incluyen permisos, cancelación, identificador
ajeno, pérdida de permiso, rechazo de recibos y presentación del panel a
260 puntos. El centro de avisos fue sintético. Falta comprobar la entrega
y la revocación reales con el permiso del dueño.

El supervisor interrumpió el primer intento de Swift por la variación
global del espacio libre. Se comprobó que ya no había procesos usando el
volumen y se desmontó sin forzar. Se conservó el recibo original y se
retiró solo la imagen de esa ejecución. El segundo intento mantuvo la
cuota de 2 GiB y el plazo de 600 segundos. Alcanzó 769.474.560 bytes de
pico en la cuota y terminó con limpieza confirmada.
