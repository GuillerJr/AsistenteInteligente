# A-17 · Atribución y revocación de acceso a una conversación

**29 de diciembre de 2026 · Recorrido cerrado con límites.**
[Acta técnica](qa/a17-colaboracion-20261229.json) · [Matriz](OPENCLAW_BASELINE_PARITY.json) · [CI del código 558a0b9b](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52441404100)

La tarjeta de aprobación identifica al cliente que solicitó la operación.
Al desplegar «Recibos de herramientas», «Solicitó» y «Aprobó» muestran los
identificadores completos de los dos clientes. «Este cliente» requiere la
coincidencia con la identidad local en la misma sesión. Son identidades
técnicas de Jarvis. No identifican a una persona ni a una cuenta de macOS.

## Referencia

REA examinó sin ejecutar [14 archivos en OC-51](REA_COVERAGE.json) de
OpenClaw `1e3ff306abaff29f03e7668d53b01c07f10294ac`. De 113.978 bytes
se obtuvieron 14.205 nodos de sintaxis y 259 hallazgos, con 2.563 incógnitas
semánticas y cero errores de análisis. El lote conserva las huellas de las
fuentes y los identificadores de evidencia.

| Fuentes de referencia | Criterio que se comprobó en Jarvis |
| --- | --- |
| `operator-approval-reviewer-binding.ts`, `operator-approval-session-events.ts` | Distinguir quién pide la acción de quién puede responder y qué clientes pueden verla. |
| `approval-decision-presentation.ts`, `exec-approval-card-solid.tsx` | Una decisión requiere evidencia del servicio. Cerrar una vista no equivale a decidir. |
| `approval-session-audience.ts`, `system-agent-session-owner.ts` | Mantener el ámbito de cada conversación aunque el mismo cliente esté admitido en el servicio. |

## Contrato de Jarvis

La lectura autenticada de `runs.get` añade `approval_attributions` al turno
si encuentra pares consecutivos e inequívocos de solicitud y confirmación
aceptada. Cruza ejecución, operación, aprobación e identidad que decidió.
La interfaz asocia cada elemento por ID de operación. Rechaza aprobaciones
reutilizadas, operaciones desconocidas y datos mal formados. La salida de la
herramienta no puede atribuir la aprobación. Un resultado incierto sigue
siendo incierto incluso con una decisión válida.

La [primera CI](https://github.com/GuillerJr/AsistenteInteligente/actions/runs/52440202438)
detectó cinco diferencias entre recibos y eventos de terminación. Se corrigió
el contrato conservando intactos los recibos originales. El servicio mantiene
los datos de atribución separados del resultado entregado al modelo.

## Ventana de macOS

Se usó la app SwiftUI compilada por GitHub Actions, con firma y huellas
verificadas. Este bundle de QA usó el núcleo del mismo commit con Python
externo. Un servicio local recibió peticiones con dos claves distintas. Ambos
clientes estaban admitidos en el servicio. Cada uno era propietario de un
chat e invitó al otro con permiso de colaboración. Antes de compartir,
cada cliente veía solo su propio chat.

1. En «A17 Solicitud» el invitado solicitó registrar un proyecto Git local
   vacío con `project_register`. REA mostró en la tarjeta su identificador
   completo. La ventana del propietario aprobó solo esa operación.
2. El recibo desplegado mostró al invitado en «Solicitó» y a la ventana en
   «Aprobó» con la marca «Este cliente». Los dos identificadores coincidieron con los
   de la solicitud y la confirmación en el servicio. Hubo una decisión
   aceptada, un recibo y un resultado verificado.
3. La ventana abrió «A17 Revocar» y dejó «BORRADOR A17» sin enviar. El
   propietario de ese chat retiró a la ventana por IPC. Desaparecieron
   la fila, la selección y el borrador. Jarvis avisó del cierre local y
   el servicio denegó mensajes, instantánea de la sesión y aprobaciones
   con `-32041`. El propietario conservó acceso.
4. En «A17 Solicitud» se pulsó «Retirar» junto al invitado en el panel
   «Conversaciones y colaboración». Su fila desapareció. Para ese cliente
   también quedaron bloqueados `runs.get` y `events.poll`.
5. Al reiniciar la app y el servicio, cada cliente volvió a ver solo su
   propio chat. Se repitió la denegación del invitado. El propietario de
   «A17 Solicitud» conservó el mismo recibo, la misma decisión y las dos
   identidades. SQLite confirmó la integridad de la base y la presencia de
   ambos chats sin archivar.

El acta conserva las referencias REA de 13 observaciones y las huellas de
las capturas de la ventana. Solo se usaron datos sintéticos, sin cuenta de
ChatGPT ni inferencia. El volumen temporal alcanzó 205,5 MiB de 768 MiB
en 289,5 segundos de 600. Al terminar se desmontó y eliminó.

## Pruebas y límites

Dos [pruebas Python](../../tests/test_session_membership_attribution.py) comprueban las decisiones de clientes distintos dentro
de un mismo turno, la pérdida de acceso aun al leer en frío y la exclusión
de eventos parciales, ambiguos o con identidades inconsistentes. Cinco
pruebas Swift cubren los [datos de aprobación, su orden e integridad](../../native/JarvisDesktop/Tests/DesktopCoreTests/ApprovalAttributionTests.swift)
y la [retirada del chat](../../native/JarvisDesktop/Tests/AppLayoutTests/ConversationSelectionTests.swift)
con y sin otras conversaciones visibles. La [prueba de IPC previa](../../tests/test_product_service.py)
también descarta un resumen de argumentos modificado y el segundo uso de
una aprobación. La decisión no concede al modelo la identidad del cliente.

En Ubuntu pasaron 5855 pruebas Python y 11 del relay de Chrome. Se omitieron
48 pruebas Python. En macOS pasaron 5902 pruebas Python y 1083 de Swift,
con una omisión en Python. La CI también validó la instalación aislada y
el paquete autocontenido.

El cambio de miembros requiere que el chat esté inactivo. La interfaz se actualiza en
el siguiente sondeo completo autorizado. Retirar el acceso no cancela el
trabajo del propietario ni revoca la identidad en todo el servicio. Los
recibos sin evidencia suficiente conservan su representación anterior.
La [asignación de responsable](PHASE_A_SESSIONS.md) sigue siendo una
operación administrativa independiente. El aislamiento entre dos agentes
quedó documentado en el [acta de A-19](PHASE_A_AGENT_ISOLATION.md).
