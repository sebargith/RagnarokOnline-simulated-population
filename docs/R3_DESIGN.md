# Diseño R3 — dos agentes que se perciben y cooperan

Estado: **aprobado por el usuario el 2026-12-12** (lote F de la auditoría). En implementación desde S0.
Base: camino R2 ([ARCHITECTURE](ARCHITECTURE.md)), alcance en [ROADMAP](ROADMAP.md#siguiente-r3--dos-agentes-que-se-perciben-y-cooperan),
huecos en [AUDIT-2026-12](research/AUDIT-2026-12.md) sección 6.

## Objetivo

Tarin y Nilo juegan a la vez en el mismo servidor, se ven, hablan, forman grupo y resuelven **una necesidad real
comunicada** (p. ej. a uno le faltan pociones y el otro le da o vende unas), sin que ninguno acceda al estado privado
del otro y sin degradar su juego en solitario. OpenKore `auto` sigue ejecutando todo lo frecuente.

## Qué ya existe y se reutiliza

| Pieza | Dónde | Uso en R3 |
|---|---|---|
| Ejecutor y supervisor por bot | `scripts/run_r1.py`, plugins `bridge/r1/` | Sin cambios de fondo; R3 añade eventos y una vía de acciones sociales |
| Memoria por identidad (SQLite, tipos `observation`/`reported_claim`/`dialogue`/`action`/`commitment`) | `agent/memory.py` | Una base por bot; se añade el tipo `relationship` |
| Diálogo asíncrono con validación de salida | `agent/dialogue.py` | Respuestas de chat del rol `chat` (Gemma 4 12B local) |
| Roles de inferencia con respaldo y enfriamiento | `inference/roles.py` | Se envuelve con un límite compartido (abajo) |
| Conciliación de intercambios con saldos del servidor | `agent/trade.py` (`TradeLedger`, `reconcile`) | Valida cada trato antes y después |
| Hooks de OpenKore | `packet_pubMsg`, `packet_privMsg`, `packet_partyMsg`, `party_invite`, `incoming_deal`, `deal_you_added` | Percepción social |
| Ajustes nativos | `partyAuto`, `dealAuto` + `dealAuto_names`, `follow` | Hoy `dealAuto 1`/`partyAuto 1` (rechazar): se abren solo para el otro bot |

`agent/community.py` **no** se reutiliza tal cual: impide por diseño que una respuesta dispare otro turno, lo que
hace imposible la conversación entre bots. Se conserva su regla de aislamiento.

## Piezas nuevas

1. **Percepción social — plugin `r1_social`** (solo lectura). Escribe en `events.jsonl` de su bot: `chat`
   (canal, hablante, texto ≤ 240), `party_invite`, `party_change`, `deal_offer`, `deal_result`, y `seen`
   (otro jugador entra o sale de la vista). Cada bot solo registra lo que su propio cliente percibe.
2. **Acciones sociales — plugin `r1_act`.** Igual que `r1_reload`: toma `act.request` de forma atómica y ejecuta
   **solo** una lista blanca: `say` (público/grupo/susurro, ≤ 120 caracteres), `party_create`, `party_invite <nombre>`,
   `party_reply` (aceptar/rechazar), `party_leave`, `deal_give`/`deal_expect` (regalo acotado, paso a paso en el plugin). Cada acción deja
   `act_done`/`act_failed` con el resultado que confirma el servidor. Nada de comandos libres.
3. **Controlador social por bot** (`agent/social.py`, dentro del supervisor). Decide si responder, qué pedir y qué
   aceptar. Reglas deterministas primero y LLM solo para redactar:
   - turnos: una conversación con el mismo interlocutor se cierra tras **6 turnos** o 90 s sin respuesta;
     enfriamiento de 5 min antes de reabrirla; **≤ 30 mensajes/h** por bot;
   - nunca responde a mensajes propios, a mensajes de más de 30 s ni durante combate con HP < 50 %;
   - el texto generado pasa por `validate_reply` y por un filtro: no puede afirmar hechos del juego que no estén en
     sus observaciones (los hechos citables se le pasan como lista; lo demás se redacta como opinión o pregunta).
4. **Memoria de relaciones.** Por cada otra identidad: veces vista, mensajes, ayudas dadas/recibidas, tratos
   completados/fallidos, última vez, y una nota subjetiva corta. Lo que el otro *dice* se guarda como
   `reported_claim` con fuente, nunca como hecho. Un bot no lee nunca la base del otro.
5. **Límite de inferencia compartido** (`inference/shared_gate.py`). Un SQLite en `runtime/shared/` con:
   cubo de tokens diario para Groq (respeta `retry-after` y `x-ratelimit-*`), y un cerrojo de un solo hueco para
   Ollama, de modo que el respaldo del planner y el chat de ambos bots no se pisen. Sin servicio nuevo ni red.
6. **Menos llamadas al planner.** La elección de campo pasa a argmax + temperamento por defecto; el LLM solo en
   empates cercanos (≤ 5 %) o una vez al día. Libera cuota para R3 y para escalar después.
7. **Panel.** El log muestra chat, grupo y tratos; una pestaña "Social" con la memoria de relaciones de cada bot.

## Flujo de una necesidad (prueba central)

1. El supervisor de Nilo detecta la necesidad con datos propios (p. ej. Red Potion < 3 y zeny < precio de 5).
2. Si Tarin está a la vista o en el grupo, Nilo pide por grupo/susurro; si no, sigue su abastecimiento normal.
3. El controlador de Tarin evalúa con **su** inventario: da solo excedente sobre su propio umbral y nunca equipo
   puesto. Responde sí/no con texto redactado por el LLM.
4. Si sí: `deal_open` → `deal_add` → ambos `deal_finalize`. `dealAuto_names` admite solo al otro bot y cada lado
   comprueba que la oferta coincide con lo acordado antes de finalizar; si no coincide, `deal_cancel`.
5. `TradeLedger.finish` concilia saldos del servidor antes/después; un trato sin conciliar bloquea los siguientes.

## Pasos (cada uno con prueba corta en vivo; ninguno empieza sin el anterior)

| Paso | Entrega | Prueba |
|---|---|---|
| S0 ✅ | Borrar el código congelado (lote D), quitar el estado global `WHO` de `run_r1.py` y el límite de inferencia compartido | Suite; dos supervisores a la vez 10 min sin interferencia. **Hecho 2026-12-12:** lote D (3b4fee4, 34bf0a5), `shared_gate` (e1c12cc); Tarin y Nilo 35 min juntos sin muertes, desconexiones ni inesperados. `WHO` se mantiene: se fija una vez por proceso y cada bot tiene su supervisor, así que no interfiere |
| S1 ✅ | `r1_social` + panel | Dos bots en el mismo campo: cada uno registra al otro (`seen`) y el chat de prueba. **2026-12-13:** `seen` verificado en vivo (15 min en prt_fild08: cada bot registró al otro en el mismo segundo, con nivel y clase correctos; tarjeta «Social» del panel). Chat verificado el mismo día: Tarin registró un susurro y un mensaje público de Visitor. **Hallazgo:** con `@hide` el chat público del observador sí llega a los bots; desde S2 el controlador social ignora a la cuenta observadora (`config/r1-observer.json`) en todos los canales |
| S2 ✅ | `r1_act say` con límites; saludo con plantilla (sin LLM) | Se saludan una vez; ningún bucle. **2026-12-13:** con `scripts/r3_pair.py --goal greeted` cada bot oyó el saludo del otro en 32 s (uno por bot, sin respuestas). Hallazgo previo: un saludo al borde de la vista (13–16 casillas) no llega; `r1_act` exige ≤ 9 casillas y el controlador reintenta mientras el otro siga a la vista |
| S3 ✅ | Diálogo con Gemma y memoria de relaciones | Conversaciones cerradas por el controlador, ≤ 6 turnos. **2026-12-13:** `r3_pair.py --goal conversation` cumplió en 104 s: 6 líneas (3 por bot), cerrada por el controlador al sexto turno, sin bucle. Transcripción: «Hi Tarin!» / «Hello Nilo. It is nice to see you again.» / «…Have you found any cool new spots around here lately?» / «I have mostly stayed in the same area, it feels safer for now.» / «…Is there anything interesting about that area…?» / «I think it is just quiet, which I prefer. See you later, Nilo.» Informe: `runtime/shared/r3-conversation-20261213-124123.json`. Desvío: la memoria de relaciones es `agent/relations.py` (SQLite propia por bot, con dueño comprobado) en vez de un tipo en `agent/memory.py`. Gemma frío tarda ~75 s: el runner lo precarga y el rol `chat` tiene plazos fríos más largos. La prueba de 15 min queda cubierta por S6 (1 h) |
| S4 ✅ | Grupo: invitar/aceptar, cazar el mismo campo | 20 min en grupo; kills/h de cada uno ≥ 70 % de su base en solitario. **2026-12-13:** `r3_pair.py --goal party`: tras saludo y charla, Nilo (líder por orden de nombre) creó «Nilo group», invitó y Tarin aceptó; ambos vieron el grupo completo y en línea a los 99 s (`r3-party-20261213-125531.json`). Segunda pasada con `--hold-seconds 600 --leave-party`: 10 min cazando prt_fild08 entero en grupo, sin muertes ni inesperados: Tarin 473 kills/h (155 % de 305 en S1, mismo campo sin grupo), Nilo 335 (81 % de 413); al final ambos salen del grupo (`r3-party-20261213-130757.json`). 10 min en vez de 20: la prueba de 1 h de S6 cubre la duración. Hallazgos: `partyAuto 1` rechaza a los 3 s, así que el perfil usa `partyAuto 0` y el controlador responde; la caja de encuentro (radio 5, sin paseo) deja a los bots casi sin presas, por eso durante `--hold` el punto pasa a «todo el campo» y cada supervisor recarga el perfil; OpenKore parte líneas de chat > 80 caracteres, el límite de redacción es 80. Los grupos persisten en el servidor entre sesiones |
| S5 ✅ | Necesidad + trato conciliado | Al menos un trato útil confirmado por el servidor. **2026-12-13:** `r3_pair.py --goal deal` cumplió en 103 s: saludo y charla → grupo → Tarin (2 Fly Wings, quiere 3) pidió por chat de grupo «Could you spare 1 Fly Wing?» → Nilo (6, excedente 3) respondió «Sure, sending 1 Fly Wing.» → intercambio en ~10 s (Nilo caminó hasta Tarin) → cada registro conciliado con el inventario guardado del servidor (Tarin 2→3, servidor 3; Nilo 6→5, servidor 5); sin muertes ni inesperados (`r3-deal-20261213-132008.json`). Diseño final: petición y respuesta son líneas fijas que el otro controlador analiza (sin LLM); solo entre miembros del grupo; `deal_give`/`deal_expect` en `r1_act` (consumibles, ≤ 3, el receptor solo finaliza si la oferta es exacta y sin zeny; ambos en AI manual durante el trato, porque rAthena exige ≤ 2 casillas); `agent/deals.py` sustituye a `agent/trade.py` (atado a las cuentas fixture): cada bot concilia solo su lado y un trato `pending`/`ambiguous` bloquea los siguientes hasta `resolve`. «Necesidad» = bajo el stock propio (`STOCK`), sin condición de zeny |
| S6 ✅ | Prueba de aceptación | Abajo. **Cerrado por decisión del usuario** (evidencia: [R3-two-agents](evidence/R3-two-agents.md)). **2026-12-13, pasada (parcial):** `r3_pair.py --goal party --hold-seconds 3600` (`runtime/shared/r3-acceptance-20261213.json`): grupo en 23 s; 1 h en grupo en prt_fild08 entero. **Cumple:** estabilidad (0 caídas, 0 desconexiones, 0 muertes, 0 inesperados), juego (Tarin 265 kills/h = 87 % de su base, Nilo 309 = 75 %), recursos (GPU máx. 12 351 MiB, RAM libre mín. 5,65 GiB), sin bucles, privacidad (test). **No ejercitado:** 0 conversaciones y 0 tratos. Se cruzaron 12 veces, pero solo 2–6 s a la vista y a 10–16 casillas: cada saludo falló con «peer too far/not in view». No surgió ninguna necesidad (Tarin ya tenía 3 Fly Wings). Hallazgos: en un campo entero el chat público casi nunca alcanza; el tiempo en grupo no se contaba si no llegaba un party_state durante la fase (corregido) |

## Cómo se prueba cada paso

`scripts/r3_pair.py --runtime <runtime> --goal <objetivo> --meet <mapa:x:y[:radio]> --max-seconds N` pone a los dos
bots en un punto de encuentro (`runtime/shared/meet.json`: cazan solo dentro de esa caja del campo, con el mecanismo
nativo `lockMap_x/y` + `lockMap_randX/Y`), para en cuanto se observa el objetivo o al tope de tiempo, limpia el punto
y guarda un informe con la línea de tiempo social de ambos. Objetivos: `greeted` (S2); se añade uno por paso
(`conversation`, `party`, `deal`). Sin planner durante la prueba (`--no-inference`). `--hold-seconds N` mantiene a los
bots N s más tras el objetivo cazando el campo entero (mide kills/h); `--leave-party` deshace el grupo al final.

## Aceptación (se fija aquí, antes de la prueba final)

- 2 bots **≥ 1 h** sin intervención, sin caídas del cliente y sin bucles de conversación.
- **≥ 1 intercambio útil** iniciado por una necesidad comunicada, conciliado con saldos del servidor; 0 tratos sin conciliar.
- **0 afirmaciones falsas** sobre el juego en el chat (revisión humana de la transcripción completa).
- **Privacidad:** test automático de que ningún prompt de un bot contiene registros de la memoria del otro.
- **Juego:** kills/h de cada bot ≥ 70 % de su referencia en solitario.
- **Métricas sociales registradas:** mensajes/h, conversaciones y su longitud, respuestas pertinentes (revisión),
  tiempo en grupo, tratos.
- **Recursos:** GPU ≤ 14 336 MiB, RAM libre ≥ 0,5 GiB, Groq dentro del cubo diario; Gemma con un solo modelo cargado.

## Fuera de alcance

Tres o más bots, mercado con precios (E5 completo), chat con jugadores humanos (era solo el alcance de R3; hecho el 2026-12-23, `agent/people.py`), gremios, PvP, búsqueda web.

## Decisiones del usuario (2026-12-12)

1. **Idioma del chat entre bots: inglés.** Prompts, plantillas y validación de respuestas en inglés.
2. **Regalar o vender: a criterio del diseño.** Elegido: entre miembros del mismo grupo se **regala el excedente**
   (sobre el umbral propio, nunca equipo puesto) y la memoria de relaciones registra lo dado y recibido; si la
   reciprocidad queda muy desequilibrada (p. ej. 3 ayudas sin devolución), el bot deja de ofrecer y solo responde a
   peticiones explícitas. Vender exige precios y negociación: queda para E5.
3. **Código congelado: borrarlo** si no sirve. S0 incluye el lote D como borrado (no archivo): todo lo que ningún punto
   de entrada vigente alcanza ni R3 reutiliza. La historia queda en Git; `runtime/` no se toca.
