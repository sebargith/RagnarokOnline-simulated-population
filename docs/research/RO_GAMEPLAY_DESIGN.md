# Ragnarok Online pre-Renewal: progresión, juego y comunidad, y cómo integrarlo en el simulador

Estado: **propuesta de diseño** (2026-12-13, Claude), pendiente de priorización del usuario.
Fuentes: conocimiento general del juego clásico y la configuración del servidor local fijado (`vendor/rathena`),
que es la que manda. Las cifras del servidor se citan de sus archivos. El resto describe el juego y conviene
verificarlo contra `db/pre-re` antes de implementar cada parte.

## 1. Cómo progresa un jugador

**Dos niveles.** El nivel base (máximo 99) da puntos de estado y HP/SP. El nivel de oficio da puntos de
habilidad. Se gana experiencia de ambos matando monstruos y, en menor medida, con misiones.
- Servidor local a tasas oficiales 1×: `base_exp_rate: 100` y drops 100 en `conf/battle/exp.conf` y `drops.conf`.
- Morir quita un 1 % de la experiencia del nivel (`death_penalty_base/job: 100`).

**Escalera de clases.**
- Novice. A nivel de oficio 10 (`NV_BASIC` 9) pasa a primera clase: Swordman, Mage, Archer, Acolyte, Merchant o
  Thief. Cada una tiene su misión en `npc/pre-re/jobs/1-1/`.
- Segunda clase a nivel de oficio 40–50, con misión propia (`npc/jobs/2-1`, `2-2`):
  - 2-1: Knight, Wizard, Hunter, Priest, Blacksmith, Assassin;
  - 2-2: Crusader, Sage, Bard/Dancer, Monk, Alchemist, Rogue.
- Después, renacimiento (High Novice → clases trascendentes) a 99/50. Es una meta muy larga a tasas 1×.

**Build.** Seis estados: STR, AGI, VIT, INT, DEX y LUK. Las builds clásicas son:
- melé STR/AGI o STR/VIT;
- Archer DEX/AGI;
- Mage INT/DEX;
- Acolyte de apoyo INT/VIT/DEX.

Los puntos no se reasignan, así que el plan de build es una decisión de largo plazo.

**Curva de caza.** El jugador sube de zona según su fuerza:
- Prontera, Payon o Geffen con Poring, Lunatic y Fabre;
- después Rocker, Wolf y Spore;
- después mazmorras: Payon Cave, Orc Dungeon, Byalan, Ant Hell, Culverts, Clock Tower, Glast Heim…

La regla práctica es cazar monstruos de nivel parecido que se maten rápido y sin riesgo de grupos grandes.

**Objetos.**
- Equipo de tienda NPC: barato, cubre los primeros niveles.
- Drops: equipo con ranuras y, sobre todo, cartas, con probabilidad ≤ 0,01–0,1 %. Una carta se inserta en una
  ranura y cambia la build. Es el gran motor de valor.
- Refinado: +1…+10 con mineral (Phracon/Emveretarcon para armas, Elunium para armaduras), con riesgo de
  romper la pieza por encima del nivel seguro.
- Consumibles: pociones, Fly Wing (teletransporte en el mapa), Butterfly Wing (vuelta al punto de guardado),
  flechas y gemas para habilidades.

**Zeny.** Sale de vender botín al NPC (más con Overcharge del Merchant) y de vender a jugadores. Se gasta en
pociones, equipo, refinado y los servicios de la Kafra.

## 2. Cómo se interactúa con el juego

- **Movimiento:** caminar, portales entre mapas, Kafra (teletransporte de pago, almacén compartido por cuenta,
  punto de guardado), Fly/Butterfly Wing, y más adelante el skill Warp Portal del Acolyte/Priest.
- **Combate:** ataque básico y habilidades activas que gastan SP (Bash, Magnum Break, Double Strafe, Fire Bolt,
  Heal…). También pasivas, buffs propios (Endure, Increase AGI) y descanso sentado para regenerar.
- **NPC:** tiendas, misiones de oficio, misiones de colección («trae 10 Jellopy»), refinador y servicios.
- **Peso:** por encima del 50 % no se regenera; por encima del 90 % no se ataca. Obliga a vender o guardar.

## 3. Cómo es la comunidad

- **Grupo (party):**
  - Reparte la experiencia por igual si los niveles están a ≤ 15 entre sí (`party_share_level: 15` en
    `conf/inter_athena.conf`).
  - Roles: tanque (Swordman/Knight/Crusader), apoyo (Acolyte/Priest: Heal, Blessing, Increase AGI),
    daño a distancia (Archer/Hunter, Mage/Wizard).
  - Los grupos de mazmorra son el centro social del juego.
