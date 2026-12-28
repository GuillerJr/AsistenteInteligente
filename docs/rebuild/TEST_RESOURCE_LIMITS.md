# Pruebas con presupuesto de recursos

Decisión del dueño del 27-10-2026: no repetir las suites completas en este Mac.
Se cualifica cada commit en GitHub Actions, tanto en Ubuntu como en macOS. Las
pruebas locales son selecciones explícitas, pequeñas y supervisadas. Este cambio
no reduce los criterios funcionales de la fase A ni permite dar por aprobada una
CI que todavía no terminó.

## Incidente y límites de la atribución

Durante la actividad de pruebas se observaron episodios de caída de espacio libre
desde unos 175 GiB hasta aproximadamente 1,5 GiB. El dueño identificó su relación
con las pruebas. El inventario acotado halló 18,785 GiB asignados a temporales
propios de pruebas y desarrollo; se retiraron 2,862 GiB de cachés reproducibles
identificadas, conservando perfiles, fuentes, respaldos y evidencia.

El registro del sistema confirmó que `com.apple.TMCacheDelete` liberó
180.433.907.712 bytes. Eso prueba una liberación de almacenamiento retenido por
Time Machine, pero no identifica los archivos originales ni demuestra cuántos
bytes escribió cada prueba. No se borraron ni desactivaron los respaldos del
dueño. El informe acotado quedó en
`/private/tmp/jarvis-storage-diagnosis-20261027.json`.

La revisión `89021c6` aprobó antes de este cambio 2674 pruebas Python y 399 Swift
en la [CI de Ubuntu/macOS](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/40546090306).
En Swift hubo una omisión declarada: Chrome real requiere opt-in. No se repite
esa suite completa en el Mac para validar el nuevo supervisor.

## Contrato del supervisor

Los perfiles sintéticos del programador y sus hooks deben usar el
temporal del supervisor. Las pruebas con zonas horarias necesitan leer
la base pública de zonas del sistema incluso si macOS enlaza la ruta
de `/usr/share` a una versión de `zoneinfo` en otro directorio. El
permiso debe limitarse a esa base y conservar la cuota de escritura.

`script/test_resource_guard.py` es el punto de entrada. Distingue `local` y `ci`;
una ejecución local exige selección y rechaza la suite completa. La admisión de
pytest se comprueba antes de crear fixtures. CI exige el checkout y SHA del job;
esa comprobación previene errores de invocación, no es una frontera de seguridad
frente a código del mismo usuario que manipule su entorno.

La ejecución local tiene una cuota física privada, un plazo, vigilancia del
espacio libre y salida acotada. Python usa una cuota física de 1 GiB, vigilancia
de hasta 768 MiB asignados y 180 s; Swift admite hasta 2 GiB y 600 s. Una ejecución que agota el
presupuesto falla; no se amplía la cuota ni se repite automáticamente.

Los recibos identifican la selección, el árbol completo comprobado y el motivo
de cierre. Cambiar HEAD, el índice o fuentes no ignoradas invalida la identidad
anterior. Un resultado focal no equivale a cualificación completa.

Los temporales pertenecen a una ejecución nueva. La limpieza exige identidad
física y cierre comprobado. La custodia incierta se conserva y se informa; no se
borra mediante un glob global. Las cachés reproducibles pueden retirarse tras
confirmar el cierre. Se conserva un diagnóstico acotado separado del corpus y
de las credenciales sintéticas.

El supervisor limita su proceso y recursos propios. No certifica el cierre de
descendientes que eludan deliberadamente su grupo ni el consumo total de otros
programas del Mac; el espacio libre del volumen también se vigila por esa razón.
La medición local usa el volumen APFS completo mediante descriptor, sin recorrer
ni cambiar permisos de los fixtures mientras corren. En CI se vigila la caída de
espacio libre del runner: es un presupuesto de vigilancia, no una cuota física.

En el flujo principal de CI, la suite Swift completa dispone de 900 segundos
para compilar y ejecutar los casos con el mismo presupuesto de 6.144 MiB.
El diagnóstico focal de medios y el perfil local conservan sus plazos.

