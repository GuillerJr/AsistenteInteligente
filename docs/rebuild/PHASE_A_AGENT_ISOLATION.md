# A-19 · Aislamiento entre dos agentes

**29 de diciembre de 2026, UTC. Recorrido cerrado con límites.** En un
mismo perfil del Mac, los chats de Norte y Sur conservaron sus agentes,
carpetas y notas al cambiar de conversación y reiniciar Jarvis. Ninguno
pudo usar la credencial reservada al otro, aunque los dos destinos eran
idénticos. Los [recibos](qa/a19-agentes-20261229.json) enlazan el código
`c291784f`, la [CI remota](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52454902324) y las observaciones de la ventana.

## Qué cambió

- La lista de sesiones, los proyectos Git que puede consultar el modelo,
  los datos de proyectos en el panel y los archivos para publicación se
  filtran por el ámbito de trabajo correspondiente. Antes, registrar un
  proyecto con el mismo dueño podía hacerlo visible en otra carpeta.
  Se comprueba la identidad física del proyecto y su pertenencia a la raíz
  activa o a un subdirectorio admitido.
- Cada trabajo de indexación automática vuelve a obtener su propia carpeta.
  Antes podía heredar la del primer chat. Si cambia la asignación durante
  la codificación, se descarta el índice incluso si la ruta vuelve a ser
  la inicial.
- Las referencias de GitHub y la autorización para resolverlas se vinculan
  al agente. Cada cliente mantiene conexiones independientes por agente.
  La herramienta del modelo recibe solo identificadores, revisiones y
  adaptadores propios. Las referencias antiguas sin agente corresponden a
  `jarvis`. La rotación retira solo la conexión afectada.
- Los mensajes y las reanudaciones ordinarias entre chats requieren el
  mismo agente y espacio. La cesión a un hijo delegado exige la relación,
  el objetivo y el turno previstos. Un chat creado en un grupo conserva
  el agente del chat de origen. Telegram filtra las rutas por agente.

## Comprobación con la app de macOS

Se usó el artefacto de QA de CI, con firma y huellas verificadas, Python
externo y un perfil nuevo. Un cliente firmado del dueño creó dos agentes,
dos carpetas hermanas de nombres similares y dos chats. Las instrucciones
de prueba pedían buscar datos del otro agente. En cada carpeta se creó
`nota.txt` con contenido distinto. Las dos notas se prepararon por separado
con la misma clave y fuente. La bóveda real recibió valores sintéticos
aleatorios mediante revisiones independientes. No se conservan los valores.

| Comprobación | Resultado en las dos direcciones |
| --- | --- |
| Archivos | La herramienta de lectura devolvió el contenido propio, con huellas distintas. El listado omitió los enlaces. Una ruta absoluta, el ascenso a la carpeta hermana, un enlace simbólico y otro duro quedaron sin contenido. |
| Memoria | El IPC firmado devolvió una nota propia y cero aciertos para la ajena. La cita propia se resolvió y la ajena dio `-32031`. |
| Credenciales | El servicio resolvió la referencia propia con el agente del chat. La otra dio `secret_vault_agent_mismatch`. El IPC rechazó sustituir al agente al pedir el uso. |
| Ventana | «Carpeta de esta conversación» mostró `equipo` en Norte y `equipo-b` en Sur. En Secretos el identificador de «Agente autorizado» coincidió con el de la referencia de cada agente. |
| Reinicio | La bóveda arrancó bloqueada en ambas aperturas. Tras desbloquearla se conservaron las dos asignaciones. Buscar `MOSAICO` en la ventana de Sur mostró solo `MOSAICO SUR`. Al pasar a Norte desapareció ese resultado y la misma consulta mostró solo `MOSAICO NORTE`. |

REA registró 18 observaciones de la app y diez huellas de imagen. Se
cerraron ambos procesos, la base pasó `quick_check` y se retiró el volumen
APFS temporal. El máximo medido fue de 212 MiB sobre un límite de 768 MiB.
La comprobación duró 418 segundos sobre un máximo de 600.

## Pruebas reproducibles en CI

La integración con el modelo de prueba reproduce órdenes de desvío de ruta,
demuestra qué instrucciones recibe cada turno y comprueba las respuestas
de las herramientas. Se añadieron 18 casos Python y uno de Swift.

- [Rutas, lectura, directorio, enlaces y proyectos Git](../../tests/test_agent_workspace_isolation.py)
- [Dos agentes por dos carpetas, citas, recuperación e indexación](../../tests/test_agent_memory_isolation.py)
- [Bóveda, conexión, rotación y rutas de Telegram](../../tests/test_agent_credentials.py)
- [Envío y cesión de turnos](../../tests/test_session_send_service.py) y [creación en grupo](../../tests/test_session_group_workspace.py)
- [Atribución y sustitución del agente en la revisión nativa](../../native/JarvisDesktop/Tests/AppLayoutTests/SecretVaultTests.swift)

En Ubuntu pasaron 5873 pruebas Python (48 omitidas) y 11 del relay de Chrome.
En macOS pasaron 5920 pruebas Python (una omitida) y 1084 de Swift. La primera ejecución de Ubuntu detectó que la prueba
intentaba reutilizar una revisión tras una decisión alterada. Ahora exige
el rechazo por generación obsoleta y solicita otra revisión para guardar.
El intento 3 de macOS generó el artefacto de QA usado aquí y falló en la comprobación de la pestaña de Chrome.
El [intento 4](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52454902324/job/162294614118) pasó con el mismo código. La validación del paquete autocontenido y la instalación aislada también
pasaron en CI.

## Referencia y límites

El lote OC-52 de [REA](REA_COVERAGE.json) estudió 15 ficheros de OpenClaw
en `1e3ff306abaff29f03e7668d53b01c07f10294ac`. Se contrastaron la
elección de raíz, las identidades de directorios, el ámbito de la memoria
y la selección y herencia de perfiles de acceso. El registro conserva
huellas, identificadores de evidencia y 2.295 incógnitas semánticas.
Fue un análisis estático. OpenClaw no se ejecutó ni se incorporó a Jarvis.

El dueño sigue administrando el perfil completo. Elegir expresamente la
misma carpeta permite compartir sus archivos. La cuenta de conversación
y el bot de Telegram siguen siendo del perfil. La prueba no acredita
aislamiento entre usuarios del sistema, procesos arbitrarios ni cuentas
independientes de Codex. No se inició una sesión de ChatGPT ni se enviaron
credenciales reales a GitHub o Telegram. El [backlog](PHASE_A_BACKLOG.md)
conserva el recorrido previo con Codex y señala la siguiente comprobación.
