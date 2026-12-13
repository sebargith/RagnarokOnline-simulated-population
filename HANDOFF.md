# Relevo — Ragnarok Agents
Actualizado: 2026-12-13 por Claude (R3: S0–S2 cerrados; banco de pruebas de pareja).
Referencia: codex/single-agent-plan; código b48b268 (lotes A–C); docs en el commit del lote E.
## Objetivo actual
Comunidad creíble pre-Renewal. Siguiente: R3 (dos agentes que se comunican) con economía E5.
## Estado comprobado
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
- Sin premios, spawns ni GM para los bots; identidades, memorias y observaciones aisladas.
- Planner Groq gpt-oss-120b, respaldo Gemma 4 12B local. Sin monitor LLM durante pruebas largas.
- Código P2/P5/M/P4 borrado (lote D; en Git hasta bba4b7b). m1_bridge sigue, solo para pasos irreversibles.
- rAthena/MariaDB se arrancan con scripts/m1.py de la RAÍZ (el del checkout no resuelve vendor).
- R3 aprobado: chat en inglés; entre compañeros de grupo se regala el excedente. Lote G requiere OK del usuario.
## Pendientes
- R3/E5 sin empezar. E4 (refinado) opcional. P4 (búsqueda web) sin integrar.
- No demostrados en vivo: ≥ 4 h, muerte nueva con reaparición, r1_flee sin alas, recarga y equipo desde el lote B.
- Verificar procesos, servicios y recursos antes de cualquier ejecución.
## Próxima acción
R3 en curso (docs/R3_DESIGN.md). S0–S5 cerrados (S5: Tarin pidió 1 Fly Wing por chat de grupo, Nilo la regaló y
ambos registros (runtime/<bot>/deals.sqlite) quedaron conciliados con el servidor en 103 s). Siguiente: S6, prueba de
aceptación de 1 h. Primera pasada de S6 (2026-12-13) parcial: estabilidad, juego y recursos cumplen; 0 conversaciones
y 0 tratos (solo se cruzan de paso, el chat público no alcanza). Pendiente decidir: conversar por chat de grupo entre
miembros (sin límite de distancia) y repetir S6. Ahora no hay grupo; Tarin tiene 3 Fly Wings (ya no pide). Nilo sigue con field.json = prt_fild08 (decisión `operator`).
## Archivos relevantes
scripts/run_r1.py; scripts/build_r1_profile.py; config/r1-policy*.json; bridge/r1/; bridge/lib/R1Log.pm.
docs/CURRENT_STATE.md; docs/ROADMAP.md; docs/ARCHITECTURE.md; docs/research/AUDIT-2026-12.md.
Registro: D:/Ragnarok Agents/.ai/chats/INDEX.md
