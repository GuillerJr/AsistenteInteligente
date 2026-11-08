# Catálogo de conectores de Jarvis

A-80 separa tres hechos que pueden cambiar por separado: que un conector figure
en la referencia, que se haya elegido para Jarvis y que el servicio tenga un
adaptador propio registrado. El catálogo conserva 34 nombres de referencia.
Telegram es la única entrada seleccionada y registrada. Las demás muestran
capacidad vacía y estado local ausente. El catálogo no acepta importaciones,
rutas de archivos, URLs, credenciales ni opciones de sondeo.

El cliente local consulta el catálogo y el estado con una identidad admitida:

```sh
jarvis --state /ruta/perfil --identity-file /ruta/identidad.key channels
jarvis --state /ruta/perfil --identity-file /ruta/identidad.key channels --id telegram
jarvis --state /ruta/perfil --identity-file /ruta/identidad.key channels --id telegram --status
```

`channels.catalog` publica metadatos estáticos. `channels.status` exige el
ámbito de propietario y devuelve únicamente conexión, estado de polling y
recuentos de rutas. El estado de conexión indica que el cliente verificó
previamente la identidad del bot y sigue abierto. No es una sonda de salud
remota. Las acciones de conexión, activación, parada, desvinculación y
reconciliación mantienen los métodos y revisiones de Telegram existentes.

La versión del contrato del adaptador es 1. Sus capacidades declaradas se
limitan al enlace privado y grupal, enrutamiento por tema, respuesta de texto y
recepción y respuesta de adjuntos y voz. Son capacidades del adaptador, no
grados de cualificación. Los casos reales anteriores verificaron respuestas
separadas en privado y grupo, intercambio de documento y voz controlada privada.
La evidencia y sus límites están en
[Telegram, voz y multimedia](PHASE_A_TELEGRAM_VOICE_MEDIA.md).
Los foros y supergrupos sin recorrido real, la duración prolongada y los canales
no elegidos conservan sus propios pendientes.

## Referencia examinada con REA

Dos análisis estáticos sobre blobs Git de OpenClaw
`1e3ff306abaff29f03e7668d53b01c07f10294ac` (manifiesto 2026.10.7).
Identidad SHA-256 del directorio selectivo de siete archivos
`6f5337f0a331821d50b3899d10002338b20f8c30c73ea38895ec2d978a4dc0b4`.
Se ejecutó el analizador sobre texto inerte. Aunque REA etiqueta la autoridad
del análisis de directorio como `shipped-artifact`, aquí el insumo es fuente
histórica fijada y no un binario distribuido.

| Parte | Evidencia padre | Cobertura |
| --- | --- | --- |
| Catálogo, registro, operaciones del gateway | `ev_1949f1267368d6e54736ec3f2d288bab9248a95146d9f9a7c32bf6f9558c46a2` | Tres fuentes, cero fallos de sintaxis, 1.006 incógnitas semánticas |
| Adaptador Telegram, acciones, estado de transporte | `ev_72980c92adb08cf6e64f0ae5fe811f3d1dbb5be60807cf480b8890c212c77c53` | Tres fuentes, cero fallos de sintaxis, 1.074 incógnitas semánticas |

| Archivo de referencia | Git blob | SHA-256 |
| --- | --- | --- |
| `src/channels/plugins/catalog.ts` | `8f9c96361490ab1ceea808dd65a169c059fa9c39` | `16e6688b87be139a588e4b5cacab5848e05d871f070887665fc1777798785c25` |
| `src/channels/plugins/registry.ts` | `f3149ef58929b6fd30268db49c71ae3cd49e3eca` | `626edfa4f7806f1fad082693c58bdda77c3c063d912fb029c044983ef70db145` |
| `src/gateway/server-methods/channels.ts` | `8a498f4bbe853416124a858db5a0db59c2633ac3` | `4ad5c153f8fdd355414defa679006cbda8cc513a7b76e9df51f426d32e2849c3` |
| `extensions/telegram/src/channel.ts` | `e438a8e851d3e271cd5b4aca38fbe89e9af4542a` | `bfbea615fdef62ff7d11c5d4724742b05b8c90631236a333be7f3c5f83e3ac8b` |
| `extensions/telegram/src/channel-actions.ts` | `49cd04396edd211958be1e4daa2eb863d526f526` | `bae321e79561498d3e07b55dd10fe43f7bc50dcfa79bb75ade781d41e99120e8` |
| `extensions/telegram/src/transport-status.ts` | `0fb5d1c1734d014a2f19a19d6b4045bdbeb85c8c` | `8b8972637a87519bab4d25c7651bd71a74a14279b2fba059846cd57c905c0d32` |
| `extensions/telegram/openclaw.plugin.json` (inventario) | `26aea186b382a400e56e57f2abbb36e42044c6ae` | `cc89cfe524916c51ed0ccc75ea8d50e61e1474e5b42fc8fc31b580fb4009ea60` |

El diseño de referencia separa metadatos de catálogo, registro con procedencia
y estado del adaptador, incluido su modo de transporte y recuperación. Jarvis
aplica esa separación con un registro interno cerrado y consultas locales sin
efectos. Los módulos no seleccionados, dependencias y comportamiento dinámico
quedan fuera de este análisis.
