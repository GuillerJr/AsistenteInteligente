# Extracción de texto y observación visual

Decisión del dueño, 4 de noviembre: usar el recorrido de OpenClaw en este
punto y retirar el OCR Apple como requisito previo. La implementación propia
prepara texto embebido y píxeles localmente; Codex con ChatGPT interpreta la
vista tras la aprobación del archivo exacto. No incorpora otro proveedor ni
envía audio para transcribir.

## Referencia y diferencia retirada

El [seguimiento OC-26](REA_OC26_PDF_ENGINE_FOLLOWUP.md) documenta el plugin
extractor: OpenClaw extrae texto con `clawpdf` y renderiza páginas para un
modelo con visión. Jarvis conserva ese reparto con código propio y
PDFKit/ImageIO/AVFoundation, sin importar OpenClaw, su plugin ni `clawpdf`.

REA conserva el padre
`ev_fe7be8c0f4004891b7c2345aebb30c60448bbb52566ee0c2ebbbaf69aa149d25`,
la traza `ev_0fe17eb28c8510acc3dd704da1626c4feb0374885c5b8b5ccdcd2ad2c3b894ee`
y la vista exacta del módulo
`ev_1c400bc5cea1bcec69cbcb7476997e13d50bd7a3fc1c071707a030e11c81c2e5`.
Son fuentes inertes del snapshot fijado, no ejecución de proveedores ni
inspección de los binarios internos de PDFium.

La comparación anterior `f6b0bf8` aprobó 26 casos OCR/medios en
[macOS 26.6.2 / SDK 26.5](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41900301596),
Xcode 26.6 build 17F113, Swift 6.3.3: 7,208 s de tests, supervisor 134,045 s,
pico 618.635.264 bytes y cierre confirmado. Las ejecuciones macOS 27.0.1
conservaron el fallo preciso. Esto diferencia entornos, sin identificar la
causa interna Apple. La CI principal sigue en macOS 27; no se cambió de SO
para aprobar el producto nuevo.

## Comportamiento

| Entrada y acción | Preparación local | Entrega al modelo |
| --- | --- | --- |
| PDF, `extract` | Texto embebido de páginas seleccionadas y mosaico | Texto citado y vista aprobada; páginas escaneadas con texto local vacío |
| Imagen, `extract` | Previsualización del primer fotograma | Imagen aprobada; sin segmentos OCR |
| Vídeo, `extract` | Tres muestras con instantes reales | Mosaico con regiones/citas; siempre parcial |
| Audio/vídeo, `transcribe` | Reconocimiento local del idioma instalado | Transcripción citada; sin frame ni audio enviado al proveedor |
| Texto, Office o RTF | Extracción inerte existente | Texto citado; sin macros ni enlaces ejecutados |

`embedded_text_and_visual_v1` es obligatorio en el despacho y resultados
visuales. Un host antiguo o un resultado que afirme OCR no se admite como
este recorrido. `ocr_performed=false`, `local_text_extraction`,
`visual_required` y `visual_analysis=model_required` separan preparación e
interpretación. Las regiones incluyen locator, fila/columna y coordenadas
normalizadas desde arriba a la izquierda.

El frame es obligatorio para imagen/PDF/vídeo. Ausencia, JPEG mayor de 48 KiB
o desborde del sobre firmado de 128 KiB producen fallo explícito; no éxito
sin píxeles. Se comprueban hash, JPEG, base64 y correspondencia de citas.
La vista sólo viaja una vez por RAM; sus bytes no aparecen en recibos durables.
Se mantienen ID/SHA, autoridad sesión/run/operación/argumentos, revalidación,
cancelación con cierre, límites y rechazo de PDF cifrado/referencias externas.
`verified` acredita preparación/transporte; `content_truth_verified=false`
conserva que la interpretación del modelo no es texto local verificado. Un
ACK de Codex acredita aceptación, no consumo demostrado por sí solo.

## Pruebas y cualificación

