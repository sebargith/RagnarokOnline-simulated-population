# Roadmap

El objetivo es entrar a un servidor local de Ragnarok pre-Renewal, reconocer a jugadores de días anteriores y
poder participar en una comunidad que mantiene sus propios intereses, relaciones y rutinas.
El [estado verificado](CURRENT_STATE.md) y el [plan anterior](archive/ROADMAP-2026-10.md) se conservan por separado.

## Dirección aprobada · plan del 27 de diciembre de 2026

El usuario aprobó las cinco etapas con las recomendaciones de revisión. Cada etapa termina con una experiencia
jugable. Revisar la evidencia antes de pasar a la siguiente. Cada actividad necesita un motivo, una señal de
progreso, una condición de salida y una alternativa segura si falla.

| Etapa | Experiencia que buscamos | Trabajo previsto |
|---|---|---|
| 1. Fiabilidad | Observar al grupo 20 minutos sin bloqueos injustificados ni respuestas privadas en público. | Recuperar el seguimiento, contar el apoyo cercano, aislar canales y revisar cada sesión. |
| 2. Jugar con Traveler | Pedir compañía, recibir una respuesta con motivo y comprobar después qué recuerda el personaje. | Empezar con «ven», «sígueme», «espera» y «deja de seguirme». Después, curaciones y ayuda. |
| 3. Vidas propias | Encontrar a personajes conocidos en actividades distintas según su horario. | Elegir entre cazar, descansar, abastecerse y acompañar. Probar 6 y después 8 personajes, con horarios sencillos. Incorporar Thief y después Merchant cuando haya compradores. Mage queda para más adelante. |
| 4. Comunidad | Dos conocidos organizan una expedición, el jugador se une y al día siguiente la recuerdan. | Extender los compromisos entre bots. Permitir rechazar, separarse y volver antes de introducir grupos y líderes dinámicos. |
| 5. Mundo vivo | Reconocer habituales, nuevos jugadores, comerciantes y especialidades a distintas horas. | Ampliar la población según mediciones de carga y calidad del juego. Evaluar gremios y ambientación adicional si hacen falta. |

### Etapa 1 · entregas y criterios de aceptación

1. **1A · Diagnosticar una separación.** Reproducir el fallo en `moc_fild01` y contrastarlo con `prt_fild08`.
   Registrar objetivo, distancia, origen y antigüedad de las coordenadas, estados de seguimiento y motivo de ruta
   o espera. La pérdida de posiciones al actualizar la lista de grupo es una hipótesis pendiente de prueba.
2. **1B · Recuperar movimiento.** Tras 30 s sin acercarse ni avanzar por una ruta válida, intentar recuperarse.
   Recalcular sin moverse no cuenta como progreso. Exigir acercamiento efectivo o abandono del seguimiento con
   una actividad segura. Si el campo es demasiado peligroso en solitario, retirarse y evitar reintentos en bucle.
   Que el guía vuelva por su cuenta no demuestra que el seguidor se recuperó. Ningún periodo de más de 90 s
   inmóvil sin motivo verificable. Distinguir descanso, conversación y espera.
3. **1B · Medir apoyo real.** Solo suma fuerza un compañero cercano con posición fiable. Priorizar la visión directa.
   Probar un compañero quieto mientras otro sube de nivel, una posición invalidada y un explorador que cambia
   de mapa. Una lista renovada no rejuvenece las coordenadas ni los datos de vida.
   Verificar la retirada del apoyo en la selección de campo y en el perfil aplicado tras una separación o cambio de mapa.
4. **1C · Aislar conversaciones.** Separar historial y respuestas por interlocutor y canal. Enviar un mensaje público
   mientras se prepara una respuesta a un susurro. Exigir que ni la respuesta ni el contenido privado pasen al
   contexto público. Reducir y medir los saludos repetidos. Guardar silencio si dos personas se hablan entre sí.
5. **1D · Revisar cada sesión.** El informe debe detectar los bloqueos de Bram y Nilo del 23 de diciembre sin
   marcar los descansos legítimos. Usar la sesión local `fleet-20261223-154429.json` y los eventos individuales.
   Después realizar una prueba integrada de 20 minutos con separación provocada. Si el caso no ocurre, dejarlo inconcluso.

**Estado de 1A–1D** · Código escrito y revisado por lectura. Ningún criterio de ejecución está acreditado todavía.
Los umbrales de aceptación siguen en 30 y 90 s. En esta versión se eligió abandonar a los 60 s y esperar al menos
120 s y un reencuentro antes de seguir al mismo guía en ese campo. Son ajustes provisionales.
Falta contrastar los registros y observar una sesión en vivo. Ver [estado actual](CURRENT_STATE.md).

