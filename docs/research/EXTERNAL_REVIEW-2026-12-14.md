# Revisión externa (Codex/ChatGPT) del 2026-12-14: evaluación y plan adoptado

Contexto: el usuario pidió una revisión externa del proyecto hasta el commit `a1c153b`, con un prompt que resumía
visión, arquitectura, máquina, decisiones y problemas abiertos. Claude la evaluó contra el código. Este
documento conserva qué se verificó, qué se adopta, qué se descarta y el plan resultante. Documentos
relacionados:
- [SCALE_PLAN](SCALE_PLAN.md): límites de la máquina y decisiones del usuario;
- [RO_GAMEPLAY_DESIGN](RO_GAMEPLAY_DESIGN.md): jugabilidad de RO y sus prioridades.

**Estado:** plan aprobado; Resultado 1 hecho el 2026-12-14 (sección 5), con un criterio inconcluso.

## 1. Hallazgos verificados en el código

| # | Hallazgo | Evidencia | Consecuencia |
|---|---|---|---|
| A | El observador oculto no activa Gemma | `bridge/r1/r1_social.pl`, líneas 10–11: los personajes con @hide nunca llegan al bot. `SocialController.audience()` solo mira `present` | Si el usuario sigue a un bot con «Juego real», ve respuestas fijas. Fallo del cambio `a1c153b` |
| B | Líder global y tope de 12 por grupo | `leader()` devuelve el nombre menor de todos los bots; `MAX_PARTY 12` en `vendor/rathena/src/common/mmo.hpp` | Con más de 12 bots, el resto no puede entrar al único grupo |
| C | La memoria del supervisor crece con la sesión | `EventTail.events` acumula todos los eventos desde el inicio; la rotación (`ROTATE_BYTES` 16 MiB) solo ocurre al arrancar | El trío generó 2,5 MB y 7 150 líneas en 30 min. En 4 h, ~20 MB de archivo y **estimado** 60–100 MB de objetos por supervisor, lo que puede duplicar el coste por bot |
| D | El Job Changer ya ofrece las 6 clases | `config/npc/first-job-changer.txt` (Prontera 153,193): Novice con nivel de oficio 10 y 0 puntos libres; elige Swordman, Mage, Archer, Acolyte, Merchant o Thief | No hacen falta las misiones originales; falta generalizar `first_job`, las builds y el equipo. Ya corregido en RO_GAMEPLAY_DESIGN |
| E | Documentación desactualizada | HANDOFF decía «Siguiente: R3»; CURRENT_STATE hablaba de 359 tests | Corregido en `68aa82d` |

También verificado:
- `quiet_reply` es determinista: la misma frase recibe siempre la misma respuesta, sin efecto de la
  personalidad ni de la relación.
- OpenKore trae `checkMonsterCleanness` (`src/Misc.pm`, línea 1959), `attackAuto_party`, `follow`,
  `partySkill`, `attackSkillSlot`, `useSelf_skill`, `storageAuto` y `saveMap`.

Que existan no prueba que funcionen con nuestros perfiles; hay que probar cada uno.

## 2. Ideas adoptadas

1. **Señal de observación (corrige A).** El panel publica una señal temporal, «el usuario observa a X», que
   caduca sola. El supervisor de X la lee y activa Gemma para lo que el usuario puede leer.
   - El bot nunca recibe la existencia ni la posición de Visitor: la señal afecta al presupuesto de
     inferencia, no a lo que el personaje sabe.
   - **Decisión añadida por Claude:** si el panel muestra el chat de grupo del bot observado, ese canal también
     cuenta como leído.
2. **Memoria acotada del supervisor (corrige C).** Ventana temporal en `EventTail`, estadísticas incrementales y
   el histórico en disco. Antes, medir la RAM real de Perl y de Python por separado.
3. **Grupos locales sin líder global (corrige B).** Primer paso barato: grupos de 3–5 entre bots que se
   encuentran, con un tope por debajo de 12. La puntuación rica (confianza, nivel, personalidad,
   disponibilidad) queda para cuando haya 10 o más bots.
4. **Turnos del chat público por cercanía y conversación, no por mapa.** Si se nombra a alguien, contesta ese.
   Si la pregunta es abierta, hay una demora variable y los demás callan si otro ya respondió. Dos parejas
   lejanas pueden hablar a la vez. Corrige la idea de «turno por mapa» de SCALE_PLAN 5.5.
