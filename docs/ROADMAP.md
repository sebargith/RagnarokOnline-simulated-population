# Roadmap

Objetivo: una comunidad creíble de agentes en un servidor rAthena pre-Renewal local, empezando por pocos
agentes que juegan solos de forma fiable y subiendo después a cooperación, comercio y escala.
Estado verificado en [CURRENT_STATE](CURRENT_STATE.md); roadmap anterior (M0–M5 y P1–P5) en
[archive/ROADMAP-2026-10.md](archive/ROADMAP-2026-10.md).

## Glosario de pistas

| Prefijo | Qué es | Estado |
|---|---|---|
| **M0–M5** | Demos iniciales: entorno, conexión, inferencia, agente persistente, comunidad de 3 | Evidencia conservada; no acreditan autonomía general |
| **P1–P5** | Agente nativo propio (viaje, caza, abastecimiento, progresión desde nivel 1) | P5 cumplido; código retirado el 2026-12-12 (en Git hasta bba4b7b) |
| **R1–R5** | Revisión: OpenKore `auto` como ejecutor, LLM solo para decisiones de alto nivel | R1–R5 hechos (R3 cerrado por decisión del usuario, ver evidencia) |
| **E1–E5** | Economía y equipo | E1–E3 y E5 mínimo hechos; E4 opcional |

## Hecho

- **R5** — Tres agentes (Tarin, Nilo y la novata Sela) en un grupo con turnos deterministas en el chat de grupo:
  6 conversaciones en 30 min sin intrusiones, una sola respuesta por petición. [Diseño y resultado](R5_THREE_AGENTS.md)

- **R4** — Planes compartidos: un campo propuesto por chat de grupo, validado con las opciones propias del otro
  bot, aplicado y mantenido; 91 % del tiempo en el mismo mapa en 30 min. [Diseño y resultado](R4_SHARED_PLANS.md)

- **R3** — Dos agentes que se perciben, conversan (Gemma), forman grupo y se regalan excedente por una necesidad
  pedida, conciliado con el servidor. S6 (1 h) cerrado por decisión del usuario con los criterios sociales sin
  ejercitar en la hora. [Evidencia](evidence/R3-two-agents.md)

- **R1** — OpenKore `--ai=auto` con perfil generado desde una política declarativa; observador de eventos.
  Tarin: 1 h, 316 kills/h, 0 intervenciones. [Evidencia](evidence/R1-openkore-auto.md)
- **R2** — Camino principal para Nilo; supervisor por personaje, elección de campo con planner, recargas en caliente.
  1,9 h sin intervenciones ni muertes. [Evidencia](evidence/R2-native-main-path.md)
- **E1–E3** — Datos de tiendas NPC, compra y equipo automáticos, métricas de progresión, puntuación de arma por
  tamaño de monstruo. [Diseño](PROGRESSION_ECONOMY.md) · [Evidencia](evidence/E1-E3-gear.md)
- **Auditoría 2026-12** — Lotes A (corrección), B (puente Perl), C (rendimiento), E (documentación).
  [Informe](research/AUDIT-2026-12.md)

## R3 — dos agentes que se perciben y cooperan (hecho)

Alcance mínimo: Tarin y Nilo en el mismo campo, cada uno con su supervisor y su memoria aislada.

1. **Diseño de una página** (lote F, propuesto en [R3_DESIGN](R3_DESIGN.md)): broker de inferencia compartido (una cola para Groq y Ollama,
   respeta `retry-after`), controlador de conversación bot-bot con límite de turnos, memoria de relaciones
   por identidad, comercio junto a `auto` (proponer → validar → aplicar), métricas sociales.
2. **Percepción:** chat, grupo y susurros llegan como eventos del observador; nada del estado privado del otro.
3. **Una necesidad comunicada:** p. ej. un agente sin pociones pide o compra a otro; el intercambio se valida
   contra el inventario real antes y después.
4. **Grupo:** formar party y cazar juntos sin romper `auto`.

Aceptación (a fijar en el diseño antes de la prueba final):
- Prueba de 2 agentes ≥ 1 h sin intervención ni bucles de conversación.
- Al menos un intercambio útil confirmado por el servidor; ninguna afirmación falsa sobre el juego en el chat.
- Métricas sociales registradas: mensajes por hora, respuestas pertinentes, intercambios, tiempo en grupo.
- Recursos dentro de los límites compartidos (GPU ≤ 14 336 MiB, RAM libre ≥ 0,5 GiB) y cuota de Groq diaria.

## Después

**Siguiente (plan adoptado el 2026-12-14; 1–4 hechos, 5 en curso):**
1. validar y medir (señal de observación, memoria acotada del supervisor, RAM por proceso);
2. habilidades en combate;
3. Acolyte y Archer y el generador de personajes;
4. flota de 5 bots;
5. comunidad cooperativa: curas, roles, Provoke y avisos de combate hechos (2026-12-22); falta lo listado en EXTERNAL_REVIEW §8.

Evaluación de la revisión externa y aceptación de cada paso:
[EXTERNAL_REVIEW-2026-12-14](research/EXTERNAL_REVIEW-2026-12-14.md).
Visión de jugabilidad completa (P1–P8): [RO_GAMEPLAY_DESIGN](research/RO_GAMEPLAY_DESIGN.md).
Escala a muchos bots en esta máquina (límites medidos, niveles de detalle del LLM, población por turnos, escalones
5 → 10 → 20–30): [SCALE_PLAN](research/SCALE_PLAN.md).

- **E4** (opcional): refinado con riesgo controlado.
- **Mejora R3** ✅ (2026-12-13, [diseño y resultado](R3_PARTY_CHAT.md)): conversación por chat de grupo a
  cualquier distancia, abierta por hechos propios; 2 conversaciones de 6 líneas en 30 min a 111–138 casillas.
- **E5** ✅ mínimo (2026-12-13, [diseño y resultado](E5_DESIGN.md)): venta por chat de grupo a precio NPC medio,
  conciliada en objetos y Zeny. Pendiente: precios por escasez, regateo, más de dos bots.
- **Escala:** tercer agente ✅ (R5, 2026-12-13, [diseño y resultado](R5_THREE_AGENTS.md)), luego cinco; requiere el broker de inferencia y decidir cuándo llamar al LLM
  (argmax con temperamento por defecto; LLM solo en empates o una vez al día — auditoría, sección 6).
- **Prueba larga** ≥ 4 h: aparcada por el usuario hasta que R3 funcione.
- **P4** (conocimiento web): sin integrar; reconsiderar solo si R3 muestra una necesidad concreta.

## Reglas de trabajo

Un resultado a la vez, con prueba corta en vivo; evidencia en `docs/evidence/` cuando hay hallazgos reales.
Los umbrales se fijan antes de la prueba de aceptación; si no se cumplen, se registra la decisión, no se relajan.
Lote D hecho (código retirado); lote G (limpieza del repositorio) solo con OK del usuario.
