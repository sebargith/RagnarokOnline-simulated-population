# Estado actual

Solo hechos verificados; la bitácora anterior está en [archive/STATE_LOG-2026-10-12.md](archive/STATE_LOG-2026-10-12.md).

## Etapa 1 en curso · código sin ejecutar

El usuario aprobó el [roadmap de cinco etapas](ROADMAP.md) y reservó el hardware. Solo se revisaron fuentes y
diferencias de Git. Las cifras de pruebas de las secciones posteriores corresponden a versiones anteriores.

- [Seguimiento](../bridge/r1/r1_follow.pl) y [observador](../bridge/r1/r1_observer.pl) incluyen nuevas señales
  de ruta, posición y espera. La pérdida de posiciones al renovar el grupo sigue siendo una hipótesis.
  Recuperación prevista a los 30 s y abandono a los 60 s. Un reencuentro solo no demuestra avance del seguidor.
- [Supervisor](../scripts/run_r1.py) y [perfil](../scripts/build_r1_profile.py) separan destinos viables en solitario
  del apoyo de aliados visibles a 14 casillas o menos. Revisar el evento de recarga y sus reglas de combate.
  La restricción de nuevos ataques no interrumpe una pelea iniciada.
- [Personas](../agent/people.py) y [conversaciones](../agent/social.py) separan canal e interlocutor. Queda por
  comprobar un susurro con respuesta demorada, otra línea pública y un cambio de grupo. Los eventos locales
  de entrada siguen conteniendo texto privado. Mantenerlos fuera de Git.
- [Informe](../agent/session_review.py) individual y de [flota](../scripts/fleet.py) con paradas de más de 90 s,
  distancia al guía y repeticiones. La opción de lectura `review` admite el informe original y busca los eventos
  individuales del mismo intervalo. Las posiciones antiguas eran destinos y requieren interpretación.

**Siguiente acción cuando el hardware esté libre.** Actualizar las pruebas antiguas que usan `R1Follow::far`,
`TEAM_HOLD_S`, `party_here` para el combate o confirmaciones de recarga sin reglas. Revisar las regresiones
de seguimiento, apoyo, privacidad e informes. Contrastar `fleet-20261223-154429.json` con los eventos de Bram y Nilo. Después, si procede,
observar 20 min con separación provocada y comparar `moc_fild01` y `prt_fild08`. Dejar inconcluso un caso ausente.
No activar las peticiones de Traveler hasta revisar esos resultados.

### Ocho bloques adelantados · sin validación de ejecución

En `codex/single-agent-plan`, desde `4cf194e` hasta `344a5dd`. Se revisaron fuentes y diferencias de Git,
incluida la revisión cruzada de tres subagentes. Sin pruebas, repeticiones, consultas web ni cambios en el servidor.

- Al próximo arranque, [memoria](../agent/memories.py) exige observaciones para contar experiencias y el
  [panel](../scripts/r1_panel.py) filtra susurros y compara sesiones del mismo archivo. Los vínculos antiguos
  se conservan. Verificar los eventos de muerte, proximidad y el aislamiento de mensajes demorados.
- [Flota](../scripts/fleet.py) permite optar por conciliar tratos y continuar tras cambiar de clase. Un fallo
  después del envío final bloquea el siguiente trato aunque los saldos parezcan intactos. Revisar los casos
  de paquetes tardíos, recarga fallida, inventario incompleto y reinicio tras el diálogo. Sela tiene configurado
  `novice-swordman`. Falta comprobar su estado real antes de autorizar una promoción.
- [Configuración](../config/community.json) con todo apagado. [Favores](../agent/favors.py) incluye peticiones
  locales, invitaciones y citas privadas. [Life](../agent/life.py) explica la actividad y propone exploración
  o compras en solitario. [Conocimiento](../agent/knowledge.py) solo propone comprobaciones para el informe.
- Los [horarios de ejemplo](../config/schedules.json) filtran cinco personajes al arrancar. Las clases
  [Thief y Merchant](../agent/expansion.py) están fuera del catálogo activo. Falta integrar perfiles y
  equipo, medir la carga y observar la progresión. Los límites de seis y ocho no son mediciones de capacidad.

## Metas personales y planificación local

[Life](../agent/life.py) conserva en el life.json individual la meta, los rasgos y las últimas ocho transiciones.
El novato persigue Job 10. Después puede buscar nivel base hasta 99 o equipo según su carácter. El ahorro incluye
la reserva de consumibles. La adquisición requiere observar el objeto y una sustitución se registra aparte.
El plan de compra efectivo sigue bajo las reglas de tienda y equipo existentes. La sociabilidad influye al aceptar
descansos junto con el vínculo personal. El chat recibe la intención del propio personaje.