5. **Ocupación de mapas por percepción propia.** Cada bot registra los jugadores vistos, el tiempo entre
   objetivos y los intentos fallidos, y penaliza los campos congestionados según su propia experiencia, sin
   tabla global. Probar antes `checkMonsterCleanness` para no robar monstruos.
6. **Respuestas sin LLM con personalidad.** Gramática por intención, hecho, relación, personalidad y forma; un
   historial breve para no repetirse; y la opción de **callarse**. Los rasgos deben cambiar decisiones reales:
   un bot generoso regala más, uno prudente arriesga menos.
7. **Memoria episódica pequeña** para cuando aparece un humano: eventos confirmados, lo que dijo el otro
   (marcado como dicho, no como hecho) y planes pendientes. Se construye de forma determinista con lo que ya se
   registra. Contexto dinámico de unos 400–800 tokens, a medir.
8. **Generador de personajes con semilla:** clase, build, sociabilidad, riesgo, economía, motivación, horario y
   estilo de escritura, reproducibles a partir de la identidad.
9. **Orden de clases:** Acolyte, Archer, Thief, Merchant y Mage.
10. **Población con horarios y estados:** activo, descanso o desconectado. Un desconectado no gana nada.
11. **Disco:** registros e informes en D:, rotación durante la ejecución, compresión de sesiones cerradas.
    Nunca se borran tratos sin conciliar.

## 3. Lo que se toma con cautela o se descarta

- **Cifras de capacidad** («50–60 optimizado, 65–75 favorable, 150–300 personajes»). Dependen de un coste de
  Python de 10–20 MiB por bot que nadie midió. Su tabla de horarios (55 en hora punta) roza su propio máximo.
  **Ningún objetivo numérico por encima de lo medido.**
- **Supervisores por grupos de 8–12 bots.** Es razonable, pero obliga a sacar las variables globales de
  `run_r1` (`NAME`, `PORT`…); el coste es L. Solo si, con C corregido, la RAM medida lo exige.
- **Grupos dinámicos con puntuación rica:** aplazado, ver la idea 3.
- **Aceptación del combate con +10 % de experiencia por hora en 20 min.** La muestra es ruidosa. Se usarán
  corridas más largas o varias por variante, en el mismo campo y con el mismo bot.
- **Descartado por ahora:** RL, fine-tuning, modelos pequeños adicionales, sustituir OpenKore, progreso
  simulado sin conexión, infraestructura distribuida, la prueba de ≥ 4 h antes de validar lo nuevo, segunda
  clase y gremios.

## 4. Plan adoptado (propuesto; cada umbral se fija antes de su prueba)

### Resultado 1: validar y medir (S–M)

Señal de observación (A), `EventTail` acotado (C), medición de la RAM de Perl y Python, y validación en vivo de
lo hecho el 2026-12-14 con los 3 bots actuales.

Aceptación (30 min, 3 bots):
- 0 peticiones de chat al LLM sin público ni señal;
- ≥ 1 conversación con la señal activa que use Gemma;
- 0 peticiones a Groq para el campo;
- ninguna salida de campo antes de `MIN_STAY_S` salvo muerte o peligro (inconcluso si no hay ninguna subida de
  nivel);
- 0 desconexiones;
- RAM por proceso registrada.

### Resultado 2: habilidades en combate (S–M)

Bash con `attackSkillSlot` para Swordman, condiciones de SP, reposo también por SP y registro de usos.

Aceptación:
- ≥ 20 usos confirmados;
- 0 bucles sin SP;
- 0 muertes atribuibles;
- mejora de la experiencia por hora con una muestra suficiente (duración a fijar en el diseño).

### Resultado 3: Acolyte, Archer y generador de personajes (M)

`first_job` generalizado al Job Changer existente; builds, equipo, flechas y SP; 2 personajes nuevos creados
con el generador.

Aceptación:
- 2 cambios de clase confirmados por el servidor tras alcanzar los requisitos legítimamente;
- ≥ 15 min autónomos por clase;
- 1 habilidad propia usada por clase;
- 0 intervenciones.

### Resultado 4: flota de 5 bots (M)

Lanzador con entrada escalonada, panel de flota, salud agregada, rotación en ejecución y grupos sin líder global
con tope de tamaño. Requiere reiniciar rAthena para aplicar `allow: 127.0.0.1`.