En CI, las pruebas Swift conservan al inicio del diagnóstico los nombres
de hasta 20 casos fallidos de XCTest. Si XCTest informa dónde falló
una aserción, añaden el nombre del archivo Swift y la primera línea
afectada. El prefijo comparte el límite de 256 KiB con el resto de la
salida y omite los directorios, argumentos y textos de las aserciones.
La captura local y los límites de los procesos se mantienen.

## Flujo de validación

1. Fuentes y AST en RAM, Ruff sin caché e identidad del árbol en los hooks.
2. Selección focal local explícita bajo el supervisor.
3. Commit y push del árbol congelado, sin modificar ni instalar durante pre-push.
4. Suites completas, paquetes y bundle en CI para ese mismo commit.
5. Registrar el resultado remoto antes de afirmar que la cualificación terminó.

No se reinstala la app del dueño para comprobar estos controles operativos.

La distribución autocontenida dispone de una exportación separada, exclusiva del
build remoto de CI: hasta 2.304 MiB y 65.536 entradas, con el manifiesto del runtime
y el SHA del checkout verificados antes y después de copiar. La exportación de
desarrollo/local conserva 256 MiB y 10.000 entradas. El flag productivo se rechaza
en perfiles locales, tipos distintos de build o rutas distintas de `output/Jarvis.app`.
Esto no amplía cuotas, plazos ni permisos locales. El ensamblado y smoke de
traslado del producto comparten su presupuesto remoto explícito de 8 GiB/1.200 s.

## Comprobación local del incremento

Pasaron **65 casos focales en 4,647 s**, con pico de temporales asignados de
**1.802.240 bytes**. La ejecución real usó APFS y Seatbelt, conservó la identidad
del árbol y confirmó cierre del grupo, desmontaje sin fuerza y retirada de su
imagen. Se verificó el recibo contra ese mismo árbol antes de editar esta nota.

- Recibo: `/private/tmp/jarvis-test-resource-501-68a1d7e5af41/jarvis-test-evidence-amheph8p/receipt.json`.
- SHA-256: `50a6f5bb6db804971df05a37ba064e6bcede5c2006f845c29ad2fc1bb5acf4c2`.
- Selección: pruebas del supervisor y admisión, más dos casos de metadatos de
  `test_clean_base.py`. La cualificación completa del commit sigue dependiendo
  de CI; esta selección no la sustituye.

Los intentos anteriores fallaron antes de crear fixtures y cerraron sus cuotas.
Permitieron corregir la consulta de señal al padre fuera de Seatbelt, el uso del
shim de Git que pedía licencia de Xcode y la diferencia entre ignores del HOME
real y el privado. Se usa Git real con configuración global/sistema desactivada
para esta comprobación, sin modificar la licencia ni preferencias del dueño.

El tercer problema hizo que un cálculo leyera involuntariamente bytes de
`.claude/settings.local.json` para su hash, sin mostrar ni conservar el contenido.
La ruta quedó excluida canónicamente en `.gitignore`; si aparece versionada, el
supervisor la rechaza antes de abrirla. Una regresión exige explícitamente cero
lecturas de ese archivo sintético. No se abrió de nuevo la configuración privada.

La revisión posterior encontró una incompatibilidad de arrays opcionales con
`/bin/bash` 3.2 de macOS. Se corrigieron ambos wrappers y pasaron **cuatro casos
adicionales** que ejecutan ese shell con un supervisor de stub, sin Swift real.
Su ejecución supervisada terminó en 1,636 s, pico de 57.344 bytes y cierre
confirmado. Recibo `jarvis-test-evidence-o8ii8v1h/receipt.json` en el mismo
registro privado; SHA-256
`1bc57adf71751c8a8726f0d43b41e0cc5308bd5cd4a530dca2370ad298b7f171`.
La salida ya acotada del supervisor se publica en el log de CI para poder
diagnosticar fallos después de limpiar el directorio de trabajo de ese runner.

La primera CI del supervisor detectó fixtures con directorios `000`: el recorrido
para medirlos y la limpieza podían fallar, ocultando además el diagnóstico. Se
separó medición de recorrido, y la limpieza sólo restablece permisos de directorios
propios después de confirmar el cierre, sin cambiar archivos ni seguir enlaces.
Un error de limpieza conserva diagnóstico, recibo y custodia pendiente.
Pasaron **ocho regresiones en 1,54 s** (2,102 s bajo supervisor), con 3.600.384 bytes
de pico del volumen y desmontaje confirmado. Recibo `jarvis-test-evidence-7tedm_1z/receipt.json`
en el registro privado; SHA-256
`19c2b412f4b5c3f1be910b26a325a95731c09bfc37b6f512ffd2fe6da1541781`.

