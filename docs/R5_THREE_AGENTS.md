# R5 — Escala a tres agentes (diseño de una página)

Estado: **hecho** (2026-12-13; diseño y pruebas aprobados por el usuario). Base: R3, E5, chat de grupo y R4 hechos.

## Qué cambia con tres

- **Un personaje nuevo.** Hay que crear cuenta y personaje en el servidor local. Nilo se creó como novato «como lo
  hace el servidor» (solo INSERT, objetos iniciales), pero salió de la zona de entrenamiento con el código del
  tutorial P5, hoy retirado. El generador de perfiles conoce Novice y Swordman, y `run_r1` ya sabe hacer el
  cambio de oficio a Job 10.
- **El chat de grupo deja de ser de dos.** Todos oyen todas las líneas. Con las reglas actuales, la respuesta de
  B a A haría que C respondiera a B (cascada), y una petición de comercio recibiría dos ofertas.

## Propuesta mínima

1. **Personaje.** Novato nuevo, **Sela**: cuenta `r5novice`, contraseña generada en `runtime/secrets` (nunca se
   muestra), puerto 8774, directorio `runtime/r1-sela`. Se crea como el servidor: stats 1, 48 puntos, Knife y
   Cotton Shirt. **Ajuste declarado:** empieza con punto de guardado en Prontera en vez de la zona de
   entrenamiento, para no rehacer el tutorial retirado. Sin objetos, Zeny ni experiencia extra. Luego hace lo
   mismo que los otros: caza de novato, Job 10, Swordman en el Job Changer y planner de campo.
2. **Turnos en el chat de grupo, deterministas y sin LLM.** Cada bot calcula el mismo estado a partir de las
   mismas líneas que oye:
   - **Una conversación de grupo a la vez.** Quien abre (plantilla o línea libre sin conversación abierta) habla
     con su **compañero de turno**: el siguiente miembro conectado por orden de nombre, de forma cíclica. Solo esos
     dos hablan hasta cerrarla (6 líneas o 90 s). El tercero no responde y puede abrir después.
   - **Comercio.** Solo el compañero de turno de quien pide contesta a una petición; si rechaza, el que pide puede
     volver a pedir más tarde. Nunca hay dos tratos a la vez por la misma petición.
   - **Planes (R4).** Cada miembro responde por sí mismo y valida con sus propias opciones. Quien no puede
     (p. ej. el novato) se queda.
3. **Grupo de tres.** El líder (el nombre que va primero, Nilo) invita a cada compañero conocido que tenga cerca.
   Los demás solo aceptan el grupo del líder.
4. **Herramientas.**
   - `r3_pair.py` pasa a admitir N bots (`--bots tarin,nilo,sela`).
   - Las métricas por pareja y el vigilante de bots parados cubren a los tres.
   - El panel ya lista los personajes de `CHARACTERS`.

## Aceptación (fijada antes de las pruebas)

| Paso | Prueba | Umbral |
|---|---|---|
| 1. Sela solo | `run_r1 watch` 30 min | 0 intervenciones, 0 bucles de muerte; ≥ 1 nivel base; recursos dentro de límites |
| 2. Trío | `r3_pair --bots tarin,nilo,sela --goal party --hold-seconds 1800` | los tres en el grupo; ≥ 2 conversaciones de grupo; 0 líneas de un tercero dentro de una conversación abierta; ≤ 30 mensajes/h por bot; 0 tratos duplicados o sin conciliar; 0 desconexiones; GPU ≤ 14 336 MiB; RAM libre ≥ 0,5 GiB |

## Fuera de alcance

Otras clases (Mage, Archer…, que el generador no conoce aún), cinco bots, gremios y el tutorial de la zona de
entrenamiento.

## Resultado (2026-12-13)

**Paso 1, Sela sola: PASA.** Campaña de 30 min con parada `time_budget`. 0 intervenciones, 0 muertes,
0 desconexiones. Nivel base 1→7 y de oficio 1→6; 101 muertes de monstruo (202/h). RAM libre mínima 10 GiB,
GPU máxima 11 655 MiB. Hallazgo: el 20 % del tiempo fue viaje, porque el planner cambió de campo en cada subida
de nivel (05→06→08→01→06→05).

**Paso 2, trío: PASA.** Informe `runtime/shared/r3-party-20261213-224451.json`, con las métricas de
conversación recalculadas tras corregir la segmentación (abajo).

| Criterio | Resultado |
|---|---|
| Los tres en el grupo | sí, en 128 s; Nilo crea el grupo e invita, Tarin y Sela aceptan |
| ≥ 2 conversaciones de grupo | 6, de 3 a 6 líneas, con todas las parejas (Sela–Tarin, Nilo–Sela, Nilo–Tarin) |
| 0 líneas de un tercero dentro de una conversación abierta | `floor_violations` 0 |
| ≤ 30 mensajes/h por bot | Tarin 28, Nilo 12, Sela 30 (en el límite) |
| 0 tratos duplicados o sin conciliar | 1 petición, 1 respuesta (`answers_per_request` [1]); el regalo falló sin mover nada (ver hallazgos) |
| 0 desconexiones | 0 en los tres |
| GPU ≤ 14 336 MiB; RAM libre ≥ 0,5 GiB | GPU máx. 11 872 MiB; RAM libre mín. 6,97 GiB |

Además: muertes de monstruo/h en la fase de caza (Tarin 396, 1,30× su marca en solitario; Nilo 288, 0,70×;
Sela 208), 1 muerte (Sela, en el nivel 9 con el Knife inicial; vuelve al campo en 33 s), y los tres salen del
grupo al terminar. No quedan archivos de encuentro ni procesos de cliente.

### Hallazgos y correcciones

- **Confusión de nombres en el chat público.** Tarin saludó en público «Hello Nilo…» y Sela, que estaba cerca, lo
  tomó como dirigido a ella; Gemma contestó «did you call me Nilo?». Corregido: una línea pública que empieza
  nombrando a otro bot (`_addressed` sobre todos los bots conocidos) no abre ni continúa conversación con quien
  la dice.
- **Regalo rechazado antes de empezar, marcado `ambiguous`.** Tarin aceptó dar 3 Red Herb a Sela, pero `r1_act`
  rechazó la entrega antes de enviar ninguna petición («peer too far»). Como no había recuentos, el libro de
  Tarin la marcó `ambiguous`, lo que bloquea todo trato nuevo. Corregido: un `act_failed` sin `before` (rechazo
  previo al inicio), salvo un error de envío, queda `not_applied`. La fila de esta prueba se cerró como
  `resolved` con nota.
- **Métrica de conversación.** Dos conversaciones seguidas de parejas distintas (Nilo–Sela y, 19 s después,
  Tarin–Nilo) se contaban como una de 12 líneas y marcaban `conversation_loop`. Ahora `conversation_runs` corta
  también cuando entra un tercer hablante; el turno reproducido (`floor_violations`) ya lo medía bien.
- **Estancia mínima en campo (hecha tras R5, sin verificar en vivo).** El cambio de campo en cada subida de nivel
  hacía viajar mucho a un novato. Ahora, si el bot sube de nivel antes de 20 min (`MIN_STAY_S`) de haber llegado
  a un campo que sigue siendo una opción validada (no peligrosa), se queda sin consultar al planner; la decisión
  queda como `min_stay` y `field.json` guarda la llegada en `since`. Una muerte, el arranque y un plan de grupo
  deciden como antes. Tests en `test_r1_runner`. La prueba en vivo de 30 min se cortó a los 90 s a petición del
  usuario, sin ninguna subida de nivel observada.