Aceptación (30 min y después 1 h):
- 5 conectados;
- 0 procesos duplicados;
- 0 desconexiones;
- 0 intervenciones;
- GPU ≤ 14 336 MiB y RAM libre ≥ 0,5 GiB;
- 2 grupos formados;
- 0 tratos sin conciliar.

### Resultado 5: comunidad cooperativa (M–L)

Curación de un Acolyte con `partySkill`, seguimiento y asistencia, memoria episódica, respuestas sin LLM con
personalidad y ocupación por percepción propia.

Aceptación:
- ≥ 5 curaciones a compañeros si hay ocasión;
- ≥ 10 min de caza conjunta;
- 0 intrusiones en conversaciones dirigidas;
- 0 contradicciones con hechos confirmados en 10 respuestas revisadas.

Después: escalón de 10 bots; luego optimizar los supervisores según lo medido; luego 20–30 bots y población por
horarios.

## 5. Resultado 1: resultado (2026-12-14)

Implementado:
- señal de observación del panel (`agent/observed.py`);
- `EventTail` con ventana de 30 min y resumen final releído del disco;
- RAM por proceso;
- contadores `social_stats`;
- **GPU por encima del límite = seguir sin Gemma, sin parar** (decisión tomada al continuar, tras parar un
  intento a los 306 s por una aplicación ajena que ocupaba ~12 GB);
- `r3_pair` ya no precarga Gemma.

Prueba en vivo: 3 bots, 30 min de caza tras formar el grupo en 82 s. Informe
`runtime/shared/r3-party-20261214-013418.json`. Encuentro en `prt_fild06:183:145:5`, porque prt_fild08 está
marcado como peligroso para Sela.

| Criterio | Resultado |
|---|---|
| 0 peticiones de chat al LLM sin público | ✅ 0 redacciones, 7 respuestas fijas |
| ≥ 1 conversación redactada por Gemma con la señal | ⚠️ **inconcluso**: ninguna conversación coincidió con una observación registrada (al final el panel miraba a Nilo). Se añade `observed_samples` para medirlo |
| 0 peticiones a Groq para el campo | ✅ 5 decisiones, todas `local` |
| Ningún cambio de campo antes de `MIN_STAY_S` salvo muerte o peligro | ✅ 0 cambios de campo en 5 subidas de nivel. Pero se registraron como `local` y no `min_stay`: el arranque heredaba la llegada de la sesión anterior. **Corregido**: un arranque cuenta la llegada desde ese momento |
| 0 desconexiones, 0 intervenciones | ✅ 0 y 0; además, 0 muertes |
| RAM por proceso registrada | ✅ cliente Perl: 95–100 MB de working set y 86–92 MB privados; supervisor Python: 36–38 MB de working set y 26–30 MB privados |

Además:
- **Turnos:** 6 conversaciones de grupo cortas, `floor_violations` 0, 1 respuesta por petición.
- **Mensajes/h:** 8–14 (antes 12–30).
- **Muertes de monstruo/h:** Tarin 430, Nilo 517, Sela 352, todas por encima de la prueba del trío (396 / 288 /
  208), con los tres en prt_fild06. La causa no está aislada.
- **GPU:** máxima 13,9 GB por la aplicación ajena, bajo el límite (`gpu_busy_s` 0). RAM libre mínima 4,8 GiB.

**Capacidad recalculada** con lo medido: ~135 MB de working set por bot (cliente + supervisor), 0 GPU sin
público, ~6 % de un núcleo. Con 6,5–7 GB reservados, **~50 bots por RAM**, a confirmar en los escalones de 5
y 10 bots.

**Siguiente:** Resultado 2 (habilidades en combate). La prueba de la señal con Gemma puede repetirse cuando
el usuario mire una conversación en el panel.

## 6. Resultado 2: resultado (2026-12-14)

