# R3 — dos agentes que se perciben y cooperan (2026-12-12/13)

Diseño y criterios: [R3_DESIGN](../R3_DESIGN.md). Pruebas con `scripts/r3_pair.py` (informes en `runtime/shared/`).

| Paso | Prueba en vivo | Resultado |
|---|---|---|
| S0 | Tarin y Nilo 35 min a la vez | Sin interferencia, muertes ni desconexiones |
| S1 | Percepción (`r1_social`) | Cada bot ve al otro y registra chat |
| S2 | `--goal greeted` | Un saludo por bot en 32 s, sin bucle |
| S3 | `--goal conversation` | 6 líneas redactadas por Gemma en 104 s, cerrada por el controlador |
| S4 | `--goal party` + 10 min cazando en grupo | Grupo en 99 s; 155 % / 81 % de kills/h en solitario |
| S5 | `--goal deal` | 1 Fly Wing de Nilo a Tarin por necesidad pedida en chat de grupo; ambos registros conciliados con el servidor en 103 s |
| S6 | `--goal party --hold-seconds 3600` | Ver abajo |

## S6 — aceptación (1 h), cerrada por decisión del usuario

| Criterio | Resultado |
|---|---|
| ≥ 1 h sin intervención, sin caídas | Cumple: 0 caídas, 0 desconexiones, 0 muertes, 0 inesperados |
| Sin bucles de conversación | Cumple sin mérito: 0 conversaciones |
| ≥ 1 intercambio útil conciliado | **No en S6** (no surgió necesidad); demostrado en S5 |
| 0 afirmaciones falsas | Cumple sin mérito: sin chat (las transcripciones de S3–S5 no contienen hechos inventados) |
| Privacidad | Cumple (test automático) |
| Kills/h ≥ 70 % en solitario | Cumple: Tarin 87 %, Nilo 75 % |
| Métricas sociales registradas | Registradas; 0 mensajes/h, 1 h en grupo |
| Recursos | Cumple: GPU máx. 12 351 MiB, RAM libre mín. 5,65 GiB; Groq no ejercitado (sin planner) |

**Decisión (usuario, 2026-12-13):** S6 se da por cerrado con los criterios sociales sin ejercitar en la hora; no se
relajan los umbrales. Causa registrada: en un campo entero los bots solo se cruzan de paso (12 cruces de 2–6 s a 10–16
casillas) y el chat público alcanza ~9 casillas. Mejora pendiente, no aplicada: conversar por chat de grupo entre
miembros. Informe: `runtime/shared/r3-acceptance-20261213.json`.