Pasaron **78 casos focales Python**, con dos de codec reservados a CI, en
3,15 s. Supervisor 4,087 s, pico 3.862.528 bytes, APFS, grupo cerrado, cuota
desmontada y fuentes idénticas. Recibo `dlxlti0p`, SHA-256
`d377bd9785b79556531d2216a8f04632421fd9115f51d553abe7f5745742ea66`;
fingerprint `92e8fddd4e9846380c0554af479e23ea8eff78dcd239df1e6253512da54e28b6`.

Se conservan los intentos anteriores: `56osg3jv` falló en colección por
`soundfile` ausente; `3ibh67b1` fue rechazado por sintaxis de admisión;
`b_3hb5ie` aprobó 64 casos y rechazó 14 setups que querían crear perfiles
fuera de cuota. El fixture se corrigió para usar el temporal supervisado en
local y mantener sockets cortos en CI. No se ampliaron permisos ni instalaron
dependencias. Esos intentos no son suites aprobadas.

Las regresiones cubren worker antiguo/política, texto inventado en imágenes,
páginas/regiones equivocadas, frame ausente o inválido, cancelación tardía y
entrega única sin persistencia. Los tests Swift reales cubren PDF embebido y
escaneado, PNG, colores de cada región del JPEG, vídeo muestreado, transcripción
sin preparación visual, cifrado y límites/autoridad/limpieza.

Los experimentos y requisitos OCR retirados pertenecían al contrato anterior;
sus fuentes y fallos se conservan en Git e informes. No se etiquetan como OCR
aprobado. Compilación Swift, suites completas, paquetes y smoke se ejecutan
en CI remota para el SHA publicado. El [caso V](PHASE_A_MEDIA_PAUSE_20261105.md)
verificó después un PNG sintético con Codex real.

El primer diagnóstico remoto de la implementación, `0f1ec51`, ejecutó 25 casos:
seis de diagnóstico y 18 de 19 del ejecutor pasaron. Sólo fallaron dos
afirmaciones nuevas del oráculo RGB del mosaico: canales secundarios 39 y 51
frente a cero con tolerancia 35. PNG/PDF escaneado y vídeo ya funcionaron sin
OCR. El oráculo se corrigió para comprobar clases de color distinguibles y
orden de regiones: primario dominante >180, contraste >100; el amarillo exige
rojo/verde >180 y azul <100. Blanco, regiones intercambiadas o un color primario
equivocado siguen fallando. No cambia píxeles, compresión ni calidad del producto.
Se conserva el [diagnóstico fallido](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/41905078639);
no se presenta ese primer intento como aprobado.

## Caso nativo Y

La [CI completa de `842e20c`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/42423151572)
aprobó Ubuntu y macOS. El ensayo usó el artefacto nativo ligero `13594243877`
de ese mismo commit, un perfil sintético nuevo y Codex oficial. Cada chat
tuvo una importación, un run y una aprobación ligada a `media_inspect`.
Las respuestas coincidieron con oráculos fijados fuera del prompt y con las
citas del mosaico entregado. El [snapshot saneado](qa/media-visual-native-20261107-y/SNAPSHOT.json)
conserva las huellas de los adjuntos, píxeles y recibos, el acuse de entrega
de cada operación y los intentos de preparación.

| Adjunto sintético | Regiones identificadas por Codex |
| --- | --- |
| PDF raster de dos páginas | Rombo naranja en `page:1` y triángulo azul en `page:2` |
| MP4 H.264 de tres segundos | Cuadrado rojo en `frame:1@0.000`, círculo verde en `frame:2@1.500` y triángulo amarillo en `frame:3@2.917` |

Jarvis salió por la interfaz, quedaron ausentes las siete identidades
observadas y se liberó el mismo lease. La cuota de 2 GiB se desmontó sin
fuerza al segundo intento. El primer fallo de desmontaje quedó registrado.
El pico observado fue 635.764.736 bytes. Los preflights de custodia y del
socket se preservaron antes del único intento de efecto por adjunto.

El caso acredita las dos páginas de ese PDF sin capa de texto y las tres
muestras de ese vídeo. La familia A-56 conserva su estado parcial.
