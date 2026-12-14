# R4 — Planes compartidos: lo acordado se hace (diseño de una página)

Estado: **hecho 2026-12-13** (aprobado ese día: diseño completo; prueba con ajuste declarado). Resultado abajo. Base: R3, E5 y chat de grupo hechos
([R3_PARTY_CHAT](R3_PARTY_CHAT.md)).

## Problema

Los bots conversan, forman grupo y comercian, pero lo que dicen no cambia lo que hacen. En la prueba del chat de
grupo hablaron de «explorar una zona nueva» y siguieron donde estaban. Además, cada bot elige campo por su cuenta:
sus elecciones se registran en `field.json` y las toma el planner al subir de nivel o al morir. Con eso, dos
compañeros de grupo pueden acabar en mapas distintos.

## Propuesta mínima: un acuerdo de campo por chat de grupo

1. **Quién propone y cuándo.** Un bot propone cuando su propia decisión de campo lo lleva a otro mapa y tiene un
   compañero de grupo conectado. Esa decisión es la de siempre: planner o respaldo determinista, validada por
   código. La propuesta es una línea fija por chat de grupo: «I'm moving to prt_fild06. Hunt there with me?».
   Como máximo, una propuesta por bot cada 30 min.
2. **Cómo decide el otro, sin LLM.** Acepta solo si ese mapa está entre **sus propias** opciones validadas, con su
   nivel, sus muertes recientes y su equipo, y si está en condiciones: vivo y sin un trato pendiente. Acepta con
   «Sure, see you at prt_fild06.» y rechaza con «I'll stay where I am for now.». Nunca acepta un campo que su
   propio código considere inseguro.
3. **Lo acordado se ejecuta.** El que acepta registra en su `field.json` una decisión `party_plan` con el motivo
   «agreed with Tarin». Después se usa el punto único de recarga de siempre: se regenera el perfil y `r1_reload`
   aplica el nuevo `lockMap`. OpenKore viaja y caza como siempre.
4. **El acuerdo se mantiene.** Mientras dura, las decisiones propias por subida de nivel conservan el campo
   acordado si sigue siendo válido para ese bot. El acuerdo termina si:
   - el bot muere en ese mapa (queda marcado como peligroso);
   - alguno deja el grupo;
   - el compañero pasa 10 min desconectado.

   Al terminar, cada bot vuelve a decidir solo.
5. **Conversación aparte.** Las líneas del acuerdo son fijas y no cuentan como conversación. Ningún texto del
   modelo cambia el campo: solo cuentan esas líneas fijas.

## Aceptación (fijada antes de la prueba)

Prueba `r3_pair.py --goal plan --hold-seconds 1800`: formar grupo en el punto de encuentro y después aplicar los
campos propios, sin punto de encuentro. **Ajuste declarado:** como subir de nivel puede tardar más de 20 min, la
fixture hace que el líder proponga un campo concreto al empezar. El campo es `prt_fild06`, el primero de Tarin y
el segundo de Nilo en sus opciones validadas. La validación, el viaje y la caza son reales.

| Criterio | Umbral |
|---|---|
| Acuerdo | propuesta y aceptación por chat de grupo; el otro registra `party_plan` en su `field.json` |
| Ejecución | ambos con `lockMap` = campo acordado (recarga correcta) y ambos en ese mapa ≤ 10 min tras el acuerdo |
| Juntos | ≥ 80 % de los 30 min siguientes los dos en el mismo mapa |
| Caza segura | ≤ 1 muerte por bot; 0 desconexiones; ≥ 150 kills/h cada uno en el campo nuevo |
| Rechazo | un campo fuera de las opciones propias se rechaza (test unitario, no en vivo) |

## Fuera de alcance

Planes con LLM (rutas, horarios, objetivos), quedar en un punto concreto, más de dos bots y planes de comercio.

## Resultado (2026-12-13) — ✅

Informe `runtime/shared/r3-plan-20261213-211839.json`, con la fixture `{"Nilo": {"propose": "prt_fild06"}}` declarada.
Después del acuerdo, 30 min (1802 s) sin punto de encuentro.

| Criterio | Umbral | Medido |
|---|---|---|
| Acuerdo | propuesta y aceptación; `party_plan` en el otro | Nilo propone; Tarin acepta en 1,2 s; `field.json` de Tarin: `party_plan`, «agreed with Nilo» |
| Ejecución | `lockMap` = campo; llegada ≤ 10 min | ambos recargan con `prt_fild06`; llegan a los 75 y 76 s |
| Juntos | ≥ 80 % en el mismo mapa | 91 % (360 pares de muestras); 80 % los dos en prt_fild06; el resto, viajes a Prontera a comprar |
| Caza segura | ≤ 1 muerte; 0 desconexiones; ≥ 150 kills/h | 0 muertes, 0 desconexiones; Tarin 458/h, Nilo 448/h |
| Rechazo | test unitario | `test_field_outside_own_options_is_refused` |

También se vio en vivo:
- **El acuerdo se mantiene.** Tarin subió a 19 y Nilo a 20. Las dos decisiones por subida de nivel conservaron
  prt_fild06 como `party_plan`, con el motivo «kept the field agreed with the party».
- **Conversación sin cercanía.** Hubo 4 conversaciones por chat de grupo (6, 5, 6 y 6 líneas; a 146, 21, 180 y
  75 casillas como máximo) y 24 mensajes/h por bot.
- **Paso de público a grupo.** Tras cruzarse, un saludo público siguió por chat de grupo cuando las respuestas
  fallaron por distancia (arreglo `e085e28`, ahora observado en vivo).

Observación: Gemma repite tema entre conversaciones («secretos escondidos» en 3 de 4) y habla de explorar sin que
eso cambie nada. Lo único que mueve a los bots son las líneas fijas del acuerdo.

Estado que queda: el `field.json` de los dos bots dice prt_fild06, por decisión `party_plan` y por la subida de
nivel que la mantuvo.
