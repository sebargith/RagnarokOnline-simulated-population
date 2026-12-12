# Relevo — Ragnarok Agents
Actualizado: 2026-11-27 por Codex (revisión de estado, sin arrancar servicios).
Referencia: codex/single-agent-plan, código cc871d4; documentos en commit siguiente.
## Objetivo actual
Comunidad creíble pre-Renewal; siguiente propuesto R3 con economía E5.
## Estado comprobado
- Checkout D:/Ragnarok Agents/m4-continuous; limpio al retomar. Preservar WIP raíz/otros checkouts.
- Desde referencia antigua 8911f1b hay nueve commits de equipo/economía/métricas y documentación.
- P5 cumplido: Nilo y Tarin alcanzaron Swordman; P5 antiguo está congelado, no relanzarlo.
- Camino vigente R1/R2: OpenKore auto con políticas declarativas y observador.
- run_r1.py --character tarin|nilo; runtime/r1 (8772), runtime/r1-nilo (8773).
- Último estado registrado de Nilo: Base15, Blade/Guard/Suit/Sandals, prt_fild00;
  ambos clientes detenidos según relevo anterior. No se verificaron procesos actuales.
- E1/E2 compra/equipo NPC y E3 métricas implementados. Resúmenes A/B locales revisados:
  44/45 kills, sin muertes; mejora Blade +22% kills/h de caza, no +22% por hora total.
- cc871d4 puntúa arma según tamaños del campo. Suite315OK según registro, no repetida.
## Decisiones vigentes
- Tanda>=4h aparcada por usuario. No bloquear R3 con grind/optimización individual adicional.
- Sin premios/spawns/GM para bots; identidades/memorias/observaciones aisladas.
- Modelos registrados: Groq planner, Gemma4 12B respaldo/chat; verificar disponibilidad antes de uso.
- Principal propone, usuario aprueba; subchat informa directamente. Nuevos chats Terra6.1 medio.
- Sin monitor LLM durante pruebas largas. No crear archivos de planes por chat.
- rAthena/MariaDB se arrancaban con scripts/m1.py de la RAÍZ; el del checkout
  apunta a otro vendor: no usarlo para start sin corregir/verificar rutas.
## Pendientes
- R3/E5 sin empezar: dos bots, percepción/comunicación, grupo e intercambio útil.
- P4 fuentes web sin calidad/integración suficiente. E4 refinado opcional pendiente.
- No demostrados: >=4h continuas, nueva muerte/reaparición, r1_flee sin alas/mapa peligroso.
- Proceso/servicios/recursos actuales por verificar antes de ejecución; no asumir estado de noviembre16.
## Auditoría 2026-12-12
docs/research/AUDIT-2026-12.md: 12 fallos de ruta principal (C1-C4 verificados: muerte antes de Job 10 aborta watch, --job no-Swordman rompe tras el cambio irreversible, plugins r1 inactivos en --ai=manual, carrera en reload.request), relectura completa de events.jsonl por tick, legado aún importado por run_r1. Plan en lotes A-G; antes de una campaña larga, aplicar A-C. Lote A hecho (2026-12-12, suite 336 OK, tests/test_r1_watch.py); lote B hecho y prueba en vivo de 6 min con Nilo limpia; panel en `tools/r1-panel.cmd`. Suite 347 OK. Lote C hecho (353 OK; `RA_SLOW=1` para tests lentos). Siguiente: E (docs) y F (diseño R3); D y G con OK del usuario.
## Próxima acción
Proponer R3 inicial: Tarin+Nilo en un campo, chat/grupo y una necesidad comunicada,
con prueba breve y sin acceso al estado privado del otro. Esperar aprobación antes de crear chat.
## Archivos relevantes
scripts/run_r1.py; scripts/build_r1_profile.py; config/r1-policy*.json; bridge/r1/.
docs/PROGRESSION_ECONOMY.md; docs/CURRENT_STATE.md; docs/evidence/R2-native-main-path.md.
Registro: D:/Ragnarok Agents/.ai/chats/INDEX.md
