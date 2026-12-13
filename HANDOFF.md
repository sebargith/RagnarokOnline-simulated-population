# Relevo — Ragnarok Agents
Actualizado: 2026-12-12 por Claude (lote E de la auditoría: documentación).
Referencia: codex/single-agent-plan; código b48b268 (lotes A–C); docs en el commit del lote E.
## Objetivo actual
Comunidad creíble pre-Renewal. Siguiente: R3 (dos agentes que se comunican) con economía E5.
## Estado comprobado
- Detalle en docs/CURRENT_STATE.md (solo hechos verificados); historia en docs/archive/.
- Camino vigente R1/R2: OpenKore `--ai=auto`, política declarativa, supervisor run_r1.py por personaje
  (tarin: runtime/r1, 8772; nilo: runtime/r1-nilo, 8773). Clientes detenidos.
- Tarin y Nilo son Swordman. Nilo: Base 15, Blade/Guard/Suit/Sandals, último mapa moc_fild01.
- Lotes A–C y E aplicados; suite 359 OK.
- Panel: tools/r1-panel.cmd (Edge --app): selector de bots, estadísticas de sesión, vista «en el juego» (r1_live).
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
Diseño R3 escrito (docs/R3_DESIGN.md, lote F). Esperar aprobación y las tres decisiones de su final
(idioma del chat, regalar o vender, alcance de S0); luego implementar por pasos S0–S6 con prueba corta cada uno.
## Archivos relevantes
scripts/run_r1.py; scripts/build_r1_profile.py; config/r1-policy*.json; bridge/r1/; bridge/lib/R1Log.pm.
docs/CURRENT_STATE.md; docs/ROADMAP.md; docs/ARCHITECTURE.md; docs/research/AUDIT-2026-12.md.
Registro: D:/Ragnarok Agents/.ai/chats/INDEX.md