La siguiente CI completó los 2748 casos Python y conservó correctamente recibos,
salida y limpieza. Detectó dos fixtures del limitador que confundían el volumen
general del runner con una cuota aislada. Sus metadatos APFS ahora se simulan
explícitamente y el caso de plazo usa disponibilidad estable; se mantienen niño
real, permisos `000`, salida 7, señal y cierre. Las tres variantes focales pasaron
en 1,60 s, con cuota real de 64 MiB vigilados, volumen APFS y cierre confirmados.
Recibo `jarvis-test-evidence-a1m5i2fj/receipt.json` del registro privado; SHA-256
`c2f57a4fe2766546a704bc6d958fe5696924d53e11c4d80ce62544da453d4620`.
No se elevan los presupuestos ni se omiten los casos para resolver esa diferencia.


## Excepción focal de frameworks de medios — 4 de noviembre

El dueño autorizó pruebas locales cuando la comprobación no pueda completarse
en CI. Esto no habilita una suite completa ni una compilación productiva local.
El opt-in `--native-media-frameworks` sólo admite perfil `local`, tipo `swift`
y la selección literal `NativeMedia(Executor|Diagnostics)Tests`. Se liga al
Python de `.venv`, al supervisor, al wrapper del repositorio y a su argv exacto;
`admitted-exec` y el child vuelven a comprobarlo antes de preparar claves.
Se rechazan `--full`, filtros repetidos o distintos, `--skip-build`, argumentos
extra, modelos, lecturas adicionales y exportaciones antes de crear la cuota.

Sin el segundo opt-in host, este modo añade únicamente `mach-lookup` de `com.apple.lsd.mapdb`, el servicio
XPC `com.apple.coremedia.videoencoder` y emisión de extensión **de lectura**
`com.apple.app-sandbox.read` para la caché de XCTest dentro del HOME de la cuota:
`<cuota>/home/Library/Caches/com.apple.dt.xctest.tool`. No añade IOKit, permisos
TCC, credenciales, red externa ni preferencias privadas. Se conservan 2 GiB,
600 segundos y vigilancia de caída de espacio libre; los permisos por defecto
y de CI no cambian. Las lecturas públicas exactas del recibo de licencia de Xcode
y sus dependencias Apple se registran por separado en el código del supervisor;
no aceptan licencias ni cambian la configuración del dueño.

Los servicios XPC de Apple quedan fuera del grupo propio supervisado. Sus cachés
y demás efectos no se declaran confinados por la cuota APFS ni cerrados por el
cierre del grupo. La vigilancia del volumen continúa activa; el recibo declara
este límite. El diagnóstico DEBUG sólo emite campos cerrados, códigos y hasta
dos errores subyacentes, con un máximo de 1024 bytes, sin texto, imágenes, rutas
o información arbitraria del error.

Pasaron 47 regresiones de admisión tras retirar las concesiones experimentales
de IOSurface (`5erz26uz`, 1,609 s de supervisor, pico 4.030.464 bytes) y 56 casos
restantes (`h4asho24`, 5,408 s, 5.156.864 bytes). Son **103 casos focales**, con
cierre e identidad confirmados. Recibos preservados bajo
`/private/tmp/jarvis-product-ci-20261104/local-receipts/`; SHA-256 respectivos:
`19b9adb071b82dce6f322de30c4100c928c40aefeb43e78f75c6da79ea63f4a6`
y `2addfca3e1de962ae34cdf1ad2e2002b6f081922adc223eb9b18b1ffbba3a9e5`.

