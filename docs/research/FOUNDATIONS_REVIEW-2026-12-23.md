# Revisión de los cimientos — 2026-12-23

Pregunta del usuario: ¿son las bases actuales las más aptas para un servidor cuyos jugadores artificiales se sientan lo más
parecido posible a personas? Investigación web y medición propia. **Orden aprobado el 2026-12-23; paso 1 hecho (§11); paso 2 hecho (§12).**

## 1. Conclusión

Los cimientos técnicos son buenos y se mantienen. Falta una capa entera: **los bots saben jugar, pero no viven.** Hoy solo
cazan, venden y reaccionan. No tienen ganas, cansancio, metas propias ni ratos muertos. La recomendación es construir esa
capa antes que los recuerdos, porque los recuerdos necesitan una vida de la que hablar.

## 2. Lo que medimos en nuestros bots

18,7 h de registros de los cinco bots (`runtime/*/observer/events.jsonl`):

| Señal | Nuestros bots |
|---|---|
| Tiempo sentado | 0–7 % según el bot, solo para recuperarse |
| Pausas de pie de ≥ 10 s | 28 en total |
| Tiempo en ciudades | 7,3 %, casi todo viajes de venta |
| Emoticonos, salas de chat, puestos de venta | 0: el código no los usa, aunque OpenKore los trae |
| Frases | 278, media de 6,9 palabras; la más repetida, «Could you spare 3 Red Herb?» (25 veces) |

Son sobre todo sesiones de prueba, no juego libre, así que sirven de orientación. Aun así, la falta de emoticonos, salas
y puestos es de diseño.

## 3. Pieza por pieza

| Cimiento | Veredicto | Por qué |
|---|---|---|
| rAthena pre-Renewal | **Mantener** | Reglas, economía y herramientas sociales reales (sentarse, puestos, salas, emoticonos, gremios) |
| OpenKore como cuerpo | **Mantener** para los personajes principales | Juegan con las mismas reglas que una persona. Proyecto muy activo: ~34 commits entre el 3 y el 22 de diciembre [1]. RustKore, la alternativa directa, aún no es usable [2] |
| Decisiones por código y modelo solo para hablar | **Mantener** | Coincide con lo que funciona fuera (sección 4) |
| Un proceso completo por bot | **Mantener hasta ~30** | ~135 MB por bot. No sirve para llenar ciudades |
| Gemma 4 12B local | **Mantener** | Sigue entre lo recomendado para 16 GB [3]. El problema no es el modelo, sino cuándo y cuánto se habla |
| Aislamiento entre bots | **Mantener** | Que cada uno sepa solo lo que ha vivido es una ventaja; openkore-ai-v3 comparte el aprendizaje entre todos [4] |
| Motivación y vida cotidiana | **Falta** | Es el hueco principal |
| Memoria de lo vivido | **Falta en parte** | Hay lecciones y relaciones, no episodios |
| Multitud de fondo | **Falta** | Cuatro bots son un grupo, no un servidor |
| Medir si parecen reales | **Falta** | Comprobamos que funcionan, no si convencen |

## 4. Qué enseña lo de fuera

**Erenshor (MMO simulado para un jugador).** Es el producto más parecido a la meta. No usa modelos: textos escritos a mano,
máquinas de estados y personalidades basadas en gente real, con variables ocultas como la codicia o la demora al curar [5][6].
Advertencia importante: al añadir ausencias o negarse a curar, los probadores lo tomaron por errores, y los horarios
aleatorios los frustraron. Un defecto humano solo funciona si **se entiende**: «afk 5 min, cena» sí; quedarse quieto, no.

**mod-playerbots (WoW).** Reparte a los bots entre actividades con pesos: misiones, pasear, cazar, acampar, descansar [7].
mod-cortex le añade percepción limitada y memoria por bot, sin modelo; su autor declara 1,8× niveles ganados y 14 % menos
muertes en su propio servidor [8].

**GARP (2026).** Personajes generativos en tiempo real con un modelo local de 3B: seis necesidades que crecen con el tiempo,
personalidad que cambia parámetros además del texto, emociones y relaciones. Supera 25 de 27 pruebas de registro, pero
**no midió la credibilidad con personas** y hace más de 100 llamadas por personaje y día simulado [9]. Tomamos la idea de las
necesidades, no el gasto.

**Conversación.**
- En un experimento con 130 personas, los personajes con modelo no mejoraron la experiencia de forma significativa
  (p = 0,195) y cansaron más; el estudio usó un solo modelo y un prototipo propio [10].
