# A-20 con Codex real en un Mac

El 13 de noviembre de 2026, Jarvis QA Nativa ejecutó los cuatro recorridos
con el cliente oficial de Codex con ChatGPT y un perfil sintético de macOS.
El ejecutable provenía del artefacto firmado de desarrollo de
[`ed00cad2`](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/43244929459).
Los recibos durables y los archivos del espacio de prueba se comprobaron
por separado. [Evidencia resumida](qa/a20-codex-native-20261113.json)

| Herramienta | Resultado |
| --- | --- |
| `agents_wait` | La espera de un segundo terminó con el objetivo aún activo. Se canceló otra espera de 25 segundos durante la llamada y el hijo quedó pendiente de aprobación. Después de autorizar su escritura, una nueva espera recuperó la respuesta del mismo hijo. El archivo coincidió en bytes y SHA-256. |
| `sessions_send` | El envío inició un turno en el chat de destino y recuperó su marcador. La reanudación creó un solo sucesor y rechazó el intento repetido con `session_send_predecessor_unavailable`. La guía fue aceptada por Codex mientras el turno directo seguía activo. La consulta posterior resolvió esa misma ejecución, cuyo recibo completo contiene el marcador de la guía. El acuse y la respuesta se conservan por separado. |
| `sessions_yield` | El turno de origen cerró con limpieza confirmada y sin respuesta final. El chat designado creó un solo sucesor en el origen. La respuesta recuperó el marcador previo y el punto de continuación, ausentes del mensaje que solicitó reanudar. Otro chat recibió `session_yield_link_unavailable` y la repetición desde el controlador recibió `session_yield_not_ready`. |
| `subagents` | El chat raíz mostró las aprobaciones del hijo y del nieto. El nieto escribió los bytes revisados y su resultado volvió por el linaje exacto. `list` y `wait` recuperaron el hijo correcto. En otro objetivo, `stop` registró la solicitud y después el hijo y el nieto quedaron cancelados con limpieza confirmada. El archivo retenido no se creó. |

La aplicación cerró normalmente. El supervisor no reconoció la ruta del
ejecutable del servicio en su comprobación nominal. Se verificaron por
separado la salida del árbol observado, el bloqueo libre y la ausencia
del socket antes de desmontar y retirar el volumen. Su pico fue de 261 MiB.

La evidencia cubre la coordinación local elegida. En la matriz de A-20
quedan la coordinación distribuida, otros mecanismos de despertar y
la pausa del mismo turno en el proveedor.

## Presupuesto y cesión al hijo con Codex

El 26 de diciembre de 2026 se usó el servicio de Jarvis de `f37787b6`,
el cliente oficial 0.163.0 y un controlador de pruebas por IPC firmado en
un perfil nuevo del Mac. Este recorrido cubre el servicio, sin interfaz
gráfica. [Acta de los turnos](qa/fase-a-codex-20261226.json)

### Esperar y consultar de nuevo

En cada chat se fijó un límite de 600.000 tokens. El lanzamiento, el
objetivo de fondo y la espera tuvieron reservas distintas de 120.000.
Mientras el hijo esperaba permiso, se inició otro turno en el chat padre.
En ambos casos se cotejó la identidad de la solicitud de escritura antes y
después de iniciar la espera. Se comprobaron los bytes y el recibo del hijo.

| Estado | Espera completada | Espera cancelada |
| --- | ---: | ---: |
| Lanzamiento | 41.193 | 41.120 |
| Consumo directo del coordinador de fondo | 0 | 0 |
| Consumo del hijo | 31.768 | 31.736 |
| Espera | 42.115 | Sin confirmar, 120.000 reservados |
| Total comprometido al terminar el hijo y la espera | 115.076 | 192.856 |
| Saldo en ese momento | 484.924 | 407.144 |

Con uso confirmado, otro turno recuperó exactamente el mismo informe.
Se comparó la huella completa porque el recibo visible de `agents_wait`
es una vista parcial. La consulta sumó 42.406 tokens y el total ascendió
a 157.482. El cargo del hijo se mantuvo idéntico. Con uso incierto, el
resultado siguió disponible por IPC y el siguiente intento facturable
recibió `-32012`. El saldo y la reserva del hijo quedaron intactos.
Las cifras describen la contabilidad de Jarvis en estas ejecuciones.

### Cesión y cancelación

El padre terminó antes de que el hijo recibiera autorización para escribir.
Tras aprobarla, hubo una sola continuación. La respuesta recuperó el
punto de continuación y el resultado exacto del hijo sin llamar herramientas.
En otro objetivo se canceló la delegación con la tarjeta pendiente.
El hijo quedó cancelado, sin archivo y sin sucesor. La prueba de rechazo
explícito de la tarjeta caducada se conserva en los contratos sintéticos.
