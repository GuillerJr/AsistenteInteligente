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
siguen abiertas las variantes de coordinación distribuida, despertar
automático del padre y pausa del mismo turno en el proveedor.
