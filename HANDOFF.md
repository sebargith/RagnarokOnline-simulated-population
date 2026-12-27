# Relevo — Ragnarok Agents
Codex en `codex/single-agent-plan`. Etapa 1A–1D escrita hasta `90b22fc`, solo revisión estática.
El usuario tiene el hardware ocupado. No ejecutar pruebas, repeticiones, clientes, modelos ni servicios por ahora.

## Objetivo actual
Construir una comunidad persistente de jugadores en Ragnarok pre-Renewal.
[Plan aprobado de cinco etapas y criterios de aceptación](docs/ROADMAP.md).
Seguimiento con recuperación limitada, apoyo visible, aislamiento del chat y revisión individual y de flota.
Próximo paso al liberar hardware en [CURRENT_STATE](docs/CURRENT_STATE.md). Actualizar las pruebas pendientes
y contrastar los bloqueos de Bram y Nilo del 23 de diciembre antes de la sesión de 20 min. Causa sin confirmar.
De la entrega anterior siguen pendientes el novato y el explorador sin plan de grupo.

## Antecedentes de entregas anteriores (sin verificar de nuevo)
- Detalle en docs/CURRENT_STATE.md (solo hechos verificados); historia en docs/archive/.
- Camino vigente R1/R2: OpenKore `--ai=auto`, política declarativa, supervisor run_r1.py por personaje
  (tarin: runtime/r1, 8772; nilo: runtime/r1-nilo, 8773). Clientes detenidos.
- Tarin y Nilo son Swordman. Nilo: Base 15, Blade/Guard/Suit/Sandals, último mapa moc_fild01.
- Lotes A–C y E aplicados; suite 212 OK tras el lote D.
- Panel: tools/r1-panel.cmd (Edge --app): selector de bots, estadísticas de sesión, vista «en el juego» (r1_live).
- S0: inference/shared_gate.py (cuota Groq diaria y enfriamiento comunes; un modelo local a la vez entre procesos).
  Prueba de dos bots a la vez: ambas decisiones Groq servidas (2939 tokens en la compuerta); cortada a ~8 min
  por el usuario, sin resumen final.
- Botón «Juego real»: tabla ragnarok.r1_observe y NPC npc/custom/r1-observer.txt instalados; map-server
  reiniciado (forzado: no atiende la señal de cierre; sin nadie conectado). Visitor oculto sigue al bot del panel.
  El inicio de sesión gráfico lo hace el usuario; camino gráfico completo aún sin verificar.
- R3 S0 y S1 cerrados (R3_DESIGN). S1: plugin `r1_social` (solo lectura) y tarjeta «Social»; `seen` y chat
  (susurro y público de Visitor) verificados en vivo. El chat público del observador oculto llega a los bots:
  S2+ debe ignorar a la cuenta observadora.
- S2 cerrado: `r1_act` (solo `say`, ≤ 120, sin comandos, 5 s/30 h, ≤ 9 casillas del destinatario) y
  `agent/social.py` (saludo por plantilla una vez cada 30 min por compañero; nunca responde). Pruebas de pareja:
  `scripts/r3_pair.py` (punto de encuentro + parada al cumplir el objetivo): S2 en 32 s. Panel: ruta de sesión, cuota compartida, «Cuenta».
  Nilo quedó con field.json = prt_fild08 (decisión `operator` de la prueba S1); el planner lo cambia en su próxima decisión.
