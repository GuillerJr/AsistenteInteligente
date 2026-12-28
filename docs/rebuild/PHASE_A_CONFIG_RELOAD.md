# A-05 · Persistencia y recuperación de la configuración

## Referencia estática con REA

El lote [OC-45](REA_COVERAGE.json) cubre trece fuentes TypeScript de
OpenClaw en el commit `1e3ff306abaff29f03e7668d53b01c07f10294ac`.
La extracción con `git show` se limitó a una carpeta temporal privada.
Se cotejaron los identificadores Git de los blobs y las huellas SHA-256
de las fuentes con los módulos que analizó REA. El clon se conservó
intacto y no se ejecutó OpenClaw.

### De la revisión a la recarga

| Momento | Comportamiento observado en la referencia |
| --- | --- |
| Revisión de partida | [`config-write-snapshot.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/config-write-snapshot.ts#L8-L56) comprueba la revisión presentada frente a la huella proyectada cuando el archivo ya existe. Si difieren, invalida la caché de lectura y pide repetir `config.get`. |
| Escritura concurrente | [`config-write-flow.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/config-write-flow.ts#L163-L213) pasa la huella de la instantánea al reemplazo. [`mutate.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/mutate.ts#L759-L808) vuelve a comprobar la base bajo el bloqueo de mutación. |
| Publicación | [`io.write.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.write.ts#L446-L545) distingue la preparación de la publicación. [`backup-rotation.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/backup-rotation.ts#L30-L80) intenta conservar los bytes anteriores en un temporal privado. Si falla esa preparación y la limpieza tiene éxito, la publicación puede continuar. El reemplazo admite sincronizar archivo y directorio. |
| Aplicación | [`io.runtime-write-finalization.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.runtime-write-finalization.ts#L62-L138) relee la configuración y distingue persistencia y activación. La publicación incluye la huella persistida, el estado anterior y la indicación de activación diferida. |
| Arranque | [`io.load.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.load.ts#L78-L164) lee y valida los datos. [`config-reload-initial-source.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/config-reload-initial-source.ts#L6-L43) coteja la huella raíz, las inclusiones y la configuración aceptada. Si detecta una discrepancia o falla la lectura y la observación sigue vigente, pide una nueva observación. |

### Recuperación y límites

- Tras publicar, [`io.snapshot.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.snapshot.ts#L428-L488) compara la huella actual con la
  recién escrita antes de restaurar. Un cambio posterior impide deshacer
  la escritura sobre esa versión distinta. Si la base no existía,
  la reversión puede retirar el archivo nuevo.
- [`io.write-safety.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.write-safety.ts#L62-L90) distingue restauración confirmada, omitida e
  incierta. Solo intenta revertir los efectos asociados tras confirmar
  que el archivo se restauró.
- Recuperar una copia anterior es otra operación.
  [`io.observe-recovery.ts`](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.observe-recovery.ts#L448-L496) exige que el archivo `.last-good` coincida con la
  huella registrada de la versión válida y que se acepte el candidato
  preparado. El modo de solo lectura bloquea ese camino.

La revisión obsoleta por cambio de contenido y el vencimiento de una
aprobación humana son condiciones distintas. Esta selección no acredita
un plazo común de aprobación ni el comportamiento del disco ante un
corte de energía. La persistencia de Jarvis se comprueba por separado.

REA procesó 239.299 bytes, 25.474 nodos del árbol de sintaxis y 779
hallazgos, sin errores de análisis. Registró 4.758 incógnitas semánticas.
El lote conserva las trece rutas, tamaños, huellas y nodos de fuente.
Quedaron dependencias fuera de la selección.

| Registro | Identificador |
| --- | --- |
| SHA-256 de la partición | `ba4500874ab92d8f793fb4e51a83e90a439d1b3d5b13fb366db384b494e9cf9a` |
| Análisis REA | `ev_2f16774b315ce2785c7273c08d6ee0d48d6cc5c89825aa1d2af14021e2d27d4e` |
| Resumen REA | `ev_499677685299b5d4b08a7dd6d6ad76e28f84de39741b0d8a2c441dc8e025e85f` |
| Vista de módulos REA | `ev_096ef38dad4be06fade9ad8d5de29d31151b8b80128d4d20d279075efab79b90` |

## Qué comprueba Jarvis

La preferencia de A-05 es la carpeta predeterminada del perfil. El
[asistente](../../src/jarvis_core/setup_assistant.py) la cambia mediante
`setup.workspace.review`, `setup.workspace.decide` y `setup.workspace.result`.
Los clientes consultan `workspace.get`. Una conversación con carpeta propia
mantiene su selección. El [gateway](../../tests/test_device_model_tools.py)
conserva la consulta de datos públicos y de esquema por ruta.

El [escritor](../../src/jarvis_core/config.py) toma el bloqueo del perfil y
valida la revisión. Sincroniza y cierra un temporal privado, relee el documento
vigente y comprueba la autorización justo antes de reemplazarlo. Un error en
el reemplazo se considera definitivo solo si el mismo temporal sigue presente
y la configuración sigue siendo la de partida bajo el bloqueo. El
[servicio](../../src/jarvis_core/service.py) cambia la carpeta en uso tras
sincronizar el directorio.

| Caso | Resultado exigido |
| --- | --- |
| Aprobación vigente | Un segundo cliente con identidad distinta ve la selección y los chats nuevos del dueño principal la heredan. |
| Carpeta privada inválida o revisión desactualizada | Rechazar el cambio y conservar el archivo vigente, incluida la modificación que invalidó la revisión. |
| Caducidad con el temporal ya preparado | Devolver `expired`, retirar el temporal y mantener la selección y los vínculos anteriores. |
| Escritura parcial, error al sincronizar o cerrar el temporal, o fallo confirmado al reemplazar | Mantener el documento y exigir una revisión nueva. El asistente permite recuperarse sin reiniciar. |
| Reemplazo sin acuse o error al sincronizar el directorio | Devolver `unknown`, bloquear nuevos cambios y conservar el documento publicado. Al arrancar se vuelve a leer el perfil. No se intenta sobrescribir el documento ni se reutiliza la autorización. |

## Validación y límites

La [integración de reinicio](../../tests/test_config_restart.py) comprueba
el cambio por IPC firmado en disco real. Introduce una referencia sintética
en la bóveda. La [primera ejecución](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52289055115)
mostró que crear un chat durante la revisión cambia la generación del
perfil. Se comprueba por separado el rechazo de esa decisión y el de una
edición del documento con la generación estable. La prueba simula
`ENOSPC` exclusivamente al reemplazar el documento.
Cierra el servicio, inicia el CLI en otro proceso y verifica su PID y la
identidad física del perfil. Las dos identidades se vuelven a conectar.
Se comprueban los bytes del documento y la bóveda, el arranque bloqueado,
la recuperación de la referencia por su titular, el rechazo de la decisión
anterior y una nueva selección con autorización independiente. También se
buscan los valores sintéticos en los recibos y en el archivo de configuración.

Las [pruebas del asistente](../../tests/test_setup_assistant.py) cubren el
plazo, la revocación, el reintento en caliente y la pérdida de confirmación.
Las [pruebas de archivo](../../tests/test_config.py) cubren el cierre,
la sincronización y una edición independiente durante la preparación.
Las [pruebas de la bóveda](../../tests/test_secret_management.py) conservan
el control de acceso entre clientes.

La [CI de la primera integración de A-05, `ba24cc5b`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52297864996)
pasó en Ubuntu y macOS. Este recorrido de A-05 utiliza un perfil desechable,
sin inferencia, cuentas externas ni datos del dueño. Los errores de E/S
se inyectan sin llenar el volumen. El reinicio es del servicio. Quedan
fuera los cortes eléctricos, el fallo físico del dispositivo y la recarga
de todas las preferencias de otros módulos.

## Reinicio tras una publicación incierta

El caso anterior de falta de espacio terminaba antes del reemplazo. Había
otro intervalo de fallo. Si el archivo ya estaba publicado, el asistente
podía devolver `unknown` mientras otro cliente aún veía la carpeta anterior
como disponible. También un error al cerrar el bloqueo podía ocultar que
el archivo ya había cambiado.

Jarvis relee el archivo por el descriptor del directorio después de
sincronizarlo y antes de activar la selección. Comprueba tanto la identidad
del archivo publicado como los bytes propuestos. Si pierde la confirmación
o falla la activación, el servicio marca `ready: false` y cierra la admisión
de trabajo. El cliente de origen aún puede consultar su recibo. Las
decisiones repetidas se rechazan. La configuración anterior no se restaura
automáticamente porque podría borrar una edición más reciente.

La [prueba con dos clientes](../../tests/test_config_restart.py) inyecta
por separado la pérdida del acuse de reemplazo, el fallo al cerrar el bloqueo,
el fallo de activación y una edición válida posterior. Exige una sola
publicación, el bloqueo de `workspace.get`, `workspace.set` y `sessions.create`
y la ausencia de sesiones nuevas durante la incertidumbre. Tras el cierre
del servicio, el nuevo proceso debe leer la última selección válida, admitir
chats nuevos y conservar los bytes y el inodo sin repetir la decisión.
Los [casos de archivo](../../tests/test_config.py) añaden la sustitución
por otro archivo de contenido idéntico, el fallo de relectura y el fallo
de cierre del directorio. Validar esta ampliación en la [CI del commit
que incorpora estos casos](https://github.com/GuillerJr/AsistenteInteligente/actions/workflows/ci.yml).

### Contraste con REA · OC-46

Se revisaron cuatro archivos de pruebas de OpenClaw del mismo commit que
OC-45, sin ejecutarlos. Los contratos de referencia distinguen la
[conciliación al arrancar y el fallo de relectura](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.write-reread.test.ts#L172-L271)
del [reemplazo con contenido idéntico durante la recuperación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.write-reread.test.ts#L399-L483).
Otros casos comprueban la [identidad del destino](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.write-effects.test.ts#L183-L216),
el [resultado de una compensación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.write-errors.test.ts#L5-L36)
y la [conservación del original ante errores de recuperación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/config/io.snapshot.recovery.test.ts#L417-L456).
En Jarvis la recuperación elegida es volver a leer un perfil válido al
reiniciar. Este alcance no acredita la reparación automática de JSON corrupto.

[OC-46](REA_COVERAGE.json) registra cuatro huellas de fuente contrastadas
con Git, 48.625 bytes, 7.156 nodos de sintaxis, 136 hallazgos, cero errores
de análisis y 1.860 incógnitas semánticas. Las dependencias externas
quedan fuera del análisis.

| Registro | Identificador |
| --- | --- |
| SHA-256 de la partición | `01713dddc017971ed585cb09521aab7ed3a5f1d45e40d36f54e2eac484ccb5a6` |
| Análisis REA | `ev_d8228adf10ad8143b942bfc74596387ced2e2b59b2a5c765e59f477c048291e3` |
| Resumen REA | `ev_b4e88949329da3df7e83bfb0a9beed1cc97bf739031cb8e98ab37ee12c74536e` |
| Vista de módulos REA | `ev_16ff7654a764bee3d42bab0d6ecf46cdd2ec55c1bd6e192956414db257345d87` |
