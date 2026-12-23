# Mejora R3 — Conversar por chat de grupo (diseño de una página)

Estado: **hecho 2026-12-13** (aprobado ese día: plantillas por hechos; aceptación completa). Resultado abajo. Base: R3 cerrado
([evidencia](evidence/R3-two-agents.md)), E5 mínimo ([E5](E5_DESIGN.md)).

## Problema medido

En la hora de S6, Tarin y Nilo estuvieron en grupo pero hubo 0 conversaciones. Se cruzaron 12 veces a 10–16
casillas y el chat público solo llega a unas 9. Además, hoy una conversación solo se abre con el saludo al verse
(una vez cada 30 min), así que estando en grupo no tienen motivo para hablar.

## Propuesta mínima

1. **Canal.** Una línea libre de un compañero de grupo por chat de grupo abre o continúa una conversación, igual
   que hoy el chat público. Las líneas fijas de comercio (petición, regalo y venta) se interpretan antes y nunca
   cuentan como conversación. La respuesta sale por el mismo canal, sin límite de distancia.
2. **Quién abre y cuándo: plantillas por hechos propios, sin LLM.** Al ocurrir un hecho propio, el bot dice una
   línea fija por chat de grupo:
   - subida de nivel base: «Base level 19 now.»
   - al revivir tras morir: «Back on my feet.» (el evento de muerte no trae el monstruo)
   - vuelta tras reabastecerse: «Back from town, restocked.»
   - si el grupo pasa 30 min sin conversar, el líder pregunta «How is the hunt going?».

   Como máximo una línea de apertura por bot cada 15 min.
3. **Respuestas con Gemma, como en S3.** El otro bot responde con un borrador del modelo, con estos límites:
   - una conversación tiene como mucho 6 líneas;
   - se cierra tras 90 s sin línea nueva y no se reabre en 5 min;
   - máximo 30 mensajes/h por bot;
   - nada mientras el bot está muerto o por debajo de media vida; la línea espera hasta 60 s.

   Si un borrador coincide con una línea fija de comercio, se descarta.
4. **Aislamiento sin cambios.** Cada bot usa solo sus propios eventos y su propia memoria. El observador
   (Visitor) y los humanos se ignoraban en esta fase; ya no: `agent/people.py` (2026-12-23).

## Aceptación (fijada antes de la prueba)

Prueba `r3_pair.py --goal party --hold-seconds 1800`. Se empieza en el punto de encuentro para formar grupo y
después se caza 30 min en todo el mapa. Los criterios se miden sobre esos 30 min: `hold` y `party_chat` del
informe, con la distancia tomada de las posiciones de ambos bots.

| Criterio | Umbral |
|---|---|
| Conversación sin cercanía | ≥ 1 conversación de ≥ 4 líneas por chat de grupo, con los bots a > 9 casillas en algún momento de ella |
| Frecuencia en 30 min | ≥ 2 conversaciones; ≤ 30 mensajes/h por bot; ninguna de más de 6 líneas |
| Caza sin perjuicio | kills/h ≥ 70 % del ritmo en solitario de cada bot; 0 desconexiones |
| Comercio intacto | 0 líneas libres tomadas como petición, regalo o venta; 0 tratos sin conciliar |
| Aislamiento | 0 líneas dirigidas a Visitor o a humanos |

## Fuera de alcance

Temas elegidos por el LLM, más de dos bots y chat de gremio.

## Resultado (2026-12-13) — ✅

Informe `runtime/shared/r3-party-20261213-202105.json`: el grupo seguía formado de la prueba anterior; después,
30 min (1802 s) cazando en todo prt_fild08, sin ajustes de prueba.

| Criterio | Umbral | Medido |
|---|---|---|
| Conversación sin cercanía | ≥ 1 de ≥ 4 líneas con > 9 casillas | 2 de 6 líneas; distancia máx. 138 y 111 casillas |
| Frecuencia | ≥ 2; ≤ 30 mensajes/h; ≤ 6 líneas | 2 por chat de grupo; Tarin 12/h, Nilo 14/h; máx. 6 |
| Caza | ≥ 70 % del ritmo en solitario; 0 desconexiones | Tarin 360/h (118 %), Nilo 326/h (79 %); 0 muertes, 0 desconexiones |
| Comercio intacto | 0 líneas libres como trato; 0 sin conciliar | 0 y 0 (no hubo peticiones en esta media hora) |
| Aislamiento | 0 líneas a Visitor o humanos | 0 |

Aperturas reales: Tarin «Back from town, restocked.» tras reabastecerse, y Nilo «Base level 19 now.». Cada
conversación cerró con despedida en la línea 6. La subida de Tarin a nivel 18 no se anunció porque cayó dentro de
los 15 min de espera entre aperturas, como está previsto.

Observaciones, sin cambios:
- Nilo saludó en público («Hi Tarin!») al reconectar. La respuesta de Tarin falló 6 veces con «peer not in view»
  porque la conversación pública seguía en público aunque ambos estuvieran en grupo. **Corregido después (mismo
  día):** si una respuesta pública falla porque el compañero está lejos y es miembro del grupo conectado, esa
  conversación pasa al chat de grupo. Cubierto por tests; aún no observado en vivo.
- En la segunda charla hablan de «explorar una zona nueva»; nada lo convierte en acción, es solo conversación.
- Primer intento inválido por error de lanzamiento (`--max-seconds 600` cortaba la caza a los 9,5 min). Corregido
  en `r3_pair.py`: los supervisores viven lo que dura el objetivo más la caza.