- En partidas de Mafia por chat, las personas escribían 4 palabras por mensaje y un modelo de 8B, 10,7. Los más habladores eran
  los más expulsados. Decidir **cuándo** hablar por separado de **qué** decir hizo que solo el 14,9 % descubriera al
  modelo de 70B; con el de 8B, el 59,6 % [11].
- Los modelos tienden a intervenir demasiado pronto en un chat de grupo [12].

**Memoria.** Una revisión de 42 trabajos señala la memoria entre sesiones como el problema sin resolver más importante, y no
encuentra una forma común de medir la credibilidad [13].

**Imperfección.** En el BotPrize, los dos bots tomados por humanos más del 50 % de las veces limitaban su puntería y guardaban
rencor; uno usaba grabaciones de personas [14]. Los humanos de verdad solo llegaron al 41 %.

**Vida social real.** En WoW, los personajes pasaban agrupados un 30–40 % del tiempo: la mayoría juega «sola, pero acompañada»,
con los demás como público y ambiente [15]. En Ragnarok, pasar el rato en Prontera era un pasatiempo en sí mismo [16].
Consecuencia: **no todos los bots deben ir siempre en grupo**, y la gente de fondo cuenta.

**Ritmo de los comandos.** Un estudio con 206 h de tráfico de Ragnarok distinguía a Kore de las personas por la regularidad de
milisegundos [17]. No se ve en pantalla, así que no merece trabajo: aquí no hay que burlar un detector, hay que convencer
a quien mira.

## 5. Population Engine: la multitud barata

Crea jugadores falsos dentro del servidor: caminan, luchan, se sientan, charlan y abren puestos. Versión de ragnarokoffline [18]:

| | Bot actual | Jugador de fondo |
|---|---|---|
| Memoria | ~135 MB | 0,3–0,4 MB (su medición) |
| Progreso, memoria e historia propios | sí | no; los de ambiente no se guardan |
| Uso | reparto principal | gente en ciudades y mapas |

Sin comprobar: que funcione con nuestra versión de cliente (20130807), que OpenKore los vea bien y su coste con un jugador
conectado. Modifica el servidor, así que solo se probaría en una **copia separada**.

## 6. Arquitectura propuesta: tres capas

1. **Reparto principal (5–30 bots):** OpenKore más una **capa de vida**, y Gemma solo cuando alguien lee.
2. **Multitud:** Population Engine, si la prueba sale bien.
3. **Mundo:** horarios, mercado y sucesos que afectan a ambos.

**La capa de vida**, sin modelo:
- **Necesidades** que crecen: cansancio, dinero, compañía, aburrimiento y curiosidad.
- **Metas propias** a varios días: «quiero esa espada», «llegar al 30», «ver Payon».
- **Actividades** entre las que elegir: cazar solo o en grupo, sentarse a charlar, mirar puestos, vender, explorar, ausentarse
  avisando.
- **Personalidad** que cambia el peso de cada cosa, no solo las frases.
- **Memoria:** lo vivido alimenta opiniones («odio los Peco Peco», «Lia siempre me cura») y conversación.

## 7. Orden recomendado

| Paso | Qué se notaría | Cómo se comprueba |
|---|---|---|
| 1. Vida cotidiana | Van a Prontera, se sientan, usan emoticonos, dicen por qué paran y vuelven con una meta | Reparto del tiempo por bot distinto entre ellos; el usuario mira 10 min y anota qué delata al bot |
| 2. Recuerdos y opiniones | Mencionan lo que pasaron juntos y eso cambia con quién van | Ninguna mención falsa ni repetida en una muestra revisada |
| 3. Chat más humano | Menos frases, más cortas, a veces silencio | Media cercana a 4 palabras y menos peticiones repetidas |
| 4. Prueba de la multitud | Prontera con gente | Copia separada: compatibilidad, memoria y estabilidad |
| 5. Población con horarios | Caras que vuelven, novatos, gente que se va | Por escalones, midiendo la máquina |

Esto cambia la recomendación del 2026-12-22, que ponía primero los recuerdos. Con la vida actual, casi todos serían de combate.

**Medir la credibilidad desde el paso 1.** La referencia más útil sería una sesión real del propio usuario jugando, solo si él
quiere: cuánto para, cuánto pasa en la ciudad y cuánto escribe.

## 8. Qué no hacer

- Dar un modelo a cada bot para pensar: caro, lento y sin mejora demostrada.
- Cambiar OpenKore por un cliente propio: meses de trabajo para volver al mismo punto.
- Adoptar openkore-ai-v3 entero: no publica resultados que lo respalden y comparte el aprendizaje entre bots.
- Aprendizaje por refuerzo: optimiza rendimiento, no humanidad.
- Imitar defectos que parezcan fallos, sobre todo cuando el usuario juega en el grupo.