**Hecho.** Bash (SM_BASH) mediante `attackSkillSlot` de OpenKore.
- **Cuándo se usa:** solo si el personaje la aprendió (habilidades observadas en el sample) y con SP > 30 %.
- **Nivel:** sin `lvl`, así que OpenKore usa el nivel aprendido.
- **Descanso:** el descanso por HP dura hasta que el SP llega al 50 % (`sitAuto_sp_upper 50`); no hay descanso por SP solo.
- **Observador:** registra SP, habilidades aprendidas, cada uso confirmado por el servidor (`skill`) y cada rechazo (`skill_fail`, causa 1 = falta de SP).
- **Resumen:** `skills` con usos, daño, rechazos y `no_sp_loops`.
- **Recarga:** una habilidad recién aprendida regenera el perfil en el mismo campo.
- **Control:** `--no-skills` sirve de brazo de control; `scripts/r2_skills_ab.py` es un driver A/B en cruce.

**Prueba en vivo:** se cortó por decisión del usuario tras ~14 min del primer tramo; el A/B quedó sin hacer.
- **Tarin con Bash** (Bash 2, SP máx. 52): 14 usos confirmados, 1696 de daño, 0 rechazos, 0 bucles de SP, 0 muertes, 0 desconexiones.
- **Nilo de control:** 0 muertes.
- **Exp/h:** no se mide por falta de comparación válida. Tarin pasó 341 s de 823 en ir a vender y Nilo 216 s, y son bots distintos.
- **Criterios de aceptación:** de ≥ 20 usos solo se llegó a 14 (a ~1 uso/min, con la regeneración de SP como límite); se cumplen 0 bucles de SP y 0 muertes.
- **Decisión del usuario:** el beneficio se da por evidente (más daño por golpe) y no se mide la mejora de exp/h.

**Mejora siguiente:** más SP para más Bash (INT en la build, pociones de SP o descanso por SP).

## 7. Resultado 3: resultado (2026-12-22)

**Hecho**, con personajes creados directamente en la BD (`scripts/create_test_character.py`) y pruebas cortas, por decisión del usuario.
- **Lia (Acolyte 25/20), 5 min:** 27 kills, 0 muertes; Heal y Blessing usados sobre sí misma.
- **Bram (Archer 25/20), 4 min:** 44 kills, 0 muertes, 0 desconexiones; arco y flechas puestos; 2 Double Strafe, 664 de daño, 0 rechazos.
- **Límite de Bram:** SP máx. 61 y uso solo con SP > 25 %, así que casi todo su daño es ataque normal.
- **Corregido:** cierre de OpenKore por recarga durante `buyAuto`; arco cambiado por daga; flechas sin equipar; flechas
  disparadas contadas como `inventory_loss`.

**No demostrado:** los cambios de clase a Acolyte y Archer con el Job Changer, los 15 min por clase, la compra
automática de flechas y el generador de personajes con semilla.

## 8. Resultados 4 y 5 (2026-12-22)

**Resultado 4, flota de 5:** `scripts/fleet.py run|stop` arranca de forma escalonada, vigila y resume; el panel suma la flota.
- **En vivo, ~5 min (cortada por el usuario: prueba demasiado básica):** 5 bots juntos el 100 % del tiempo, 184 kills,
  0 muertes y 0 desconexiones. No hubo 30 min ni 1 h, y no quedó medida de RAM.
- Un solo grupo (tope 12). Un bot solo en un grupo viejo lo abandona para que el líder pueda invitarlo (Nilo lo hizo en vivo).

**Resultado 5, primera parte: Lia cura, bendice y sigue.**
- **Curar y bendecir:** regla `party_skill` → `partySkill` de OpenKore, a 8 casillas. Heal si el compañero baja del 70 %;
  Blessing e Increase AGI con SP > 60 %.
- **Seguir:** regla `follow_member` → plugin `r1_follow`. Sigue al primero de Tarin, Nilo o Bram que esté en su grupo y en su
  campo; si no hay nadie, caza sola.
- **En vivo:** Lia cruzó 96 casillas hasta Bram y se quedó cerca; Blessing y AGI sobre él; un Heal lo llevó de 150 a 360 HP
  (herido a propósito en la BD). 0 muertes.
- **Límite:** el cliente no conoce el HP de un compañero hasta que cambia una vez; antes de eso no lo cura.

**Resultado 5, segunda parte: combate en equipo con roles y avisos (2026-12-22).**
- **Roles:** Tarin es el tanque y no sigue a nadie; Nilo sigue a Tarin; Bram a Tarin o Nilo; Lia a cualquiera de los tres.
  Los objetivos compartidos salen de la asistencia nativa de OpenKore. Correa de 14 casillas (`r1_follow`): más lejos,
  un seguidor no empieza peleas propias.