### Preparación en paralelo mientras el equipo está ocupado

La etapa 1 sigue abierta. Se adelantaron ocho bloques de código por lectura de fuentes, sin ejecutar el proyecto.
Las cinco etapas y sus criterios de aceptación se mantienen. Activar cada opción por separado tras revisar la anterior.

| Orden | Código preparado | Qué falta demostrar |
|---|---|---|
| 1 | Recuerdos con evidencia de proximidad, ayuda y muertes. | Dos personajes recuerdan solo lo que pudieron observar. |
| 2 | Panel con alertas, actividad, apoyo y comparación entre sesiones. | El panel detecta los bloqueos conocidos y omite el contenido privado. |
| 3 | Conciliación de tratos y continuación individual tras Job 10. | Un reinicio no duplica operaciones. El novato retoma la caza con equipo y habilidades válidos. |
| 4 | Peticiones de compañía, espera, cancelación y Heal. | Traveler recibe una respuesta coherente y puede interrumpir el favor sin bloquear el combate. |
| 5 | Recuerdo de favores, invitaciones y citas privadas. | Reconocer a la persona tras reiniciar y reprogramar una ausencia sin castigarla. |
| 6 | Prioridades de actividad, exploración y compras en solitario. | La elección cambia por una necesidad real y se interrumpe al aparecer peligro. |
| 7 | Cuaderno personal y consultas acotadas a SearXNG. | El bot distingue una pista de una observación y sigue jugando si la búsqueda falla. |
| 8 | Selección por horario al iniciar y borradores de Thief y Merchant. | Medir seis y luego ocho personajes, integrar una clase cada vez y revisar su progreso. |

Las citas de este bloque son entre persona y personaje. Las expediciones entre bots, los cambios de líder
y la ampliación de la población siguen pendientes. La [guía](USER_GUIDE.txt) recoge los controles opcionales.

### Segunda entrega y continuidad

- Ante una petición de Traveler, comprobar destinatario, capacidad y situación antes de aceptar. Registrar qué
  se acordó, cuándo termina, qué avance se observó y cómo se cancela. Comprobar tanto aceptación como rechazo,
  una orden de parar y el recuerdo del resultado al reencontrarse.
- Antes de la etapa 3, resolver los tratos interrumpidos sin repetir operaciones ambiguas y dar continuidad al
  novato de la flota tras Job 10 con clase, build y equipo compatibles. Tras reiniciar, exigir que se mantengan
  metas y relaciones y que no se dupliquen compras ni entregas.
- Conservar metas, recuerdos, relaciones, compromisos y horarios entre sesiones. Usar hora real sin inventar
  progreso durante una desconexión. Reprogramar citas perdidas por apagado o fallo técnico sin penalizar la
  confianza. Distinguir las citas con hora de los favores abiertos.
- Mantener rAthena como autoridad y OpenKore para las acciones frecuentes. Cada actividad debe declarar cómo
  empieza, qué cuenta como progreso y cuándo se abandona. El personaje aprende primero de su experiencia y
  después de testimonios atribuidos. Reservar SearXNG para dudas excepcionales.

### Decisiones aprobadas

- Aplazar Population Engine hasta medir la capacidad con personajes completos. Evaluarlo solo en copia separada.
- Pasar a 6 y después 8 personajes con horarios individuales. No se exige conexión simultánea.
- Priorizar respuestas a personas. Traveler gana confianza y favores igual que los demás jugadores.
- Los personajes deben iniciar actividades con el jugador por iniciativa propia y recordarlas al reencontrarse.
  Ampliar las alternativas a la caza con visitas a tiendas y Kafra, búsqueda de objetos, exploración, encuentros
  y ayuda a novatos, según las necesidades observadas.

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

## Antecedentes de diciembre

El plan del 14 de diciembre cubría observación y recursos, habilidades, clases, flota de cinco y cooperación.
Se probaron Acolyte y Archer con personajes de prueba, curas, roles, Provoke y avisos de combate.
Los límites de estas pruebas están en la sección 8 de la revisión externa.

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
- **Escala:** del [tercer agente](R5_THREE_AGENTS.md) a las primeras pruebas de flota. La capacidad sostenible queda por medir.
- **Prueba larga** ≥ 4 h: aparcada por el usuario hasta que R3 funcione.
- **P4** (conocimiento web): sin integrar; reconsiderar solo si R3 muestra una necesidad concreta.

## Reglas de trabajo

Un resultado a la vez, con prueba corta en vivo; evidencia en `docs/evidence/` cuando hay hallazgos reales.
Los umbrales se fijan antes de la prueba de aceptación; si no se cumplen, se registra la decisión, no se relajan.
Lote D hecho (código retirado); lote G (limpieza del repositorio) solo con OK del usuario.
