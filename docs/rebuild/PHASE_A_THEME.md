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
La importación desde archivos, URLs o plugins, los recursos CSS y
las fuentes externas quedan abiertos. El renderizado físico y la
ejecución con Codex real requieren validación separada.