- **Provoke:** regla `guard_skill` → `monsterSkill`, solo sobre monstruos que pelean con un compañero (condición `r1_on_member`).
- **Fuerza del grupo:** cada compañero visto en el mismo mapa (`party_here`, hasta 3) suma medio luchador al evaluar monstruos.
  Al cambiar el número se regenera el perfil; si el campo es peligroso sin ellos, el bot elige otro.
- **Avisos:** `agent/callouts.py`, sin modelo, solo de hechos propios confirmados; 20 s entre avisos y 30 por hora.
  Nunca cuentan como conversación.
- **Comida:** más de 80 manzanas o 50 hierbas rojas se venden (`keep_max`): 239 manzanas mantenían a Nilo yendo a la ciudad.
- **En vivo, tres tandas de ~4 min con los cuatro en un grupo:**
  1. prt_fild06: 103 kills a los 3,5 min, 0 muertes; campo demasiado fácil para curar o provocar.
  2. moc_fild02 (Peco Peco): 4 curas sin preparar a Tarin. Murió por un Sonic Blow de 280 y propuso otro campo; aceptaron los tres.
     Nilo se separó, y de ahí la correa.
  3. moc_fild02 con correa: 0 muertes, 7 curas a Tarin, 1 Provoke; Bram y Lia volvieron con él tras su teletransporte.
- **Puesta en escena:** posición inicial, HP/SP llenos, grupo, Provoke 3 de Tarin y campo fijado con meet.json.
- **Límites:** la correa no está probada con Nilo (pasó la tercera tanda reponiendo alas); la evaluación no conoce las
  habilidades de los monstruos; los kills suman participaciones, no monstruos distintos.

**Aprender de los golpes (2026-12-22; sustituye a la tabla de habilidades peligrosas, `1f2f879`).**
- Decisión del usuario: una población creíble descubre, se equivoca y aprende. La tabla que rechazaba de antemano al Peco
  Peco se ha quitado. Nadie sabe nada al empezar; no hay modelo ni consulta de habilidades.
- `agent/lessons.py` (`lessons.json` por bot): un golpe ≥ 50 % del HP máximo es un susto. Puntos: propio 1, muerte por ese
  golpe +1, visto en un compañero 0,5, su muerte +0,5, contado por el chat 0,5. Cada bot tiene su aguante fijo (0,5 a 2:
  Lia 0,71, Tarin 1,44, Nilo 1,56, Bram 1,99); al alcanzarlo deja de buscar ese monstruo, aunque se defiende.
- Vuelve a intentarlo tres niveles después o cuando el golpe ya no es la mitad de su HP; entonces basta otro susto.
- Quien recibe el golpe avisa al grupo («Peco Peco hits hard, 288 in one blow!»).
- La primera muerte en un mapa con compañeros al lado se perdona y el bot vuelve con ellos; la segunda en tres niveles no.

**El grupo comparte campo y viajes (2026-12-22).**
- Guía: quien no sigue a nadie (Tarin); si no está, el siguiente de la lista `follow_member`. Anuncia el campo a quien se
  conecta y en cada mudanza; los demás lo validan con la fuerza del grupo entero y van, o dicen que se quedan.
- Quien sale a la ciudad lo dice. Con el guía van todos; con otro, solo quien tenga ≥ 20 % de peso o ninguna ala de mosca.
  Tras un viaje propio no se une a otro en 5 min. Acción nueva `town` de r1_act (inicia el sellAuto nativo).
- r1_reload olvida la ruta en curso si cambia el campo: antes terminaban de caminar al campo viejo (~2 min).
- **En vivo:** Tarin anunció moc_fild02 una vez y los tres aceptaron y llegaron. Nilo atacó Peco Pecos, recibió 288 de 373 HP,
  avisó, y los cuatro guardaron la lección. Al salir Tarin (viaje iniciado a mano) los otros tres se unieron en 13 s. 0 muertes.
- **Límites:** nadie llegó a su aguante en vivo, así que evitar un monstruo por experiencia solo está probado en la suite;
  la mudanza acordada va ahora antes que el refit de equipo, también solo en la suite. Los viajes son a pie, varios minutos.
  La correa sigue sin probarse con Nilo.

**Falta del Resultado 5:** memoria episódica, respuestas con personalidad sin modelo y ocupación de mapas.
