# OC-32. Nodos, presencia y trabajo pendiente

La referencia es OpenClaw en el commit `1e3ff306abaff29f03e7668d53b01c07f10294ac`.
El artefacto seleccionado contiene siete blobs obtenidos por `git show` del clon
de consulta. REA registró el SHA-256 de la raíz
`08958f0df1f7d92b060d566ed728abfbacaa31c0ba6c973245eb7361b4e51aa6`.
Se usó `analyze_javascript_application` en dos selecciones de archivos y
`inspect_analysis_view` en una página de hechos por selección.

| Parte | Fuente de referencia | SHA-256 |
| --- | --- | --- |
| Emparejamiento | `src/gateway/node-registry-pairing.ts` | `bd0deb1d9f6a1ee39ba0a0e168f064741acfa686f2320ba187f9f914f19c2933` |
| Presencia | `src/gateway/node-registry.presence.ts` | `6990d0ef0ff5b9604e9dbfb77dcd871ab394e51a74347c02fca0df4fb058c6c5` |
| Pendientes | `src/gateway/node-pending-work.ts` | `ccd0da08f7ae7b07cd60842376ddd37498bb5c8b63059f725e2501275e109fce` |
| Invocación | `src/gateway/server-methods/nodes.invoke.ts` | `49f80cfcf1b080768131eecddcb9f59641cb9269e666a83f9f3f8e1d4c8a5602` |
| Autoridad de invocación | `src/gateway/server-methods/nodes.invoke-authority.ts` | `d26243a1e460955504cc2760e58e14d001172c4850ee13b3c8d38067771ca2b7` |
| Flujo de invocación | `src/gateway/node-registry.invoke-stream.ts` | `2e0208316c9cd7bc88b3bd6c0ac5eea7a376546501dcb21c115c0672d19d4c88` |
| Herramienta | `src/agents/tools/nodes-tool.ts` | `c9c7e4ff253454c78f8f7b7679c1fc02ed6c2157b37954a5c9ea7bdeae6966b4` |

El lote de emparejamiento, presencia y pendientes analizó tres archivos y
1.717 nodos AST, con cero errores de parseo y 328 incógnitas semánticas. Su
Evidence ID es `ev_caef68cd9662c212a376019f92f951a7e8a4028ae77d5715f9d0139f2c050203`,
el resumen es `ev_15597a0bbd92cfccc1d43a907d95e4598dfb8b03ad0babcca94ab8de888a3f59`
y la página seleccionada es
`ev_88b4f0985c5e630843907153eaa48dd4ee9a07fb5559f35a611b50a707745842`.

El lote de invocación analizó cuatro archivos y 6.248 nodos AST, con cero
errores de parseo y 1.087 incógnitas semánticas. Su Evidence ID es
`ev_a8a46f72a76675a03ea2f187ec75e8ff0f3928cafc5c3d32b32458fffb696e36`,
el resumen es `ev_9d8f6f167229982829698d9bb0254cad2257f1e36215eec4cfa56e949430bf71`
y la página seleccionada es
`ev_815e7ed8f98afc09e8cb44e7be200f36696d2a53450bd7ab2dfbd1a1c5aaec17`.

El código de referencia vincula la presencia al identificador de conexión
vigente y los pendientes a una generación del emparejamiento. La invocación
cruza los comandos anunciados con la política, conserva el plazo a lo largo
de las esperas y vuelve a comprobar la autoridad antes de enviar. La cola de
referencia observada está en memoria. El alcance de esta evidencia es estático
y parcial. Quedan fuera otras dependencias, el comportamiento de dispositivos
reales y los efectos de red del producto de referencia.

Jarvis implementa un registro privado ajeno a la copia portable del perfil.
Un nodo demuestra que posee su clave Ed25519 con un reto de 15 segundos, de un
solo uso y asociado al perfil, arranque y transporte. La revisión del dueño
vincula el nodo, su sesión anunciada, el comando y los argumentos completos.
La presencia caduca en 45 segundos. Las sesiones alojadas son metadatos que
el nodo anuncia explícitamente. La invocación inmediata requiere el mismo
periodo de presencia. Una cola aprobada sí puede esperar una reconexión del
mismo nodo con la misma sesión anunciada.

La entrega se registra antes de exponer los argumentos. El nodo solicita
autoridad de despacho una sola vez justo antes de ejecutar. Una vez iniciada
esa etapa, un cierre inesperado se conserva como efecto incierto. Un resultado
repetido con el mismo contenido confirma el recibo anterior. La revocación
retira los pendientes e invalida el acceso al resultado del dueño revocado.
El recibo diferencia los resultados declarados por el nodo de un efecto
verificado por observación independiente.

El catálogo macOS incluye captura de cámara y pantalla, ubicación, avisos,
lectura de un archivo elegido y escritura en un destino elegido. Las
transferencias binarias admiten hasta 96 KiB y se comprueba su SHA-256. Los
resultados se retiran del registro al envejecer una hora y el estado del
recibo se conserva siete días. El registro limita la presencia a 16 nodos
emparejados, el historial a 128 operaciones y la ocupación binaria a 16.
Las pruebas del núcleo usan claves y datos sintéticos. La cualificación de
TCC y los efectos del dispositivo en uso requiere su propia observación.
