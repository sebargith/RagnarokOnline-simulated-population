# E1–E3 — equipo de tiendas NPC y métricas de progreso (2026-11-16)

Resultados del [diseño](../PROGRESSION_ECONOMY.md), movidos aquí el 2026-12-12.

## Resultado E1–E2 (2026-11-16)

- **E1:** `scripts/build_p5_equipment.py` añade precio, tiendas, peso, ranuras y refinado; `scripts/build_p5_loot.py`
  genera `config/p5-loot.json` (botín de 214 monstruos con tasa 1x y valor de venta NPC).
- **E2:** `agent/gear_plan.py` (sin LLM) elige la mejor pieza propia por ranura y las compras asequibles en orden de
  prioridad, todas en un viaje y dentro de la reserva. Regla `upgrade_gear` en `config/r1-policy*.json`; decisiones
  con sus datos en `runtime/r1-*/gear-decisions.jsonl`. El supervisor regenera el perfil si cambia la compra
  (sin planner, como mucho una vez cada 120 s); las reglas configuradas ya llegan a un personaje en marcha.
- **Ejecución:** compra nativa con `buyAuto` (máx. 1). Equipar **no** puede ser nativo: la puerta de `equipAuto`
  lee un número como índice de inventario y los nombres vienen de la tabla coreana. El plugin `bridge/r1/r1_equip.pl`
  llama a `bulkEquip` de OpenKore con los ids de `r1_equip_<ranura>`.
- **En vivo (Nilo, Swordman 13, `prt_fild00`):**
  - tanda 1 (15 min): compró Blade, Guard y Sandals (3 400 z de 5 495) pero no los equipó (fallo de `equipAuto`);
    3 viajes a la ciudad, 336 s de abastecimiento. 0 muertes, 0 eventos inesperados;
  - tanda 2 (6 min, con `r1_equip` y compras agrupadas ya en el código): equipó las tres piezas en el campo en un solo
    paso; 0 refits, 0 muertes, 0 inesperados.
- **Sin demostrar:** la mejora de poder. Kills por hora de caza: 301/h con Knife (26 en 311 s) y 269/h con Blade
  (27 en 361 s); muestras demasiado pequeñas. Medirlo es E3 (tiempo por kill y daño recibido por monstruo).
- **Pendiente:** ver en vivo un viaje con varias compras agrupadas; sexo no observado (solo piezas `Both`).

## Resultado E3 (2026-11-16)

- **Medición:** `r1_observer` añade a cada kill el tiempo desde `attack_start`, golpes, fallos, daño hecho y recibido y
  esquivas (datos que OpenKore ya guarda en el monstruo). `agent/progress.py` da poder del equipo puesto, patrimonio a
  precio NPC, combate por monstruo **separado por equipo puesto** y kills/EXP por hora de caza. Va en cada resumen de
  `watch` y en `run_r1.py progress`.
- **Comparación A/B en vivo** (Nilo, `prt_fild00`, mismo Guard/Suit/Sandals, 10 min cada una; en A se forzó el Knife
  editando solo `r1_equip_rightHand` del perfil generado; B empezó en nivel 13 y subió a 14, A fue en 14):

  | Métrica | Knife (ATK 17) | Blade (ATK 53) |
  |---|---|---|
  | Kills / hora de caza | 322 | 394 (+22 %) |
  | EXP base / hora de caza | 2 623 | 3 546 (+35 %) |
  | Hornet: golpes por kill / daño recibido por kill | 5,0 / 38,0 | 4,2 / 31,6 |
  | Daño por golpe: Hornet (pequeño) / Poring (mediano) | 55,5 / 61,3 | 59,9 / 74,4 |
  | Kills por hora total (con descanso) | 263 | 269 |

  Muestras pequeñas (44–45 kills); 0 muertes y 0 inesperados en ambas.
- **Hallazgo de mecánica:** la mejora existe pero es mucho menor que 17 → 53 ATK. En pre-Renewal
  (`db/size_fix.yml`) la espada de una mano hace el **75 %** a monstruos pequeños y la daga el 100 %; el 80 % de
  los spawns de `prt_fild00` son pequeños.
- **Ajuste hecho:** el arma se puntúa por ATK × modificador de tamaño medio del campo de caza (spawns normales por
  cantidad; tabla fija `size_fix` en `config/p5-equipment.json`; `size` en `config/p5-monsters.json`). Lo que se lleva
  y lo que se vende se puntúan igual. En `prt_fild00` el Blade sigue ganando (42,3 frente a 40,9 del Main Gauche,
  por el 20 % de Poring mediano), así que la A/B no se repitió; en un campo solo de pequeños elegiría la daga.
- **Sin explicar del todo [por verificar]:** aun con tamaño, el Blade debería rendir ~2,6 veces el Knife en ATK de arma
  y solo dio +8 % de daño por golpe a Hornet. Hipótesis: con DEX 9, el ATK del arma sale al azar entre un mínimo
  ligado a la DEX y su máximo, más el ATK por STR y la maestría, que no cambian. No se modela (la revisión
  desaconseja un modelo de daño propio); la medición de E3 es la referencia.