## Decisiones vigentes
- Tanda ≥ 4 h aparcada por el usuario; no bloquear R3 con más grind individual.
- Personajes y entornos de prueba (clase, nivel, ítems, zeny, mapa) se crean directo en la BD cuando aceleran el desarrollo.
- Identidades, memorias y observaciones de cada bot aisladas (arquitectura, no restricción de pruebas).
- Planner Groq gpt-oss-120b, respaldo Gemma 4 12B local. Sin monitor LLM durante pruebas largas.
- Código P2/P5/M/P4 borrado (lote D; en Git hasta bba4b7b). m1_bridge sigue, solo para pasos irreversibles.
- rAthena/MariaDB se arrancan con scripts/m1.py de la RAÍZ (el del checkout no resuelve vendor).
- R3 aprobado: chat en inglés; entre compañeros de grupo se regala el excedente.
## Pendientes
- R3 y E5 mínimo hechos. E4 (refinado) opcional. P4 (búsqueda web) sin integrar.
- No demostrados en vivo: ≥ 4 h, muerte nueva con reaparición, r1_flee sin alas, recarga y equipo desde el lote B.
- Verificar procesos, servicios y recursos antes de cualquier ejecución.
## Historial de cooperación y operación
R3 cerrado (2026-12-13; S6 por decisión del usuario, docs/evidence/R3-two-agents.md). E5 mínimo hecho (docs/E5_DESIGN.md:
venta 3 Red Herb por 42 z, conciliada). Chat de grupo hecho
(docs/R3_PARTY_CHAT.md). R4 planes compartidos hecho
(docs/R4_SHARED_PLANS.md). R5 trío hecho (docs/R5_THREE_AGENTS.md): Sela (r5novice, runtime/r1-sela, 8774; contraseña en
runtime/r5/secrets.json, no mostrar), turnos en el chat de grupo, líder Nilo. Siguiente: elegir con el usuario (prueba ≥ 4 h,
estancia mínima en campo para novatos, más bots).
Escala (2026-12-14, docs/research/SCALE_PLAN.md §8–9): LLM de chat solo con público (humano u observador a la vista);
campo determinista sin Groq (--field-llm para el planner); anti-DDoS local desactivado en conf/import/packet_conf.txt
(aplica al reiniciar rAthena). Revisión externa evaluada: docs/research/EXTERNAL_REVIEW-2026-12-14.md (5 hallazgos
verificados: observador oculto no cuenta como público, líder global con MAX_PARTY 12, EventTail acumula eventos,
el Job Changer ya ofrece 6 clases, docs desactualizadas). Resultado 1 HECHO (2026-12-14; docs/research/EXTERNAL_REVIEW-2026-12-14.md §5): 3 bots 30 min, 0 llamadas a Gemma sin
público, campo solo `local`, 0 cambios de campo, 0 desconexiones o muertes; RAM: cliente ~92 MB privados, supervisor
~28 MB privados (~135 MB de working set por bot). La GPU sobre el límite ya no para: sigue sin Gemma. La señal
del panel con Gemma quedó inconclusa (se mide con observed_samples). Encuentro: prt_fild06:183:145:5.
Resultado 2 HECHO (2026-12-14; EXTERNAL_REVIEW §6): Bash por attackSkillSlot solo si está aprendida y con SP > 30 %;
el descanso por HP espera SP 50 %; eventos skill/skill_fail; refit al aprender; `--no-skills`. En vivo: Tarin 14 usos,
0 rechazos/bucles/muertes. El usuario cortó el A/B: no se mide exp/h ("si pega más fuerte mata más rápido"), sin pruebas largas.
Resultado 3 HECHO (2026-12-22; EXTERNAL_REVIEW §7): personajes de prueba creados directo en la BD con scripts/create_test_character.py:
Lia (Acolyte 25/20, cuenta 2000033, puerto 8775, r1-lia) y Bram (Archer 25/20, 2000034, 8776, r1-bram); políticas
config/r1-policy-lia.json y -bram.json. Lia probada 5 min: Heal y Blessing usados, 27 muertes de monstruos, 0 muertes.
Bram: arreglados el cierre de OpenKore por recarga durante buyAuto, el arco cambiado por daga (build solo Bow) y las
flechas sin equipar (r1_equip_arrow). Bram probado 4 min:
44 kills, 2 Double Strafe, flechas puestas, 0 muertes. Siguiente: Resultado 4 (flota de 5): lanzador escalonado y vista de
flota; un solo grupo basta (tope 12), empezar sin grupo porque el líder pasa a ser Bram (primer nombre). Servidor arrancado
el 2026-12-22 (allow de packet_conf ya cargado).
Resultado 4 HECHO y 5 EN CURSO (2026-12-22; EXTERNAL_REVIEW §8): `scripts/fleet.py run --runtime ../runtime [--bots a,b]`
(y `stop`); Lia cura y bendice al grupo (`party_skill`) y sigue a un compañero en su campo (`follow_member`, r1_follow).
Combate en equipo HECHO (2026-12-22): roles, Provoke, correa de seguimiento, fuerza del grupo y avisos (agent/callouts.py);
curas y Provoke vistos en caza normal en moc_fild02. FALTA: correa sin probar con Nilo. Editar party_id exige reiniciar el char-server.
Aprender de los golpes HECHO (2026-12-22): sin tabla previa; `agent/lessons.py` y avisos en el chat (decisión del usuario: que se
equivoquen y aprendan). Campo y viajes a la ciudad compartidos HECHO: el guía es Tarin (EXTERNAL_REVIEW §8, con sus límites).
Revisión de cimientos (2026-12-23, docs/research/FOUNDATIONS_REVIEW-2026-12-23.md): se mantiene la base. Orden aprobado: 1 vida cotidiana
· 2 recuerdos y opiniones · 3 chat más humano · 4 prueba de multitud en copia aparte · 5 población con horarios.
Paso 1 HECHO (2026-12-23): `agent/life.py` (cansancio, compañía, ausencias y metas; carácter fijo por nombre; `life.json` por
bot) y `bridge/r1/r1_life.pl` (ir, sentarse, volver). Límites y resultados en FOUNDATIONS_REVIEW §11. Para probar deprisa:
`runtime/shared/r3-fixture.json` con `{"Lia": {"life_speed": 20, "life_stay": 60}}` (borrar después). 
Paso 2 HECHO (2026-12-23): `agent/memories.py` (momentos y opiniones por bot, `memories.json`, reconstruidos de su propio
`observer/events.jsonl`). Visto en vivo: un recuerdo verdadero contado al de al lado y su respuesta (FOUNDATIONS_REVIEW §12).
Paso 3 EMPEZADO (2026-12-23): los bots hablan con personas (`agent/people.py`; FOUNDATIONS_REVIEW §13). La regla de ignorarlas era del
proyecto, no del usuario; él pide cuestionar toda regla heredada que estorbe al objetivo. `fleet.py` arranca Ollama si falta y lo cierra al final.
Prueba en vivo con una persona simulada: fixture `{"Sela": {"puppet": true}, "Tarin": {"people": ["Sela"]}, ...}` y act.request de Sela.
Personaje visible del usuario: `Traveler` (cuenta 2000020, char 150011, novato 1, grupo 20: `@jumpto`, `@hide`), creado a petición suya; el
NPC `r1-observer` solo esconde ya a `Visitor`. Entrada con el cliente gráfico sin comprobar.
Pendiente del paso 3: frases de los bots entre ellos más cortas y variadas; atender peticiones de personas (ven, sígueme,
cúrame) y aceptar sus intercambios (hoy r1_act los rechaza a los 10 s).
Si m1.py start dice «Process registry exists» tras reiniciar el equipo: `m1.py stop` limpia el registro (comprueba el ejecutable) y luego start.
El usuario habla en español desde el 2026-12-23; prioridad: que los bots se sientan y vivan como jugadores reales.
Conocido: parar una tanda a mitad de un trato lo deja `pending` y bloquea los siguientes de ese bot (dos veces con Lia, resuelto a mano).
Arranque de rAthena: si m1.py stop da TimeoutError, los procesos heredaron Ctrl+C ignorado del shell (arrancar tras
SetConsoleCtrlHandler(None, False)).
Grupos en la BD (2026-12-22): «Bram group» (Bram, Lia, Tarin y Nilo). Los registros de tratos de los tres están cerrados (la entrega rechazada de Tarin, `resolved` con nota).
## Archivos relevantes
scripts/run_r1.py; scripts/build_r1_profile.py; config/r1-policy*.json; bridge/r1/; bridge/lib/R1Log.pm.
docs/CURRENT_STATE.md; docs/ROADMAP.md; docs/ARCHITECTURE.md; docs/research/AUDIT-2026-12.md.
Registro: D:/Ragnarok Agents/.ai/chats/INDEX.md