[FieldChoice](../scripts/run_r1.py) registra la intención y el temperamento en las decisiones de campo. Se mantienen
la validación, el plan de grupo y la estancia mínima. Al cambiar, la elección local usa campos a ≥95 % de la mejor
puntuación. Considera EXP de oficio, cercanía a suministros, peligro, muertes propias o EXP base según el objetivo
y el temperamento. Al subir de nivel, un explorador con meta de nivel base y al menos 20 minutos de experiencia
en el campo puede probar otro desconocido de peligro estimado igual o menor. Si faltan alternativas al 95 %,
admite la mejor desde el 80 %. Este umbral es provisional.

```powershell
& ../.venv/Scripts/python.exe -B scripts/simulate_life.py --scenario goals --bots 100 --hours 4
```

Semilla 1, grupos de cuatro, 720 000 decisiones de Life. El escenario proporciona progreso de oficio y Zeny,
una tienda ficticia y mejoras alternativas. Hubo 100 metas de oficio, 164 de nivel y 29 de equipo cumplidas,
con 31 sustituciones aparte. La elección de mapas se probó por separado con perfiles del repositorio e historiales
sintéticos. Pasaron 229 pruebas seleccionadas. Pendiente comprobar en vivo la intención de un novato y la decisión
de un explorador al subir de nivel tras la estancia mínima sin acuerdo de grupo. Revisar field-decisions.jsonl y
contrastar con las muestras del cliente antes de dar por confirmado un desplazamiento.

## Simulación acelerada de vida cotidiana

Desde `m4-continuous` en PowerShell, con el entorno local del proyecto:

```powershell
& ../.venv/Scripts/python.exe -B scripts/simulate_life.py --bots 100 --hours 4 --scenario lost-end
```

[Simulador](../scripts/simulate_life.py) con el controlador [Life](../agent/life.py) real, reloj virtual, decisiones cada 2 s
y muestras cada 10 s. Cambiar `--scenario` entre `normal`, `human` (persona en el grupo), `busy` (primer intento de salir
rechazado) y `lost-end` (se pierde el primer fin de pausa). `--seed` determina los nombres y rasgos, `--party-size` define
grupos independientes de 1 a 10, `--details` añade resultados por personaje y los primeros 100 eventos. Salidas 0 OK,
1 fallo, 2 parámetros inválidos, 3 cobertura insuficiente del rechazo o la recuperación.

Los viajes de 60 s, el progreso de un nivel por hora en campo y la entrega de mensajes de grupo son sintéticos.
Se ejecuta un grupo a la vez, sin clientes, servidor, LLM ni datos reales. No mide capacidad concurrente, combate ni rutas.
En la versión inicial, con semilla 1 y grupos de 4, cada escenario de 100 personajes × 4 h ejecutó 720 000 evaluaciones. En `normal` hubo
205 ausencias y con persona ninguna. Los 100 rechazados volvieron a intentarlo y llegaron. Tras perder el fin de pausa,
100/100 salieron del estado local al superar 45 min desde la salida. Antes de la corrección se atascaron 4/4 en el caso mínimo
ensayado. 109 pruebas seleccionadas OK. Falta comprobar la recuperación en vivo.

## Personajes

| | Tarin | Nilo |
|---|---|---|
| Cuenta / perfil | 2000030 · `runtime/r1/` · puerto 8772 | 2000031 · `runtime/r1-nilo/` · puerto 8773 |
| Último estado observado | Swordman Base 14 / Job 4, 990 Zeny, `prt_in` (2026-11-03) | Swordman Base 15 / Job 8, 1 695 Zeny, `moc_fild01` (2026-12-12) |
| Equipo | inicial | Blade, Guard, Adventurer's Suit, Sandals |
| Cliente | detenido | detenido |

Sela (R5, 2026-12-13): cuenta `r5novice` 2000032, char 150008, `runtime/r1-sela/`, puerto 8774; novata creada solo con
INSERT (Knife, Cotton Shirt, guardado en Prontera, ajuste declarado). Tras R5: Novice Base 9, cliente detenido.

Personajes de prueba (2026-12-22): Lia, Acolyte 25/20, `runtime/r1-lia/`, puerto 8775; Bram, Archer 25/20,
`runtime/r1-bram/`, puerto 8776. Tarin está en 20/13, Nilo en 21/14 y Sela en Novice 11/8 (2026-12-14).

Tarin y Nilo cambiaron de clase con `first_job` (`completed/job_changed`, confirmado por el servidor).

## Qué corre y cómo