- **Comercio:** intercambio directo, puestos de venta del Merchant (Vending, la «calle comercial» de Prontera),
  chat rooms para anunciar compra y venta, y precios formados por escasez.
- **Gremios:** emblema, chat de gremio, alianzas, y War of Emperium (guerra de castillos semanal).
- **Chat:** público, susurro, grupo y gremio. La conversación social (saludos, pedir ayuda, celebrar un nivel o
  una carta) forma parte de la «credibilidad».
- **Ayuda a novatos:** veteranos que regalan pociones, dan buffs o acompañan.

## 4. Qué cubre hoy el simulador

| Área | Estado | Dónde |
|---|---|---|
| Caza autónoma, elección de campo, huida, descanso, muerte y vuelta | ✅ | `run_r1.py`, `build_r1_profile.py`, planner |
| Venta de botín y compra de consumibles en NPC | ✅ | reglas `sell_loot`, `buy_*` |
| Equipo de tienda NPC (E1–E3) | ✅ | `agent/gear_plan.py` |
| Reparto automático de estados y habilidades | ✅ (Novice/Swordman) | `p5-builds.json`, `statsAddAuto`, `skillsAddAuto` |
| Cambio a primera clase | ✅ solo Swordman | `install_first_job.py`, `first_job` |
| Estancia mínima en campo | ✅ en tests, sin probar en vivo | `MIN_STAY_S` |
| Percepción social, conversación, grupo de 3, planes compartidos | ✅ | `agent/social.py`, R3–R5 |
| Regalo y venta entre bots conciliados con el servidor | ✅ mínimo | `agent/deals.py`, E5 |
| **Uso de habilidades en combate** | ❌ (se aprenden, no se usan) | — |
| Kafra: almacén, guardado, teletransporte | ❌ (`storageAuto 0`; guardado fijo) | — |
| Otras primeras clases (Mage, Archer, Acolyte, Merchant, Thief) | ❌ | builds esbozadas en `p5-builds.json` |
| Segunda clase | ❌ | — |
| Mazmorras | ❌ (solo campos) | — |
| Cartas, ranuras, refinado (E4) | ❌ | — |
| Apoyo en grupo (curar, buffs), roles | ❌ | — |
| Vending / mercado entre bots con precios | ❌ (solo regalo y venta a precio NPC) | — |
| Misiones de colección | ❌ | — |
| Gremio | ❌ | — |

## 5. Prioridades

Criterio: primero lo que más mueve la progresión **y** la credibilidad con menos riesgo, reutilizando el
patrón que ya funciona. OpenKore `auto` ejecuta, una política declarativa genera su configuración, un
planificador determinista decide, el LLM solo actúa en decisiones de alto nivel o en el chat, y cada cosa se
valida contra el servidor.

### P1 — Combate con habilidades (alto impacto, bajo coste)

Hoy un Swordman con Bash 10 solo da golpes normales.
- **Diseño:** la build declara habilidades de ataque y de uso propio con condiciones. Ejemplos: `SM_BASH` si
  SP ≥ 30 % y el objetivo es viable; `SM_MAGNUM` con ≥ 3 enemigos cerca; `SM_ENDURE` al recibir varios
  atacantes. `build_r1_profile.py` las traduce a bloques `attackSkillSlot` y `useSelf_skill` de OpenKore,
  igual que ya hace con `useSelf_item`.
- **Reposo:** sentarse también por SP.
- **Aceptación:** A/B de 30 min con el mismo campo y bot. Las muertes de monstruo y la experiencia por hora
  deben subir, sin más muertes del bot ni bucles sin SP.

### P2 — Kafra: punto de guardado, almacén y transporte

- **Guardado:** fijar el punto de guardado en la ciudad del campo actual. Reduce el tiempo de vuelta tras
  morir.
- **Almacén:** guardar el botín valioso (cartas, equipo con ranuras, minerales) en lugar de venderlo al NPC.
  Es la base de E4 y del comercio.
- **Transporte:** teletransporte de pago cuando el planner elige un campo lejano y el precio está por debajo
  de un umbral (hoy `warp_fee_max: 0`).
- **Implementación:** reglas nuevas de política más la tabla de Kafra desde `npc/pre-re/kafras`. OpenKore ya
  trae `storageAuto` y `saveMap`.
- **Aceptación:** tras una muerte el bot reaparece en la ciudad elegida; los objetos marcados terminan en el
  almacén, conciliados con la base de datos.

### P3 — Más clases: Acolyte, Archer y Mage como primera clase