## 9. Evolución y riesgos

- **OpenKore:** muy vivo, pero casi todos los commits recientes son de una persona. Nuestra copia es del 20 de octubre.
- **Population Engine:** joven y movido por pocas personas. Debe quedar como pieza opcional que se pueda apagar.
- **Modelos locales:** ya hay sistemas completos con 3B. Mantener el modelo como pieza cambiable permite aprovecharlo.
- **Riesgo de la capa de vida:** que parezca aleatoria. Cada parada debe tener un motivo que se pueda ver o preguntar.

## 10. Límites de esta revisión

- Leídos en su texto, al menos en las partes citadas: [9], [10], [11], [12], [15] y [17].
- Solo por resumen de página o de buscador: el resto. Las cifras de los proyectos ([8], [18]) son de sus autores.
- Los estudios de chat son de otros géneros; no hay ninguno sobre bots sociales en un MMO con jugadores reales.
- No se instaló ni ejecutó nada.

## Fuentes

1. OpenKore, commits — <https://github.com/OpenKore/openkore/commits/master>
2. RustKore — <https://github.com/RustKore/RustKore>
3. Modelos por memoria, dic. 2026 — <https://locul.ai/blog/best-local-llm>
4. openkore-ai-v3 — <https://github.com/iskandarsulaili/openkore-ai-v3>
5. Erenshor, SimPlayers — <https://gamerant.com/erenshor-simplayers-mmorpg/>
6. Erenshor, entrevista — <https://gamemakerblog.com/2026/07/01/erenshor-how-to-make-an-mmo-an-offline-experience/>
7. mod-playerbots, configuración — <https://github.com/mod-playerbots/mod-playerbots/blob/master/conf/playerbots.conf.dist>
8. mod-cortex — <https://github.com/italicninja/mod-cortex>
9. GARP — <https://arxiv.org/pdf/2611.11064>
10. The Double-Edged Sword of Open-Ended Interaction — <https://arxiv.org/pdf/2604.10107>
11. Time to Talk (Mafia) — <https://arxiv.org/pdf/2506.05309>
12. When Should AI Chime In? — <https://arxiv.org/pdf/2610.25896>
13. LLM-based NPCs: A Systematic Mapping Study — <https://arxiv.org/html/2611.05427>
14. BotPrize 2012 — <https://singularityhub.com/2012/10/08/turing-test-prize-has-two-winners/>
15. Alone Together? — <http://www.nickyee.com/pubs/Ducheneaut,%20Yee,%20Nickell,%20Moore%20-%20Alone%20Together%20(2006).pdf>
16. PinoyGaming sobre Ragnarok — <https://www.pinoygaming.net/why-ragnarok-online-refuses-to-die-and-why-players-still-keep-coming-back/>
17. Identifying MMORPG Bots — <https://link.springer.com/content/pdf/10.1155/2009/797159.pdf>
18. Population Engine en ragnarokoffline — <https://github.com/Flux159/ragnarokoffline.app/tree/main/third-party/population-engine>

## 11. Paso 1: vida cotidiana (2026-12-23)

**Qué hace.** Sin modelo. El carácter sale del nombre y no cambia.

| Pieza | Regla |
|---|---|
| Cansancio | Se llena tras 30–70 min de juego. Entonces se sienta en Prontera 4–9 min, solo o invitando |
| Compañía | Se llena en 35–90 min. Siempre invita |
| Invitación | Los demás se unen si ya están algo cansados (35 %) o solos (50 %); si no, a veces contestan. Caduca a los 45 s |
| Ausencia | «afk 3 min», cada 50–120 min, sentado donde está. Desde el aviso ni habla ni contesta |
| Meta | Un nivel, o la mejora de tienda más barata que aún no puede pagar. Si está al 85 % aguanta algo más antes de parar |
| Charla | Sentados cuentan su meta, un susto o lo que han matado, y contesta alguien que esté al lado |
| Emoticonos | Al subir de nivel, recibir un golpe fuerte, sentarse o cumplir la meta |

Frenos: ninguna pausa propia con una persona en el grupo, con poca vida, en un trato, de compras o en los 12 min siguientes a
otra. Si lo atacan, se levanta y sigue.

**Probado en vivo** con cuatro bots y las necesidades aceleradas 20 veces (tres tandas, 0 muertes): invitan, se unen, se sientan
juntos, charlan y vuelven al campo. Ejemplo: «Bram, Base 23, that is the plan.» — «Not far now.».

