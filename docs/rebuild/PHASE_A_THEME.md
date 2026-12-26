# Temas de perfil

El punto 23 del [cruce de herramientas](OPENCLAW_TOOL_CROSSWALK.md)
estudia cómo seleccionar, importar y revisar el tema de un perfil.
El tema de un panel tiene un contrato separado.

## Evidencia estática de OpenClaw

REA examinó dos selecciones de objetos de Git de la revisión
`1e3ff306abaff29f03e7668d53b01c07f10294ac`, árbol
`197c70097790e30087bbef323b0f2cc5148ab9b7`. El registro guarda las
huellas y blobs, el Evidence ID de cada resumen y las vistas de
módulos consultadas. Quedan abiertos los imports fuera de la selección
y el comportamiento en ejecución. [Registro REA](REA_COVERAGE.json)

| Lote | Alcance | Evidence ID padre |
| --- | --- | --- |
| OC-39M | Seis fuentes TS, 36.316 bytes, cero fallos de análisis y 949 incógnitas semánticas. Herramienta, autoridad del perfil, precondiciones y persistencia. | `ev_25b956f5e11eee0c621c9a1bbe58be589c684fdeb1437f87a20049c58e05b976` |
| OC-39N | Ocho fuentes TS, 52.852 bytes, cero fallos de análisis y 1.141 incógnitas semánticas. Formato, catálogo, importación y aplicación web. | `ev_36ca73041b59f4962d77275960aa7e83b3d9b23744bf5ded02e850a10f024d04` |