Es lo que más abre la comunidad: roles, apoyo y grupos distintos.
- **Diseño:** el NPC propio ya aprobado `config/npc/first-job-changer.txt` (Prontera 153,193) ofrece las seis
  clases a un Novice con nivel de oficio 10 y sin puntos de habilidad libres; no hace falta implementar las
  misiones originales. Lo que falta está en el supervisor (`first_job` elige hoy Swordman), las builds, el
  equipo y el perfil de cada clase. (Corregido el 2026-12-14 tras la revisión externa.)
- **Builds y gear:** cada clase necesita su build en `p5-builds.json` y su tabla de equipo.
- **Orden recomendado:**
  1. Acolyte, porque habilita P4 y es el rol que más cambia el grupo;
  2. Archer, por su daño a distancia y porque no necesita gemas;
  3. Mage, que pide gestión de SP y de distancia.
- **Aceptación:** cambio confirmado por el servidor (`job_changed`) y 30 min de caza estable con la clase nueva.

### P4 — Roles en grupo: apoyo y caza conjunta

- **Diseño:** un Acolyte en grupo cura al miembro con HP < X % dentro de su alcance (`partySkill` de OpenKore
  con Heal) y renueva Blessing e Increase AGI. Los demás siguen al líder dentro de un radio, con
  `follow` + `attackAuto` acotados, en lugar de cazar cada uno por su lado.
- **R4 en lugar de un coordinador:** el plan compartido decide el campo; el reparto de experiencia (≤ 15
  niveles) se tiene en cuenta al proponer.
- **Aceptación:** en 30 min, ≥ N curaciones a compañeros, 0 muertes evitables (HP bajo con un curandero cerca)
  y experiencia por hora del grupo ≥ suma en solitario.

### P5 — Mazmorras y progresión por zonas

- **Diseño:** ampliar las opciones del planner de campo a mapas de mazmorra con las mismas validaciones
  (viabilidad, peligro, invocadores, MVP evitados), más una restricción: solo en grupo o por encima de un
  nivel o equipo mínimo.
- **Ruta de referencia por nivel:** para el registro de progreso, nunca como obligación.
- **Aceptación:** sesión en mazmorra sin bucles de muerte; la experiencia por hora supera a la del mejor campo
  del mismo nivel.

### P6 — Botín valioso, cartas y refinado (E4)

- **Diseño:**
  - **Valor del botín:** desde `mob_db` y precios NPC, separando lo que se vende de lo que se guarda.
  - **Inserción de cartas:** determinista, en la ranura del equipo de la build y solo si mejora contra los
    monstruos del campo.
  - **Refinado:** solo hasta el nivel seguro (+4 a +7 según el nivel de arma; sin riesgo de rotura), con
    mineral comprado.
  - **Registro:** las cartas encontradas se anotan como logro y se anuncian en el chat de grupo (credibilidad).
- **Aceptación:** refinado y carta confirmados en la base de datos; 0 piezas perdidas.

### P7 — Mercado entre bots: precios por escasez y Vending

- **Diseño:** sobre E5. Cada bot publica en una tabla compartida de solo lectura lo que le sobra y lo que
  necesita. El precio sale de la escasez observada, acotada entre la venta y la compra NPC. Un Merchant
  (requiere P3) abre un puesto (`MC_VENDING`) en Prontera con su excedente.
- **Chat:** el LLM solo redacta el anuncio; el precio y la conciliación son deterministas.
- **Aceptación:** ventas conciliadas, 0 tratos ambiguos y precio dentro de la banda.

### P8 — Segunda clase, gremio y misiones de colección (largo plazo)

- **Segunda clase:** igual que P3, con misiones más largas (a veces con pruebas de combate o de conocimiento).
- **Gremio:** el líder lo crea cuando hay ≥ 3 bots, con chat de gremio y sin War of Emperium.
- **Misiones de colección:** dan experiencia por objetos que ya se cazan.

## 6. Qué no hacer

- Sin @comandos, premios, spawns ni tasas cambiadas. Progresión al ritmo 1× del servidor.
- El LLM no decide combate ni precios: solo campo (con opciones validadas), conversación y redacción.
- War of Emperium, PvP y MVP quedan fuera hasta que haya ≥ 5 bots con segunda clase.

## 7. Siguiente paso propuesto

**Sustituido el 2026-12-14** por el plan adoptado tras la revisión externa
([EXTERNAL_REVIEW-2026-12-14](EXTERNAL_REVIEW-2026-12-14.md)):
1. validar y medir;
2. habilidades en combate (P1);
3. Acolyte y Archer con el Job Changer existente (P3) y el generador de personajes;
4. flota de 5 bots;
5. cooperación (P4).

La Kafra (P2) pasa detrás de la cooperación.