**Sin probar en vivo:** el silencio desde el aviso de «afk» (corregido tras la última tanda, solo prueba automática); una sesión larga a ritmo normal, que es la que dirá si el reparto del tiempo parece humano; un ataque real estando
sentado; una meta cumplida; el freno con una persona conectada en el grupo.

**Límites conocidos.** Tras avisar pueden tardar hasta medio minuto en irse, porque terminan la pelea. No pasean ni miran puestos.
Las frases son una lista corta: se notarán repetidas hasta el paso 3.

## 12. Paso 2: recuerdos y opiniones (2026-12-23)

**Probado en vivo** con cuatro bots (dos tandas de unos 5 min, necesidades aceleradas, 0 muertes). Los recuerdos contados eran
ciertos según los registros:
- Tarin a Lia: «Lia, you saved me yesterday in moc_fild02, thank you!»
- Bram a Tarin: «Tarin, you died yesterday in moc_fild02. Watch out next time.» — «Don't remind me.»

**Corregido por lo visto:** Lia no contestaba por la espera de 5 min entre charlas (sentados es 1 min); el guía llamaba a quien ya
estaba en su campo o cuando él mismo iba a descansar; quien se une tarde a un descanso lo dice de otra forma; sentados ya no se
desean «good hunting». Estos arreglos, salvo la respuesta estando sentados, solo tienen prueba automática.

**Sin ver en vivo:** opiniones sobre monstruos o lugares y su respuesta, el saludo de amigo, y si a la larga se repiten.

- **Momentos** (`agent/memories.py`), solo de sucesos propios: me curaron con menos de media vida, me dieron algo, morí y quién
  estaba al lado, cayó un compañero, subí de nivel acompañado, me negaron algo.
- **Lazo** con cada compañero, de −1 a 1. Se apaga en semanas. Lo mismo pesa distinto según el carácter (agradecido, rencoroso,
  cálido). Las ventas no cuentan.
- **Lugares y monstruos:** muertes, presas y sustos propios.
- **Qué cambia:** sentados, cuentan un momento por descanso al de al lado, preferido el más amigo. Cada momento se cuenta una vez
  por oyente; una opinión puede repetirse a los 7 días. Quien contesta sobre un lugar o monstruo lo hace desde su propia
  experiencia. Un amigo convence antes para descansar y recibe otro saludo. El modelo de chat recibe la opinión y los momentos.
- **Pasado real:** la primera vez se reconstruye del registro del propio bot. En un ensayo sin conectar bots, Tarin recordó la cura
  de Lia en moc_fild02 y sus dos muertes allí.

**Límites.** Frases fijas en dos tonos. Bram y Lia casi no tienen pasado. Los registros incluyen tandas de prueba. El campo de caza
aún no depende de la opinión sobre el lugar.

## 13. Paso 3, primera parte: hablar con personas (2026-12-23)

**Origen de la regla retirada.** «Los humanos se ignoran» era el alcance de la fase R3 (2026-12-13) y quedó como prohibición. El
usuario no la pidió.

**Qué hace `agent/people.py`.** Contestan por el canal usado (público, grupo o susurro), en el idioma de la persona, con el modelo local y
hechos, planes, opiniones y recuerdos propios. Responde uno solo: el nombrado, el que ya hablaba con ella o uno por sorteo; si calla
15 s, sigue otro. A un saludo general contestan dos. Sin modelo hay una respuesta corta. Saludan a quien llega, agradecen una cura, la
recuerdan como a cualquier compañero, aceptan su invitación a grupo si están libres, y el líder la invita si lo pide.

**Otras reglas retiradas:** ignorar a Visitor; tope de 6 líneas por charla y 30 por hora con personas; invitar solo a 9 casillas;
no descansar nunca con una persona en el grupo (ahora aguantan más e invitan siempre).

**Probado en vivo** con un personaje que hacía de persona (respuesta habitual en 5–8 s; la primera, hasta 17 s, mientras carga el modelo):
- «¿has muerto alguna vez en moc_fild02?» — «si, mori dos veces alli» (cierto).
- «Tarin que opinas de Lia?» — «me cae bien, es buena companera».
- «donde queda la mejor tienda de cartas raras?» — «no tengo ni idea de donde esta».
- «me invitas al grupo?» — invitación, entrada y bienvenida de los demás.

**Corregido después, solo con prueba automática:** tres daban la bienvenida con casi la misma frase.

**Límites.** No hacen lo que se les pide (seguirte, curarte, ir a un sitio); solo invitar al grupo. Un intercambio iniciado por una
persona se rechaza solo a los 10 s. Los acentos se quitan. No se ha probado con el cliente gráfico del usuario.