- **Camino principal (R1/R2):** OpenKore `--ai=auto` con un perfil generado desde `config/r1-policy*.json`; un supervisor
  `scripts/run_r1.py` por personaje. Comandos en el [README](../README.md#camino-principal-r1). Diseño en [ARCHITECTURE](ARCHITECTURE.md).
- **Modelos:** planner Groq `gpt-oss-120b` con respaldo Gemma 4 12B local; solo elige campo entre opciones validadas.
- **Panel:** `tools/r1-panel.cmd [nilo|tarin]`, ventana propia que solo lee: selector de bots, estadísticas de la
  sesión y botón «Ver en el juego» (mapa real con el bot, su ruta, monstruos, jugadores y NPC; plugin `r1_live`).
  `Traveler`, en la misma cuenta, es el personaje visible del usuario para tratar con los bots (2026-12-23).
  Botón «Juego real»: el observador `Visitor` en el cliente gráfico sigue al bot elegido (NPC
  `r1-observer`, `@hide` + `@follow`); el inicio de sesión gráfico lo hace el usuario.
  Ruta de la sesión (mapas en orden con tiempo, kills y actividad) y cuota compartida del modelo
  (tokens del día y pausa por 429). Cifras del panel verificadas contra la base de datos el 2026-12-12.
- **Servicios:** rAthena y MariaDB arrancados el 2026-12-12 con `scripts/m1.py start` de la **raíz**
  (el `m1.py` de este checkout busca `vendor/` aquí; ver auditoría O1). Verificar antes de usar.
- **Retirado** (lote D, 2026-12-12): el Python de P2/P5, demos M1–M4 y P4 se borró (en Git hasta bba4b7b; ver
  [ARCHITECTURE](ARCHITECTURE.md#código-retirado-lote-d-2026-12-12)). `m1_bridge` sigue, solo para pasos irreversibles.

## Resultados verificados (resumen)

- **R1/R2:** 316 kills/h y 0 intervenciones en 1 h (Tarin); Nilo 1,9 h sin intervenciones ni muertes. [R1](evidence/R1-openkore-auto.md), [R2](evidence/R2-native-main-path.md).
- **E1–E3:** compra y equipo desde tiendas NPC; A/B Knife → Blade: +22 % kills y +35 % EXP por hora de caza. [Evidencia](evidence/E1-E3-gear.md).
- **Auditoría 2026-12:** lotes A (corrección), B (puente Perl) y C (rendimiento) aplicados. [Informe](research/AUDIT-2026-12.md).
- **Prueba en vivo tras A+B (Nilo, 6 min):** viaje a `moc_fild01`, 5 kills, 0 muertes, 0 eventos inesperados; cliente 100 MiB, 7 % de un núcleo.
- **Suite:** 293 OK (1 omitido) en ~25 s el 2026-12-14 (`python -m unittest discover -s tests`); `RA_SLOW=1` añade la regeneración de zonas a pie.

## Riesgos abiertos

- No demostrado en vivo: tanda ≥ 4 h (aparcada por el usuario), una muerte nueva con reaparición, `r1_flee` sin Fly Wing,
  y desde el lote B la ruta de equipo (`equip_requested`). La recarga sí se vio en vivo (2026-12-12, `reloaded ok`).
- Vista «en el juego» probada en vivo con Nilo (4 min, `time_budget`, 0 muertes, cliente ~10 % de un núcleo y 100 MiB).
  Un primer intento tumbó el cliente por un fallo del propio `r1_live` (corregido, con test de regresión).
- Tras el lote D (2026-12-12): Nilo 85 s en `prt_fild09`, 3 kills, 0 muertes, `time_budget`. Antes, el map-server
  estuvo desconectado del char-server (login sin entrada al mapa); se reconectó solo, sin reinicio forzado.
- Cuota de Groq: ~1 k tokens por decisión de campo; con 5 agentes se pasa del límite diario (auditoría, sección 6).
- Tests de tiempo intermitentes en P3/P5 (reloj de 15,6 ms en Windows); el código R1 no depende de ellos.
- Límites compartidos: GPU ≤ 14 336 MiB (ComfyUI usa la misma), RAM libre ≥ 0,5 GiB por decisión del usuario.
- WIP ajeno preservado: raíz (`codex/web-search`), `m3-worktree`, `m4-field`. No mezclar ni limpiar sin OK.

## Antecedentes de cooperación

R3 hecho ([evidencia](evidence/R3-two-agents.md)): Tarin y Nilo se ven, conversan con Gemma (≤ 6 turnos), forman
grupo y se regalan excedente por una necesidad pedida, conciliado con el servidor; pruebas rápidas con
`scripts/r3_pair.py`. S6 (1 h) cerrado por decisión del usuario sin conversaciones ni tratos en la hora. E5 mínimo hecho
([E5](E5_DESIGN.md)): venta de 3 Red Herb por 42 z conciliada en objetos y Zeny. Chat de grupo
hecho ([R3_PARTY_CHAT](R3_PARTY_CHAT.md)): 2 conversaciones en 30 min a > 100 casillas. R4 hecho
([R4](R4_SHARED_PLANS.md)): acuerdo de campo por chat de grupo, ejecutado y mantenido; ambos bots quedan en
prt_fild06. R5 hecho ([R5](R5_THREE_AGENTS.md)): trío en un grupo, 6 conversaciones de grupo por turnos, 0 intrusiones,
1 respuesta por petición, 0 desconexiones. El orden actual figura en el [roadmap](ROADMAP.md). Lote G espera OK.