La herramienta expone `list`, `get`, `set` e `import`. El catálogo
reúne temas propios del producto, de plugins y personales. La
inspección devuelve la definición cuando está disponible. El perfil
se resuelve a partir del solicitante autenticado o de un participante
admitido y se vuelve a comprobar durante la escritura. El servicio
puede consultar el catálogo del gateway cuando falta un perfil
autenticado. Los cambios personales sí requieren su identidad.
[Herramienta](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/agents/tools/theme-tool.ts#L17-L108) ·
[Identidad y catálogo](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/themes.ts#L47-L114)

La importación normaliza la definición y usa el identificador
`user/<slug>`. Una petición puede guardar la definición y cambiar la
selección en la misma actualización. La escritura comprueba los
valores de preferencia esperados y conserva el estado anterior ante
un conflicto. `set` puede cambiar ID o modo por separado, o borrar
uno de los overrides. Una petición que fuerza un modo incompatible
se rechaza. La respuesta `application: "saved"` acredita el guardado.
[Selección y persistencia](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/themes.ts#L116-L216) ·
[Cambio e importación](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/gateway/server-methods/themes.ts#L246-L354) ·
[Precondiciones](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/src/state/user-preferences.store.ts#L164-L224)

Una definición contiene al menos una paleta clara u oscura. Cada
paleta declarada exige 19 colores semánticos y admite dos familias
tipográficas opcionales. La normalización limita el tamaño y
valida los valores antes del almacenamiento. La importación web
desde tweakcn es una ruta distinta de la definición pasada por la
herramienta. El cliente acota la descarga, comprueba su origen,
interpreta los datos y vuelve a validar los tokens antes de generar
reglas de estilo.
[Validación de la definición](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/packages/gateway-protocol/src/theme.ts#L315-L464) ·
[Importación web](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/pages/config/custom-theme-import.ts#L51-L124) ·
[Aplicación de estilos](https://github.com/openclaw/openclaw/blob/1e3ff306abaff29f03e7668d53b01c07f10294ac/ui/src/app/custom-theme.ts#L178-L215)

## Contrato local de Jarvis

`theme` se ofrece al dueño principal firmado en un chat privado
persistente. `list` devuelve el catálogo y la revisión del perfil.
`get` consulta la selección o la definición de un tema por su
identificador. Las consultas son de sólo lectura.

| Acción con aprobación | Efecto |
| --- | --- |
| `import` | Guarda un identificador nuevo. Conserva la selección vigente, salvo si se aprueba `apply: true`, que guarda y selecciona en la misma escritura. |
| `set` | Selecciona un tema guardado y un modo de apariencia. `id: null` selecciona la apariencia nativa de Jarvis. El modo puede seguir al sistema o fijarse en claro u oscuro. |

La revisión nativa muestra la propuesta y sus paletas. Cada cambio
fija la revisión observada del perfil y requiere aprobación nueva.
Si la revisión queda obsoleta, Jarvis pide una propuesta basada en
el estado vigente. Un rechazo o una validación fallida conserva el
tema anterior. El recibo distingue el guardado de la presentación
en una ventana.

El catálogo admite hasta 16 temas. Cada definición aporta nombre,
descripción, paleta clara y paleta oscura. Cada paleta tiene ocho
roles obligatorios con valores sRGB opacos `#RRGGBB`.

| Roles | Superficie nativa |
| --- | --- |
| `background`, `foreground`, `secondary_foreground` | Fondo y textos de la conversación. |
| `surface`, `surface_foreground`, `border` | Paneles y contornos. |
| `accent`, `accent_foreground` | Acento de controles y texto sobre el acento. |

Los pares de texto y los acentos previstos deben alcanzar un
contraste de 4,5 a 1. La tipografía elige entre las familias nativas
`system`, `rounded` y `serif`. Los Ajustes muestran la selección del
perfil y la interfaz observa el estado persistido en
`configuration.json`. Estas preferencias quedan fuera de la copia
saneada de recuperación. Una configuración que ya guarda temas
requiere un binario que reconozca ese campo.

Este incremento cubre datos declarativos de apariencia en macOS.
El recorrido de importación del chat usa definiciones declarativas.
Las fuentes de Ajustes se describen al final.

## Cualificación de temas en macOS

La prueba de `354cf272` conecta el servicio de Jarvis y el cliente
de escritorio por IPC firmado. Usa un perfil aislado y un proveedor
sintético. SwiftUI renderiza fuera de pantalla las vistas de
producción de revisión y de apariencia de Ajustes en macOS.

| Paso | Comprobación |
| --- | --- |
| Revisar e importar | La propuesta muestra las paletas clara y oscura. Se verifican los píxeles de fondo, superficie y acento en cada muestra. La aprobación guarda el tema y conserva la selección vigente. |
| Aplicar en claro y oscuro | Cada modo exige una aprobación propia. La apariencia de Ajustes renderiza los colores del modo seleccionado incluso con el esquema opuesto en su entorno. El servicio registra la decisión y el recibo de cada cambio en la ejecución correspondiente. |
| Rechazar | Rechazar otra importación que proponía cambiar al modo claro deja intactos la revisión, el catálogo y la selección oscura. La prueba nativa vuelve a comprobar la paleta activa. |
| Reiniciar | Se cierra y reabre el servicio con el mismo perfil. Un cliente de escritorio nuevo recupera el tema, la revisión y el modo oscuro, y vuelve a renderizar su paleta. La prueba Python comprueba que los bytes de `configuration.json` se mantienen tras el rechazo y la reapertura. |

La selección Python focal pasó 20 casos en 8,18 s. El supervisor
registró un pico temporal de 3.739.648 bytes y confirmó la limpieza.
La primera ejecución aprobó las decisiones y la persistencia, pero
falló al comparar colores con `NSBitmapImageRep`. El control corregido
convierte el renderizado a sRGB explícito antes de comparar los bytes
opacos de la captura. [CI inicial](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43039402700)

Ubuntu aprobó 5.038 pruebas Python con 48 omitidas. macOS aprobó
5.085 con una omitida. Swift registró 879 casos sin fallos y el
caso nuevo de temas pasó en 3,407 s. También pasaron la compilación
del bundle autocontenido y la instalación aislada de wheel y sdist.
[CI de la corrección](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43041856207)

[Prueba de renderizado](../../native/JarvisDesktop/Tests/AppLayoutTests/ProfileThemeTests.swift) ·
[Prueba de persistencia](../../tests/test_profile_themes.py)

## Cualificación con Codex real y ventana nativa

El 16 de noviembre de 2026, el núcleo de `8b308375` usó Codex con
ChatGPT 0.163.0 en un perfil aislado de macOS. El dueño completó el
acceso oficial. Se cotejaron las propuestas, sus decisiones y los
recibos con IPC firmado. Las huellas de los recibos coinciden con los
resultados completos entregados a Codex.
[CI del núcleo probado](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43873403274)

| Paso | Resultado con Codex real |
| --- | --- |
| Importar y revisar | Se revisaron las dos paletas y se aprobó la definición declarativa exacta. El tema quedó guardado en la revisión 1 con el modo del sistema y sin cambiar la selección. Se rechazaron un digest incorrecto y el permiso permanente. |
| Aplicar | Una aprobación por modo guardó claro en la revisión 2 y oscuro en la 3. El recibo registró `application: saved`. |
| Rechazar | Codex propuso importar otro tema y aplicarlo en claro. El rechazo dejó la revisión 3, el catálogo, la selección oscura y los bytes de `configuration.json` intactos. Se rechazó repetir la aprobación. |
| Reiniciar | Se reabrió el mismo perfil, cotejando su dispositivo e inodo. Se recuperaron la configuración byte a byte y los mismos recibos. Un nuevo turno de Codex consultó el tema activo en oscuro. |
| Comprobar en ventana | La app abrió el mismo perfil con la apariencia oscura y mostró la conexión a ChatGPT. Dos turnos iniciados por IPC firmado aparecieron en las tarjetas de la ventana. Se revisaron el destino y las muestras de ambas paletas. Los clics en las tarjetas aplicaron claro y oscuro en esa ventana, con recibos en las revisiones 4 y 5. Desde otra tarjeta se rechazó importar y aplicar en claro. Siguieron iguales la revisión 5, el catálogo, el modo oscuro y los bytes. |

REA observó una sola ventana de la copia de QA. Se conservaron los
identificadores de evidencia y las huellas de las capturas. GitHub
compiló el bundle del núcleo probado y falló al publicar el artefacto
de QA. Para la observación se usó el bundle Swift firmado de
`ed00cad2` con el núcleo de `8b308375`. Se comprobó que los archivos
centrales de tema eran idénticos entre ambas revisiones. La CI de
`8b308375` comprobó por separado los colores sRGB de ambas paletas,
la revisión y la persistencia mediante renderizado SwiftUI.
[Intento de exportación](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43877512870) ·
[CI del bundle Swift observado](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43244929459)

El pico de los recorridos fue de 242.225.152 bytes. Se confirmó el
cierre normal de la ventana y sus procesos, la liberación del bloqueo
del perfil, la ausencia del socket y la retirada del volumen aislado.
[Evidencia y huellas](qa/theme-codex-native-20261116.json)

## Importar desde Ajustes

El 12 de diciembre de 2026 se revisaron con REA el propietario de la
solicitud de importación, su carga y dos fuentes de pruebas de OpenClaw
`1e3ff306`. [OC-40H](REA_COVERAGE.json) registró cuatro módulos, 28.078
bytes, 4.029 nodos AST y 986 incógnitas semánticas. En
`custom-theme-import-owner.ts` la selección reciente y el perfil determinan
si cabe entregar el resultado. Las pruebas de la referencia contemplan una
respuesta tardía y el cierre de la vista. La referencia sigue sin ejecutar.

En Ajustes → General → Apariencia del perfil → Importar tema se puede
seleccionar [este ejemplo JSON de Jarvis](examples/tema-papel.json).
El archivo tiene únicamente `id` y `definition`. Se puede guardar sin
aplicar o elegir sistema, claro u oscuro. El selector abre un archivo
regular del dueño, sin seguir enlaces. Sólo se envían sus bytes al servicio
local y se comprueba su huella antes de mostrar el tema.

También se admite una dirección HTTPS pública canónica sin credenciales,
consulta ni fragmento. La primera revisión sólo permite leer un JSON de
hasta 16 KiB, con un plazo de 12 s, TLS y dirección pública fijada, sin
cookies ni redirecciones. La siguiente revisión presenta la definición
validada, ambas paletas, tipografía, tamaño, destino y SHA-256. El guardado
usa los datos revisados y nunca vuelve a descargar el documento.

Cada decisión está ligada a la identidad principal del perfil, su revisión
y un identificador y digest de un uso durante 120 segundos. Se descartan
las respuestas de una selección sustituida. La configuración se publica
atómicamente. Esta operación de Ajustes no envía el tema a Codex.

`test_theme_imports.py` usa IPC firmado y un servidor TLS de prueba.
`ProfileThemeTests` comprueba solicitud, rechazo, revisión renderizada,
guardado y protección frente a cambios en origen, modo y huella. Siguen
pendientes el selector manual y la descarga desde un origen público real.
El formato excluye CSS arbitrario y fuentes externas.

El [ensayo por IPC con proveedor sintético](qa/paso-2-20261226.json)
rechazó una URL antes de descargar, importó JSON local en claro e invalidó
una revisión al desactivar su extensión. Tras reactivarla, una propuesta
nueva instaló el tema oscuro. La copia persistió al retirar la extensión
y reabrir el perfil. El recibo distingue el tema consultado de la selección
activa. Conserva la revisión y el SHA-256 de la respuesta íntegra sin
duplicar nombres, descripciones ni paletas en el registro.

En el [perfil con Codex](qa/paso-2-codex-20261226.json), el controlador
de prueba revisó la importación por IPC firmado. Rechazó la URL antes de
descargar e instaló un tema claro desde JSON local. Desactivar la extensión
invalidó su propuesta. Tras habilitarla de nuevo se aplicó el tema oscuro
con otra revisión. Codex hizo tres consultas `theme.get`. El tema oscuro
conservó la misma huella tras retirar la extensión y reiniciar. Faltan la
descarga HTTPS real y el recorrido de estas fuentes en Ajustes.

## Temas incluidos en una extensión

El catálogo de la referencia estudiado en OC-39N también aporta temas
desde plugins. En Jarvis, la ficha de una extensión habilitada del perfil
permite revisar sus archivos `themes/<nombre>.json`. El recurso tiene que
declarar `application/json`, pesar entre 1 byte y 16 KiB y contener las
dos paletas validadas. La vista indica el paquete, la ruta y la huella del
recurso. No se ejecuta código ni se consulta una dirección externa.

La aprobación para habilitar el paquete no aplica el tema. Una revisión
independiente fija el agente, el identificador, la revisión y la huella
del paquete, la del documento, el modo y la revisión del perfil. Se vuelven
a comprobar antes de publicar. Deshabilitar, sustituir o retirar el paquete
invalida la propuesta. Una vez aceptada, la copia del tema queda en el perfil
incluso si se retira la extensión.

Pruebas de contrato en `test_theme_imports.py` y
`ExtensionSelectionRaceTests.swift`. Queda comprobar el recorrido manual
en Ajustes con un paquete de QA.