Los primeros focales reales de medios ejecutaron 24 métodos en cada intento y
fallaron: Vision reprodujo `objc_missing_error` código 0 con CPU y selección
automática; el fixture de vídeo local devolvió AVFoundation -11834. Añadir
IOSurface no mejoró el resultado y esas concesiones se retiraron. Las nuevas
sondas completion/accurate/fast sí compilaron y se ejecutaron: 26 métodos, ocho
fallos en cuatro métodos (`defi_ebn`, 87,833 s, pico 621.158.400 bytes). Preciso
revisión 3 devolvió `objc_missing_error` código 0; su callback se llamó sin error
ni resultados. Rápido revisión 3 devolvió Vision 8 (`VNErrorNotImplemented`) en
perform y callback. Ambos admitieron `en-US` y revisiones `[1,2,3]`; ningún modo
confirmó el marcador. No hay fallback ni causa acreditados. El recibo archivado
conserva SHA-256
`10142e643c798da31584792fa45103a91133309b7c2cab8e6062ecadf93322a5`,
identidad del árbol y cierre confirmado; no cualifica un commit posterior. No se amplían
presupuestos ni se omiten afirmaciones para convertir estos fallos en positivos.
La poda del registro conserva un conjunto acotado de ejecuciones cerradas: los
recibos necesarios se archivan antes de nuevas pruebas. `bk3xmch4` e `iivyc0c5`
ya no estaban disponibles al archivar; sus observaciones de herramienta se
conservan como tales, sin afirmar que sus archivos originales persisten.


## Control host de medios y comparación con REA

El segundo opt-in `--native-media-host-runtime` exige también
`--native-media-frameworks` y la misma admisión local exacta de argv/filtro. No
admite suite completa, otros comandos, modelos ni exportaciones. Ejecuta sólo
el harness sintético fijado sin Seatbelt: conserva volumen privado de hasta
2 GiB, plazo de hasta 600 s, vigilancia de espacio, identidad, salida acotada
y cierre del grupo, pero **no confina filesystem, red ni XPC**. Las escrituras y
cachés de servicios Apple externos tampoco quedan encerradas por esa cuota.
El recibo declara `host_runtime_without_seatbelt` y no genera `quota.sb`;
no se describe como sandbox ni altera permisos del producto, TCC o el modo
local por defecto.

El par de controles de la [evidencia REA seleccionada](qa/native-media-local-comparison-20261104/REA_SUMMARY.json)
conserva `source_before` completo idéntico, fingerprint
`0799023ef089e760b6c16d372104e312e0fec0e15bbd1fc3bb23de8f60ccb74d`:
host `17yrwu7m` aprobó 26 métodos en 63,648 s (149,760 s de supervisor,
617.152.512 bytes de pico); Seatbelt `407fo4a2` volvió a tener ocho fallos en
25,789 s (89,999 s, 616.304.640 bytes). Ambos conservaron las fuentes y cerraron
normalmente. Recibos respectivos SHA-256
`e5f53215f302218129131ba294cfcd0053813b5de3c2872d9e715649d05d5cfc`
y `ee612838b83938b599e957aaf711d2dcbab32d5d50d1d883e0fc4f0947745a8e`.
La comparación delimita una diferencia de aislamiento agregado local, sin
identificar una regla concreta; REA conserva filesystem/procesos como UNKNOWN.
No demuestra la causa de CI ni de otro entorno.

Las regresiones del supervisor pasaron en dos selecciones: 89 casos en
`uo81zgnv` (1,853 s, 4.325.376 bytes) y 57 en `xug6zje4` (6,049 s,
5.197.824 bytes). Son 146 casos, sobre sus propios árboles registrados. Los
once casos del selector del workflow, ocho nuevos, pasaron separadamente en
`ijgtg_ac` (1,788 s, 3.469.312 bytes). No se presentan como una suite integrada
ni como ejecución real del Xcode27.2 remoto. La opción sólo pertenece al workflow
manual focal; la CI principal mantiene sus suites, builds y gates.

El contraste remoto sigue pendiente: el host físico usa macOS/SDK27.2; la CI
observada usa macOS27.0.1/SDK27.0. En la CI46c10a1 el rápido revisión3 sí
reconoció el marcador, mientras el preciso devolvió nilObjC0. El positivo físico
no modifica la política OCR del producto ni certifica una corrección por SO/SDK.
El estado real del entorno solicitado se leerá del recibo remoto tras el dispatch.
Los controles H y G siguen separados: H cerró normalmente pero no se cualifica
por el watcher fallido y la selección GUI sin causa establecida; G queda NOEXEC.
