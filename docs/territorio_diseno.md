# Simulador de uso del territorio — documento de diseño

Versión 0.1 · acordado en conversación. Todo número marcado con ⚙ es un parámetro inicial que se calibra después.

## 1. Qué es

Un segundo simulador dentro de la aplicación de orografía. Tomas un mapa ya generado (Mis mapas) y llenas un formulario. Al darle play, un territorio vacío se va poblando solo. Llegan colonos por una puerta al mundo exterior, tumban monte, siembran, crían ganado, cazan, pescan, minan, comercian, forman pueblos, sufren sequías, crecientes, incendios y derrumbes, y se van o se quedan.

**La pregunta que responde:** cómo el riesgo y el entorno moldean una economía rural.

**El jugador es espectador.** Solo puede avanzar o pausar el tiempo. Todo lo demás lo deciden las reglas.

### Principios

1. **Sin historia real.** El tiempo empieza en el año 0. No hay fechas, guerras ni personajes históricos. Los nombres de cultivos y especies sí son reales.
2. **Repetible.** Misma semilla y mismo formulario producen la misma historia.
3. **Real donde se puede contar, densidad donde son millones.** Son individuos reales las personas, los árboles de más de ⚙10 cm de tronco y los animales grandes. Son densidades por celda los arbustos, los pastos, los peces y la fauna pequeña.
4. **Un solo motor y varias vistas.** Las animaciones muestran lo que el motor decidió; nunca inventan.
5. **Abierto.** No hay final. El límite lo ponen la geografía y los recursos, no un tope de población.
6. **La época es un archivo.** Cultivos, precios, técnicas y modos de transporte viven en un archivo de parámetros. Así se puede cambiar la "piel" más adelante, por ejemplo a una versión contemporánea con seguros.

## 2. Tiempo

| Cosa | Valor |
|---|---|
| Paso del motor | 1 semana (52 por año) |
| Modo vivo | 1 día por minuto. El motor resuelve la semana y la vista reparte las tareas en sus 7 días. |
| Modo rápido | Tan rápido como dé el equipo. Meta: ≥ 1 año cada 5 s en 10 × 10 km. |
| Calendario | Año 0, semana 1. Dos temporadas de lluvia y dos secas al año, en régimen bimodal ⚙. |
| Fin | Ninguno. Se pausa, se guarda y se retoma. |

## 3. Espacio: qué toma del mapa

Del mapa de orografía salen, sin volver a simular:
- el relieve, la pendiente y la orientación;
- los ríos con su caudal, ancho y orden, y los lagos;
- la mancha de inundación por periodo de retorno y el HAND (altura sobre el cauce);
- la temperatura media (pisos térmicos) y la lluvia media con su reparto orográfico;
- la litología y el sedimento;
- el bioma y la vegetación inicial.

**Rejillas:**
- **Celda fina (10 m en el mapa de prueba):** árboles, uso del suelo, fertilidad, tocones, parcelas y huellas de amenazas.
- **Celda gruesa (⚙ 250 m):** se usa para decidir: aptitud, atractivo, mercados y costos de transporte. Es la suma de las finas.

**Qué cambia el simulador en el mapa:**
- el uso del suelo y la vegetación;
- el relieve, por deslizamientos;
- las construcciones;
- la red de caminos.

La hidrología no se recalcula. Si un derrumbe tapa un río, no se forma un lago (es una limitación conocida).

## 4. Entidades

### 4.1 Personas
- Tienen nombre, sexo, edad, salud (0–1), oficio, habilidad, hogar, padres e hijos, y estado: libre, preso o prófugo.
- Ciclo de vida:
  - nacen y crecen;
  - forman hogar al emparejarse, en edad adulta;
  - tienen hijos según el bienestar del hogar (pueden decidir no tenerlos);
  - enferman y mueren.
- Oficios:
  - agricultor;
  - jornalero;
  - ganadero;
  - arriero;
  - comerciante;
  - minero;
  - leñador o carbonero;
  - pescador o cazador;
  - maestro, médico o policía (cuando hay escuela, hospital o estación de policía).

### 4.2 Hogares (deciden la economía)
- Tienen miembros, dinero, despensa (bienes almacenados), parcelas, animales, vivienda y memoria de amenazas.
- Su riqueza inicial sale de una distribución desigual (log-normal con coeficiente de Gini ⚙ 0,5).
- Cada semana deciden:
  - qué trabajo hace cada miembro;
  - qué sembrar y cuándo;
  - si tumban monte nuevo;
  - qué compran y qué venden;
  - si contratan jornaleros;
  - si se mudan dentro del territorio o se van de él.
- Al morir el jefe de hogar, la tierra y el dinero se reparten entre los hijos, y las fincas se fragmentan con las generaciones.

### 4.3 Tierra
- Nadie es dueño de la tierra. Pasa a ser de quien la usa: tumbar o cercar crea la posesión.
- Tras ⚙ 3 años sin uso, la tierra vuelve a ser de nadie.
- Una parcela es un conjunto de celdas finas con un uso:
  - monte;
  - rastrojo;
  - cultivo (con su especie);
  - potrero;
  - mina;
  - solar (con casa);
  - camino.
- **Fertilidad** de 0 a 1:
  - parte de la litología, el sedimento, la pendiente y el bioma;
  - baja con cada cosecha;
  - sube con el descanso (barbecho), con el estiércol y con el fertilizante.
- **Erosión del suelo:** en ladera sin cobertura se pierde fertilidad, y con ella sube el riesgo de derrumbe.

### 4.4 Árboles (individuos)
- Cada celda fina tiene ⚙ hasta 16 cupos fijos, con posición, especie y tamaño derivados de la semilla.
- El estado de cada cupo es vivo, tocón o vacío, junto con su edad.
- **Tala:**
  - mata un árbol concreto y deja su tocón;
  - da madera o leña según la especie y el tamaño;
  - si va acompañada de quema, también hay riesgo de incendio.
- **Regeneración:** en tierra abandonada, primero rastrojo y luego bosque joven, con los cupos que se vuelven a llenar en décadas ⚙.
- Las especies salen de las 57 que ya existen por bioma. Las introducidas (cafeto, plátano, eucalipto, pino, teca y otras) solo aparecen cuando alguien las siembra.

### 4.5 Fauna
- **Animales grandes como individuos**, con posición, edad, sexo y hambre: danta, venado, chigüiro, jaguar, puma, oso de anteojos, babilla y otros del catálogo.
  - Nacen, comen, se reproducen, huyen de la gente y mueren.
  - La caza los mata uno por uno.
  - El jaguar y el puma atacan el ganado.
  - La pérdida de bosque reduce su hábitat.
- **Densidades por celda:** aves, ranas, reptiles pequeños y plagas de cultivos (como broca o gusano cogollero, por cultivo ⚙).
- **Peces, como densidad por tramo de río o lago:** bocachico, bagre, capitán y trucha. En los mapas con mar, también pargo y atún.
  - Se reproducen según el caudal y la temporada.
  - La pesca y la sedimentación los reducen.
  - En modo vivo se dibujan con animación.

### 4.6 Ganado y animales de granja
- Vacas (carne y leche), cerdos, gallinas y mulas.
- Las mulas son la carga del transporte: un arriero con su recua mueve las cosechas.

### 4.7 Lugares
- **Puerta:** la conexión con el mundo exterior, como una estación o una parada de mulas en el borde del mapa.
  - Hay al menos una. Los pobladores pueden abrir otra pagando un costo ⚙.
  - Por las puertas entran los colonos y los productos manufacturados, y salen las exportaciones.
- **Asentamientos.** La jerarquía sale sola por población:

  | Nivel | Población |
  |---|---|
  | Finca aislada | — |
  | Caserío | ⚙ 50 |
  | Vereda | ⚙ 150 |
  | Corregimiento | ⚙ 300 |
  | Pueblo | ⚙ 800 |
  | Cabecera municipal | 1.500 |

- **Nombres según el lugar.** Una regla combina un rasgo geográfico (río, loma, alto, vega, quebrada, ciénaga) con un adjetivo del entorno (frío, seco, claro, hondo) o la especie dominante. Ejemplos:
  - Aguas Frías;
  - Loma del Guayacán;
  - Puerto Bagre;
  - El Chigüiral;
  - Vega Honda.

  Si un nombre se repite, se distingue: Alto, Bajo, Nuevo.

### 4.8 Infraestructura
- **Caminos.** Pasan por varias categorías:
  - trocha;
  - camino de herradura;
  - camino carreteable;
  - carretera;
  - cable aéreo.

  El tren solo une dos puertas, con estaciones de acopio en el camino.
  - La comunidad abre una trocha cuando el tráfico lo justifica, y su trazado sale del trazador que ya existe.
  - El municipio la mejora con lo que recauda.
  - Un camino sin uso se deteriora y vuelve al monte.
  - Los puentes siguen las reglas actuales (colgante, arco o alcantarilla).
- **Edificios:**
  - vivienda: rancho, luego casa;
  - de producción: trapiche, beneficiadero o secadero, bodega o acopio, corral, establo, galpón, molino, horno de carbón, aserrío y bocamina;
  - de servicios: tienda, plaza de mercado, capilla, escuela, puesto de salud y luego hospital, inspección o estación de policía, cárcel y alcaldía.
- **La deforestación se ve:** potreros y cultivos con sus cercas, quemas y tocones.

### 4.9 Estado local (orgánico)
- **Aparición:** no existe al principio. El corregimiento aparece con ⚙ 300 habitantes. El municipio aparece cuando el pueblo mayor pasa de 1.500, y su cabecera es ese pueblo.
- **Recaudo:** el municipio recauda una tasa fija sobre las ventas y la tierra en uso ⚙. No hay política fiscal.
- **Gasto:** por prioridad, va a mejorar caminos, a la escuela, al puesto de salud, a la policía y a la alcaldía.
- **Efectos modestos:**
  - la escuela da más productividad a los jóvenes;
  - la salud baja la mortalidad;
  - la policía disuade el delito y aumenta las capturas.
- **Para el jugador** es simbólico: nombres, edificios y noticias.

## 5. Economía

### 5.1 Bienes (versión 1)

| Grupo | Bienes |
|---|---|
| Comida | maíz, fríjol, yuca, plátano, papa, arracacha, hortalizas, panela, carne, leche, huevos, pescado, carne de monte |
| Para vender afuera | café, cacao, tabaco, fique, caña (como panela), ganado en pie |
| Bosque | madera, leña, carbón vegetal |
| Minería | oro de aluvión, sal, carbón mineral, caliza (cal), piedra, arena |
| Importados (solo por la puerta) | telas, herramientas, maquinaria, fertilizante, semilla mejorada, sal refinada, medicinas, querosene |

Cada cultivo tiene en el archivo de época:
- rango de temperatura y de lluvia;
- pendiente máxima;
- meses de siembra y de cosecha;
- años hasta producir, en el caso de los perennes;
- rendimiento por hectárea;
- trabajo necesario;
- sensibilidad a la sequía, a la helada y a las plagas.

### 5.2 Mercados
- **Mercado local**, en cada pueblo con plaza.
  - Cada semana se cruzan la oferta y la demanda de comida y de bienes locales.
  - El precio se ajusta hacia el equilibrio, con inercia ⚙.
  - La economía es casi autosuficiente.
- **Mercado externo**, en la puerta.
  - Los precios de exportación e importación siguen una serie propia con tendencia, ciclos y choques (altos y bajos). El territorio es demasiado pequeño para moverlos.
  - Los precios en el territorio son el precio de la puerta menos o más el costo de transporte.
- **Costo de transporte:** distancia × pendiente × tipo de camino, con mula, a pie o en tren. Sin camino, se va a pie por el monte, que es carísimo.
- **Salario rural:** sale de la oferta y la demanda de jornaleros en cada zona.
- **Tecnología por adopción:** la maquinaria, el fertilizante y la semilla mejorada están disponibles en la puerta desde el principio. Solo los compra quien tiene dinero y acceso, y su uso se contagia entre vecinos.

### 5.3 Llegadas y salidas
- **Llegada base:** cada mes entra por las puertas un mínimo aleatorio de hogares ⚙.
- **Llegada adicional:** depende del bienestar del territorio, medido como ingreso esperado frente al de afuera, seguridad y desastres recientes.
- **Salida:** un hogar se va si su bienestar queda por debajo de un umbral durante ⚙ N meses, o si un desastre se lo lleva todo.

## 6. Clima

Del mapa salen la lluvia y la temperatura medias de cada celda. El simulador genera el tiempo semana a semana:
- **Temporadas:** un ciclo bimodal de lluvia, con dos temporadas lluviosas y dos secas.
- **Variabilidad entre años:** un índice que alterna fases húmedas y secas cada ⚙ 2 a 7 años, como El Niño y La Niña.
- **Lluvia semanal:** sorteada con su asimetría; unas pocas semanas traen tormentas.
- **Cambio climático:** escenario de +3 °C al año 100, siguiendo una trayectoria tipo IPCC.
  - La temperatura sube gradualmente y la cota de la helada sube con ella.
  - La lluvia anual cambia poco, pero los extremos se duplican: tormentas más fuertes y sequías más largas.
  - La tendencia se acota para que la vida siga siendo posible.

## 7. Amenazas

| Amenaza | Detonante | Huella | Daño | Cambia el relieve |
|---|---|---|---|---|
| Inundación | caudal de la semana sobre el periodo de retorno | mancha HAND del evento | cosechas, ganado, casas, puentes; muertos y heridos | no (deja sedimento en la fertilidad) |
| Sequía | lluvia acumulada bajo umbral | zona por zona | rendimiento, agua del ganado, peces | no |
| Deslizamiento | lluvia intensa × pendiente × falta de raíces × litología | masa que baja por la ladera | todo lo que encuentra; corta caminos | sí: baja arriba y deposita abajo |
| Incendio | semana seca + combustible + quemas | se propaga según viento y pendiente | bosque, cultivos, casas | no (deja cenizas que fertilizan) |
| Helada | noche fría en tierra alta | cotas altas | cultivos sensibles | no |
| Plaga | calor, humedad y monocultivo | por cultivo, se contagia entre vecinos | rendimiento | no |
| Epidemia (fiebres) | tierra caliente y húmeda, aguas quietas, gente nueva | por pueblo y vereda | enfermos y muertos; productividad | no |

- **Memoria del riesgo:** tras un desastre, los hogares evitan la zona golpeada. La memoria se borra con los años ⚙ y la zona se vuelve a ocupar.
- **Contabilidad de pérdidas:** cada evento suma muertos, heridos, familias afectadas, pérdidas por bien y pérdidas de infraestructura. Con eso se arman la pérdida anual promedio y la curva de excedencia.

## 8. Delito

- **Origen:** la desesperación y el hambre. La probabilidad sube con la pobreza, la desigualdad local y la falta de policía.
- **Tipos:** abigeato, robo y asesinato.
- **Desenlaces:**
  - linchamiento, que termina en muerte (más probable sin policía);
  - huida del criminal, que se va del territorio;
  - cárcel temporal (con policía), que le quita productividad al hogar.
- **En las noticias:** se reporta en tono sobrio, con los efectos en el hogar.

## 9. Interfaz

### 9.1 Pestaña "Poblamiento"
1. Elegir el mapa.
2. Llenar el formulario:
   - puerta inicial, marcada en el mapa;
   - colonos iniciales;
   - escenario de precios externos (estable o volátil);
   - intensidad del cambio climático;
   - semilla;
   - nombre de la partida.
3. Darle play.

### 9.2 Durante la partida
- **Controles:** avanzar, pausar, velocidad y modo vivo o rápido.
- **Mapa 2D en vivo:**
  - uso del suelo, bosque y caminos;
  - pueblos con nombre;
  - eventos que destellan donde ocurren.
- **3D al pausar**, o en modo vivo alrededor de la cámara: gente trabajando, animales, peces y recuas.
- **Fichas al hacer clic:**
  - de un pueblo: población, servicios, historia;
  - de una persona: vida, hogar, oficio;
  - de un hogar o una parcela;
  - de un área.
- **Noticias:** "Se funda Aguas Frías"; "La creciente del río Hondo deja 3 muertos y arrasa 40 ha de plátano en la Vega"; "Llega la escuela a Loma del Guayacán"; "Se desploma el precio del café".

### 9.3 Series de tiempo
Cada serie se puede ver y descargar en CSV, con un JSON de metadatos: identificador, nombre, unidad, definición, cómo se calcula, frecuencia, agregación y zona.

- **Clima:**
  - lluvia semanal y acumulada;
  - temperatura;
  - índice de sequía;
  - fase de años húmedos y secos;
  - tendencia de calentamiento;
  - número de tormentas.
- **Población:**
  - total y por pueblo;
  - pirámide de edades;
  - nacimientos y muertes por causa (enfermedad, desastre, violencia, vejez);
  - llegadas y salidas;
  - hogares;
  - tamaño medio del hogar.
- **Economía:**
  - producción por bien;
  - precios externos y locales por bien;
  - costo de transporte a la puerta;
  - salario rural;
  - ingreso por persona;
  - riqueza y su coeficiente de Gini;
  - desempleo;
  - exportaciones, importaciones y balanza;
  - adopción de tecnología;
  - recaudo y gasto municipal.
- **Territorio:**
  - área de bosque, rastrojo, potrero, cultivo por especie y minería;
  - árboles talados y regenerados;
  - fertilidad media;
  - suelo degradado;
  - kilómetros de camino por tipo.
- **Naturaleza:**
  - población por especie grande;
  - captura de caza y pesca;
  - densidad de peces;
  - presión de plagas;
  - ganado perdido por depredadores.
- **Riesgo:**
  - eventos por tipo;
  - muertos, heridos y afectados;
  - pérdidas por bien y en infraestructura;
  - pérdida anual promedio;
  - curva de excedencia;
  - exposición (personas y valor en zonas de amenaza).
- **Sociedad:**
  - delitos por tipo y sus desenlaces;
  - cobertura de escuela y salud;
  - mortalidad infantil.

### 9.4 Partidas
- Se pueden guardar varias partidas por mapa, en la carpeta `partidas/` dentro de la carpeta del mapa.
- Se toma una foto del estado cada ⚙ 10 años, para retomar desde ahí.

## 10. Arquitectura

- **Motor:** en Python con numpy y numba, en el servidor del 5050. Corre en un hilo por partida.
- **Estado:**
  - arreglos por celda (uso, fertilidad, cupos de árbol, dueño);
  - tablas por entidad (personas, hogares, animales, pueblos, caminos).
- **Paso semanal**, en este orden:
  1. clima;
  2. amenazas;
  3. naturaleza: árboles, fauna, peces y plagas;
  4. decisiones de los hogares;
  5. producción;
  6. mercados;
  7. demografía;
  8. delito;
  9. estado local;
  10. infraestructura;
  11. series y noticias.
- **Cliente:** pide cada pocos segundos un resumen (series, noticias y cambios del mapa). En pausa pide el detalle para el 3D.
- **Archivo de época:** `territorio_epoca.json`, con los bienes, cultivos, especies, precios base, umbrales y la tasa municipal.

## 11. Fases

| Fase | Contenido | Se ve que funciona si… |
|---|---|---|
| 1. Primer jugable | puerta, llegadas, personas y hogares, árboles reales y tala, siembra por piso térmico, mercado local y exportación, pueblos con nombre, series y noticias, 2D, modo rápido | la frontera avanza desde la puerta; café en tierra templada, papa en la fría, ganado en lo plano; los pueblos aparecen donde se cruzan caminos naturales |
| 2. Caminos, estado y amenazas | trochas y mejoras, municipio y recaudo, las siete amenazas, memoria del riesgo, delito, minería | un derrumbe aísla una vereda y su economía cae; la gente vuelve a la vega años después de la creciente |
| 3. Fauna real | animales grandes, caza, depredadores, peces, plagas | el jaguar se retira con el bosque; la pesca se agota río abajo de las minas |
| 4. 3D vivo | gente trabajando, recuas, animales y edificios en 3D; modo vivo a un día por minuto | se puede seguir a una persona durante su día |
| 5. Cambio de piel | otro archivo de época y módulo de seguros | — |

## 11b. Estado de la fase 1 (implementada)

- **Archivos:**
  - `app/territorio.py`: el motor, la clase `Partida` y el hilo `Corredor`.
  - `app/territorio_epoca.json`: la época.
  - `app/static/territorio.js` y `territorio.css`: la pestaña Poblamiento (antes «Territorio»; «Simulador» pasó a llamarse «Terreno»).
  - `servidor.py`: la API está bajo `/api/territorio/<mapa>/...`.
- **Partidas:** se guardan en `mis_mapas/<mapa>/partidas/<partida>/` como `partida.pkl` y `meta.json`. Se guardan al pausar y cada 2 minutos mientras corren.
- **Qué hay:**
  - puerta y llegadas según el bienestar y la frontera libre;
  - personas y hogares: parejas, nacimientos, muertes por causa, herencia, salida del territorio;
  - árboles reales en 8 cupos por celda, con especie y edad; la tala deja tocones y el monte se regenera;
  - lotes con roza, siembra, cosecha y descanso, y la tierra vuelve a ser de nadie a los 3 años;
  - doce cultivos y el potrero;
  - fertilidad que se agota y se recupera;
  - clima semanal con temporadas, fases secas y húmedas y un calentamiento de +3 °C;
  - mercados locales en las veredas y la puerta, con precios entre exportar e importar;
  - mercado de jornales;
  - arrieros que cobran el transporte;
  - adopción de semilla mejorada y fertilizante;
  - asentamientos con nombre según el lugar, con nivel y con mudanza de los sin tierra al casco;
  - 124 series descargables (CSV y metadatos en JSON);
  - noticias con filtros;
  - fichas de celda (con sus árboles), hogar, persona y pueblo.
- **Rendimiento:** de 3 a 7 s por año simulado en 10 × 10 km a 10 m, con hasta unas 1.700 personas.
- **Simplificaciones de esta fase:**
  - el transporte es a campo traviesa sobre la rejilla gruesa, sin caminos;
  - el clima es el mismo para todo el mapa, con la lluvia media de cada celda;
  - no hay amenazas, delito ni estado local (eso es la fase 2).
- **Lluvia orográfica:** desde esta fase el motor de terreno conserva la media que se pide; antes el término orográfico se sumaba y la media se multiplicaba. Los mapas viejos conservan su lluvia.

## 11c. Estado de la fase 2 (implementada)

- **Archivo:** `app/territorio2.py`. Es un mixin de `Partida`. Las partidas de la fase 1 se migran solas al abrirlas: se les agregan las capas y las series nuevas, en cero hacia atrás.
- **Caminos:**
  - **Tráfico:** cada mes, la carga de cada celda gruesa va a su mercado, y lo de exportar a la puerta, por la ruta más barata.
  - **Trochas y mejoras:** donde pasan más de 30 t/año, la comunidad abre una trocha. El municipio mejora los tramos con más tráfico: herradura desde 90 t/año, carreteable desde 350 y carretera desde 1.500, con costo por km.
  - **Costo de transporte:** baja con cada nivel (factores 1; 0,55; 0,35; 0,18; 0,10).
  - **Deterioro:** un camino sin uso durante 3 años baja de nivel.
  - **Puertas y tren:** se abre una segunda puerta para los pueblos lejanos. El tren une dos puertas cuando la carga pasa de 2.000 t/año durante dos años, y los pueblos cerca de la línea quedan como estaciones.
- **Estado local:**
  - **Nacimiento:** el municipio nace cuando el territorio pasa de 1.500 habitantes y ya hay un corregimiento. Su cabecera es el asentamiento mayor. Antes la regla era que el pueblo mayor pasara de 1.500, pero en 100 km² eso no ocurre: así es en los municipios rurales, donde casi toda la gente vive fuera del casco.
  - **Recaudo:** 3 % de las ventas más un predial por hectárea.
  - **Gasto:** funcionamiento, mantenimiento de caminos y obras por prioridad, en este orden: alcaldía, estación de policía y cárcel, escuelas en las veredas, puestos de salud e inspecciones en los corregimientos, hospital (con más de 3.000 habitantes) y caminos.
  - **Efectos de los servicios:**

    | Servicio | Efecto | Alcance |
    |---|---|---|
    | Escuela | +5 % de trabajo después de 8 años | 2,5 km |
    | Salud | mortalidad × 0,75, o × 0,6 con hospital | 3,5 km |
    | Policía | delito × 0,6 y captura | 3 km |
- **Amenazas:** cada semana se sortea una tormenta con su periodo de retorno, más frecuente en lluvias, en fase húmeda y con el calentamiento.

  | Amenaza | Qué la causa | Qué hace |
  |---|---|---|
  | Inundación | tormenta de T ≥ 2 años | la mancha de la creciente de diseño, escalada por log T |
  | Deslizamiento | la misma tormenta | se sueltan según pendiente, humedad (TWI), litología y raíces vivas; bajan por la máxima pendiente y cambian el relieve (arrancan arriba, depositan abajo) |
  | Incendio | quemas de roza en semanas secas, o un rayo | se propaga por autómata según combustible y pendiente |
  | Sequía | lluvia de 12 semanas menor a 0,42 de lo normal | — |
  | Helada | — | en celdas a menos de 10 °C |
  | Plaga | más probable con monocultivo | un nombre por cultivo |
  | Epidemia | — | fiebres en tierra caliente y húmeda; disentería, sarampión o tifo en otras partes |

  - **Daños:** cosechas, ganado, casas (destruidas o dañadas), muertos y heridos (sin trabajar unas semanas), caminos cortados.
  - **Memoria del riesgo:** hay una por amenaza en la rejilla gruesa, se borra un 12 % al año y aleja a los que llegan y las casas nuevas.
  - **Indicadores:** pérdida anual esperada, curva de excedencia empírica y los peores eventos (pestaña Riesgo).
- **Delito:**
  - **Causa:** la desesperación (bienestar bajo o hambre), en proporción a la desigualdad.
  - **Tipos:** robo, abigeato y asesinato.
  - **Desenlaces:** linchamiento (raro, sobre todo por asesinato y sin policía), huida, cárcel (si hay policía y cárcel) o impunidad.
- **Minería:**
  - **Yacimientos:** oro de aluvión en ríos de orden ≥ 3, carbón en roca blanda, caliza en roca dura, sal en hondonadas y arena de río.
  - **Descubrimiento:** se descubren cuando hay gente cerca. Un placer rico de oro trae más colonos durante un año.
  - **Mineros:** un hogar se vuelve minero si la mina paga más que el jornal, con un cupo de mineros por yacimiento.
  - **Ventas:** la sal sustituye importaciones y la arena se vende a las obras del municipio.

## 11d. Calibración, caminos trazados y fase 3 (fauna real)

- **Calibración** (40 años, varias semillas):
  - **Jornal:** oferta y demanda elásticas. Ya no se pega al tope ni al piso salvo en la bonanza inicial o con la frontera cerrada.
  - **Plagas:** menos frecuentes y no tocan todos los lotes.
  - **Derrumbes:** cuentan la reparación de caminos y la tierra trabajada que entierran.
  - **Delito:** casi siempre queda impune; la huida y el linchamiento son raros.
  - **Potreros:** no suben de ~35° de pendiente.
  - **Municipio:** el impuesto baja cuando la caja sobra, y el funcionamiento crece con la población.
  - **Jarillones:** el municipio los construye donde las crecientes golpearon muchas casas. Protegen hasta crecientes de unos 50 años; con una mayor, el agua pasa por encima.
  - **Reserva forestal:** con menos de un 25 % de monte, el municipio declara reserva las cabeceras y las laderas empinadas, y ahí ya no se puede tumbar.
  - **Rendimiento:** de 4 a 8 s por año con unas 2.000 a 2.500 personas.
- **Caminos trazados con el ruteo de vías:**
  - **Red de dos capas:** la economía usa la red de la rejilla gruesa, que es repetible. El dibujo usa el trazador de la pestaña Terreno.
  - **Cómo crece:** cada asentamiento con camino se une al asentamiento mayor y ya trazado más cercano que quede rumbo a la puerta, o a la puerta, así que la red crece como un árbol.
  - **Tipo de vía por nivel:** trocha como sendero, herradura, rural y secundaria.
  - **Si no hay trazado con su pendiente:** se usa la pendiente mínima que pide el relieve; como último recurso, el camino más corto.
  - **Cuándo se calcula:** un trabajador del servidor los traza uno a uno sin frenar la simulación (12 a 25 s cada uno).
  - **Noticias:** cada camino nuevo de herradura o mejor sale con su largo, sus puentes y sus túneles.
- **Pestañas:** «Simulador» pasó a «Terreno» y «Territorio» a «Poblamiento».
- **Fase 3, fauna real (`app/territorio3.py`):**
  - **Animales como individuos:** 8 especies con hábitat del catálogo de fauna, recortado por el monte y la presión de las casas.
  - **Movimiento:** semanal; en hábitat malo buscan el mejor monte cercano.
  - **Ciclo de vida:** se reproducen hasta la capacidad del hábitat y mueren por vejez o sin hábitat.
  - **Caza:** más con hambre.
  - **Conflictos:** el jaguar mata reses si le falta presa y el ganadero se venga; el oso se come el maíz.
  - **Peces:** biomasa por celda gruesa de río (bocachico, bagre, capitán y trucha según la temperatura). Crecen, se pescan y pierden capacidad con el lavado minero y la falta de monte.
  - **Bienes nuevos:** carne de monte y pescado.
  - **En la página:** los animales se ven como puntos al acercarse, las fichas muestran la fauna y los peces cerca, y hay un filtro «Naturaleza».
- **Resultado típico:** con la deforestación casi total de los valles, la fauna de tierra caliente se extingue localmente en 15 a 25 años. La reserva forestal protege las cabeceras, pero no los valles donde viven el chigüiro, la danta y el jaguar.

## 11e. Fase 4 (vista 3D de la partida)

- **Cómo se abre:** con el botón «Ver en 3D» en Poblamiento. Pausa la partida y abre el visor 3D de la pestaña Terreno con el estado de esa semana.
  - **Monte:** queda solo donde la partida tiene bosque, con densidad según sus árboles vivos.
  - **Fincas:** cada uso humano es un pseudo-bioma con sus plantas:
    - cafetal: cafetos con sombrío de plátano;
    - platanal;
    - cultivo limpio;
    - potrero con árboles sueltos;
    - cacaotal;
    - cañaduzal;
    - rastrojo;
    - solar.
  - **Suelo desnudo:** roza, derrumbes, minas, quemas y solares.
  - **Caminos:** los trazados entran como una red de vías, con calzada, taludes, puentes y túneles.
  - **Casas:** bahareque con techo de teja, o de paja en los ranchos de los más pobres.
- **La red del mapa:** queda guardada aparte y nunca se sobrescribe. Al volver a Poblamiento o abrir otro mapa se restaura.
- **Fauna de la partida en 3D:** los animales grandes del 3D son los de la partida, cada uno donde está, con las animaciones del visor; la fauna menor y las aves siguen siendo las del mapa.
- **Modo vivo** (botón «Modo vivo» abajo en la vista 3D de una partida; `app/static/vivo.js` y `agenda_vivo` en `territorio3.py`):
  - **El reloj:** un día de la partida dura un minuto. Mueve el sol, y al final de la semana el motor avanza una semana y llega la agenda nueva.
  - **La agenda:** el servidor arma la semana de cada persona a menos de ~1,2 km de la cámara, según el estado de la partida:
    - según el estado de cada lote: tumbar, sembrar, desyerbar, cosechar o arrear;
    - la mina, la arriería con la recua hasta el mercado, o el jornal en el lote de otro;
    - pescar o lavar en el río, y cazar;
    - la escuela o el juego de los niños;
    - la casa para los mayores y los heridos;
    - el mercado del domingo en la plaza.
  - **El horario:** salen al amanecer, trabajan con un descanso al mediodía, vuelven al atardecer y de noche están adentro.
  - **Las figuras:** son de barras, animadas al caminar y al trabajar, con sombrero (hombres), falda (mujeres), caña de pescar, hacha, mulas cargadas detrás del arriero, y reses pastando en los potreros.
  - **Cuántas se dibujan:** hasta 160 personas, las más cercanas a la cámara.
  - **El resumen:** abajo se ve qué está haciendo la gente de alrededor.
- **Modelos de casas y edificios** (`geometriaCasas` en `index.html`):
  - **Tres niveles según la riqueza del hogar y si vive en el pueblo:**
    - rancho de tabla o bahareque con techo de paja, a veces con ramada;
    - casa campesina con muros de colores, zócalo, puerta y ventanas pintadas, techo de teja o zinc, a veces con corredor de pilares y chimenea de fogón;
    - casa grande de dos pisos con balcón (en el pueblo) o en L.
  - **Edificios de cada pueblo alrededor de la plaza:**
    - capilla (vereda) o iglesia con torre y cruz (corregimiento en adelante);
    - escuela con bandera;
    - puesto de salud u hospital con cruz roja;
    - alcaldía de dos pisos con balcón y bandera;
    - policía o inspección;
    - cárcel de patio tapiado.

    Cada uno aparece cuando el municipio lo construye.
- **Modelos de personas** (`figura` en `vivo.js`):
  - **Rasgos fijos de cada persona:** estatura, contextura, piel, pelo, ropa y sombrero.
  - **Hombres:** sombrero aguadeño, sombrero de fieltro, gorra o nada.
  - **Mujeres:** falda larga o a media pierna, moño y pañoleta.
  - **Tierra fría (menos de 17 °C):** ruana los hombres y pañolón las mujeres.
  - **Accesorios:** carriel y machete al cinto.
  - **Mayores:** agachados, con pelo cano y a veces bastón.
  - **Lo que llevan según la tarea:** costal al cosechar, batea en la mina, hacha al tumbar, machete al desyerbar, caña al pescar, atado de ropa en la cabeza al lavar, canasto en el mercado, morral camino a la escuela.
  - **Mulas:** de tres pelajes.

## 11f. Pueblos en damero, fincas visibles, ganado y árboles introducidos

`app/territorio4.py` (mixin `Fase4`). Las partidas viejas migran solas al cargarse (`_migrar_fase4`).

**Plano urbano**
- Cada asentamiento tiene un plano fijo: manzanas de 56 m y calles de 9 m.
- La calle real es la vía de más nivel que pasa a menos de 80 m del centro; sin vía, las calles siguen las curvas de nivel.
- La plaza es la manzana junto a la calle real.
- Los lotes tienen 11 m de frente y miran a la calle.
- Las casas del casco (a 350 m o menos del centro) van al lote libre más cercano a la plaza, los hogares más viejos primero. El pueblo lotea las fincas de su borde: la celda pasa a `lote_de = -3`.
- Ningún lote queda a menos de 5 m de una vía ni a menos de 15 m del agua.
- Calles y plaza se reservan cada mes. Ahí no se abren fincas ni crece monte, y ninguna calle cruza el agua.
- Los edificios públicos tienen su lote alrededor de la plaza:
  - el templo enfrente, con atrio;
  - la alcaldía y la policía a los lados;
  - la escuela al otro lado de la calle real;
  - el puesto de salud y la cárcel cerca.
- La escuela de la agenda viva y el mercado del domingo (en la plaza) usan esos sitios.
- `PLAN_V` rehace los planos de versiones anteriores.
- Las casas del campo nunca quedan en la franja de una vía (medio ancho + 3 m); las que estaban ahí se corren.

**Árboles introducidos (árboles reales del motor)**
- Frutales en los solares: mango, naranjo, guayabo y aguacate; urapán y eucalipto en tierra fría.
- Cercas vivas en una hilera por lindero de potrero: matarratón en tierra caliente; urapán o eucalipto en la fría.
- Plantaciones de pino pátula y eucalipto en uno de cada cinco rastrojos con dueño de tierra fría.
- Se riegan solos los adultos de 6 años o más: eucalipto y pino por el viento, el guayabo también a los potreros, el mango y el urapán más despacio.
- Series nuevas: `arboles_introducidos`, `introducidos_sembrados` e `introducidos_invasores`.

**Vista 3D**
- En una partida el terreno siempre se pinta con los colores naturales del motor. Antes, en la vista orbital salía la imagen satelital del mapa original, y por eso no se veían las fincas.
- `/suelo3d` agrega dos texturas por celda (encabezado `X-Fincas`):
  - **C (lineal):** cultivo anual, cultivo perenne, potrero y calle/plaza.
  - **D (por celda):** huella del lote, cultivo, etapa del cultivo y orientación de los surcos.
- El sombreador `colorFincas` pinta:
  - tierra arada y surcos que verdean y maduran (el color depende del cultivo);
  - hileras de café, plátano, cacao, caña y fique;
  - potreros con tono por lote y los caminitos del ganado en la ladera;
  - el lindero con su cerca y la tierra pisada de las calles.
- Los surcos siguen las curvas de nivel en la ladera y se desvanecen con la distancia (sin moaré).
- Códigos de vegetación 48–57: potrero con árboles (caliente y frío), eucaliptal, pinar, solar con frutales (caliente y frío), rastrojo de guayabos y mangos, cerca viva (caliente y fría) y plaza. 255 = calle.
- Modelos nuevos: naranjo, aguacate, guayabo y matarratón.
- Casas del casco: en su lote, con fachada continua sobre el andén y alero; las de dos pisos llevan balcón corrido.
- Calles: cintas de tierra pisada, o empedrado desde corregimiento.
- Plaza: andén, senderos en diagonal, pila y bancas.
- Las plantas no nacen dentro de las casas.
- Ganado (`ganado_vista`): cada res está en un potrero de su dueño, en hato. Siempre se ve en la partida, no solo en el modo vivo:
  - pelajes de cebú (con giba), BON, normando y negro, y algunos terneros;
  - la mayoría pasta y algunas se echan; de noche casi todas están echadas.
- Corrección: las barras de los animales tomaban el ancho de la dirección en que miran. Las reses y las mulas salían como palitos; ahora tienen volumen.

**Capturas:** 42–46.

**Pendientes**
- La calle real no siempre coincide con la vía cuando esta llega curva al centro.
- Los linderos son escalonados (celdas de 10 m).
- Algunos pueblos quedan partidos por un río sin puente urbano.

## 11g. Pueblos más densos, cultivos en 3D, cercas y linderos suaves

**Casco**
- Lotes de 8 m de frente y casco de hasta 420 m.
- Las manzanas se llenan una por una desde la plaza.
- Dos lotes pueden caer en la misma celda de 10 m. Antes eso dejaba huecos entre las casas.
- Los hogares sin tierra se mudan al pueblo más a menudo.
- `PLAN_V = 5`.

**Calles y puentes**
- Las calles cruzan las quebradas con un puentecito: tablero recto entre las orillas, a 1,6 m sobre el agua, con baranda y balaustres.
- Una calle no atraviesa un lago: se descarta si más del 40 % de su trazo es agua.
- Las calles llevan árboles en el andén cada 12 m, a lado y lado, con una especie por calle según el clima:
  - almendro, mango u ocobo en tierra caliente;
  - ocobo, guayacán o jacaranda en tierra templada;
  - urapán, jacaranda o aliso en tierra fría.

**Linderos suaves**
- Cada lote se contornea (marching squares con `contourpy`) y se suaviza con dos pasadas de Chaikin.
- Para el parche cercano, el suelo se dibuja a 1/4 de celda (`texturas_fincas_finas` con PIL; encabezado `X-Fincas-Sub`).
- Las matas de los cultivos solo nacen dentro del lindero suavizado (`cultivoFinoEn`).

**Cercas (`/api/territorio/<mid>/<pid>/cercas`)**
- Polilíneas suavizadas, una por lindero.
- Alambre de púas alrededor de los potreros: estacones cada 2,5 m y tres hilos.
- Seto podado bajo entre cultivos.
- Se dibujan a menos de unos 450 m de la cámara.

**Cultivos en 3D**
- Códigos 58–68: maíz (y maíz tierno, 66), fríjol en tutor, yuca, papa en flor, arracacha, hortalizas, tabaco, fique, caña y cacao con sombrío. Café y plátano ya existían.
- Recién sembrado o arado, el lote queda en tierra sola.

**Árboles**
- Eucaliptales y pinares con unos 9–10 árboles por 100 m² (plantación de 3 × 3 m).
- El motor llena los ocho cupos de las plantaciones.
- El eucalipto se riega más (invasividad de 0,06 por año).
- Los árboles de las cercas vivas son menos y más bajitos, con arbustos.

**Capturas:** 47–51.

## 11h. Plan híbrido, manzanas flexibles, patios con animales y canalización

Decisiones de Juan (2026-12-01): plan híbrido, manzanas flexibles, centros de manzana con animales que cuentan en la economía, y canalización del río con efecto en el riesgo.

**Cómo crece un pueblo (`_hacer_plan`, `PLAN_V = 10`)**
1. **Damero fundacional.** Dos anillos de manzanas alrededor de la plaza y, en terreno plano (pendiente < 12 %), un ensanche de hasta cuatro anillos.
   - Las manzanas son flexibles: cada columna y cada fila mide entre 44 y 72 m. La plaza y su fila miden 56 m.
   - En la ladera el damero no sigue.
2. **Calle real.** Hileras de lotes a lado y lado de las vías que salen del pueblo, fuera del núcleo ("pueblo de calle").
3. **Barrios de ladera.** Si la pendiente mediana alrededor pasa del 10 %:
   - calles de 7 m sobre las curvas de nivel, cada ~46 m, en tramos de 40 m o más, fuera del damero, del agua y de las vías;
   - callejones de 4 m que bajan cada ~80 m hasta otra calle.

**Orden de ocupación**
- Primer anillo del damero, manzana por manzana.
- Luego, compitiendo por distancia: la calle real (+10 m), el segundo anillo (+60) y la ladera (+80).
- Por último el ensanche (+150).
- Se descartan los lotes sobre otra calle o a menos de 7 m de uno mejor.

**Lo que se ve**
- Calles del damero alrededor de las manzanas con casas; de la ladera, solo el tramo con casas, y los callejones que salen de él.
- El centro de una manzana con casas son los patios: las fincas que quedaban adentro se lotean.

**Patios**
- Cada lote tiene su fondo de patio (hasta 24 m en el damero, 18 en la calle real y 16 en la ladera). Se corta antes del agua, de otra calle o del borde.
- En 3D:
  - tapia de bahareque encalada con caballete de teja en el damero; cerca de guadua en la calle real y la ladera;
  - huerta, ropa tendida, corral con los cerdos, gallinas y a veces un perro;
  - un frutal según el clima.
- En el campo: gallinas alrededor de la casa y corral de cerdos.

**Gallinas y cerdos (economía)**
- `Hogar.gallinas`, `cerdos` y `cerdo_sem`; `_patio_semana` y `_pestes_patio`.
- **Gallinas:** cada una come 0,45 kg de maíz a la semana (o yuca o plátano, sin tocar los últimos 20 kg de maíz de la casa) y pone 0,24 kg de huevos. Sin comida rebuscan y ponen la mitad.
- **Cerdos:** cada uno come 2,5 kg a la semana y se engorda unas 26 semanas. Al matarlo da 70 kg de carne a la despensa; lo que sobra se vende en el mercado.
- **Con hambre:** se comen gallinas y se mata el cerdo antes.
- **Cada mes:**
  - nacen pollitos;
  - se compran pollas (0,4) y lechones (3,5);
  - en el campo, el zorro o la chucha se lleva alguna gallina.
- **Límites del patio:** en el pueblo, 12 gallinas y 2 cerdos; en el campo, 30 y 5.
- **Pestes por zona de mercado:**
  - de las gallinas, con probabilidad de 0,6 % al mes: mueren el 75 %;
  - porcina, con probabilidad de 0,3 % al mes: mueren todos los cerdos.
- **Series:** `gallinas`, `cerdos`, `prod_cerdo`, `aves_peste` y `canal_m`.

**Canalización (`_canalizar`, `efecto_canal`)**
- El municipio canaliza el río en el pueblo con más casas que aún no lo tiene, con al menos 25 casas, una vez al año como mucho.
- El tramo son las celdas de agua a menos de 330 m de la plaza y a menos de 70 m de una casa.
- Cuesta 6 $/m (unos 1.700–3.800).
- **Efecto en el riesgo:**
  - la zona protegida (hasta 110 m del canal, dentro del casco) recibe el 15 % de la profundidad de la creciente si el periodo de retorno es menor de 100 años, y la mitad si rebosa;
  - aguas abajo (hasta 2,5 km, en la zona inundable más baja que el canal) la creciente es un 35 % más honda.
- Con el canal, los lotes pueden quedar a 7 m del agua (antes, 15).
- En 3D: muros de piedra en las orillas del agua dibujada, con corona y baranda.

**Otros cambios**
- La estación de tren tiene el andén por tramos que siguen la curva de la vía.
- Los edificios públicos buscan un lote con toda su huella en tierra firme.

**Capturas:** 52–57. Para ver el crecimiento hay una partida aparte, «Colonización 2 (dentro de 15 años)».

**Ajustes (2026-12-01)**
- Los muros del canal bajo un puente de calle quedan a 0,9 m sobre el agua (bajo el tablero) y sin baranda.
- El chiquero tiene piso de cemento y estacones más gruesos, y los cerdos se acomodan a lo ancho del corral.
- Dentro de las manzanas con casas, el monte, el rastrojo y la reserva se vuelven patio. Solo quedan los árboles introducidos (frutales).
- Canalización más estricta:
  - el pueblo debe ser al menos corregimiento;
  - la creciente de 100 años debe amenazar al menos 10 casas del casco, o 3 si ya hubo una inundación ahí;
  - como mucho una canalización cada dos años.

  Con esta regla, El Caracolí (pocas casas en zona inundable) ya no se canaliza y Laguna Clara sí.
- Captura 58: el canal pasa bajo el puente.
- Después Juan prefirió que la canalización sea rápida y que la ladera aparezca pronto:
  - se volvió a la regla anterior: el pueblo con más casas primero, con 25 casas o más, una vez al año;
  - los lotes de ladera cuestan la distancia a la plaza menos 10 m, así que compiten desde el principio con el primer anillo y la calle real (`PLAN_V = 11`).
- En la copia a 15 años:
  - Loma Redonda: 50 casas en el damero, 46 en la ladera y 5 en la calle real;
  - El Caracolí: 208, 13 y 10.
- Capturas 60–61.

## 11i. Explanación del terreno urbano y orillas reales

**Revisión visual (copia a 15 años)**

| Pueblo | Casas | Más de 2 m de desnivel bajo la casa | Más de 4 m | Con agua dentro del lote |
|---|---|---|---|---|
| Loma Redonda | 101 | 101 | 49 | 20 |
| El Caracolí | 231 | 71 | 16 | 23 |

Además, las tapias y huertas de los patios flotaban sobre la ladera, y algunas casas montaban sobre el canal.

**Orillas reales (motor)**
- `dist_orilla` es la distancia a la orilla del agua: la distancia a la celda de río más cercana menos su medio ancho (de `ancho_cauce`).
- Las casas quedan a 10 m de la orilla, o a 6 m del muro de un canal.
- Los edificios públicos quedan a 4 m (2 m con canal), y los patios se cortan a 3 m.
- `PLAN_V = 12`.

**Explanación (`tallarCasco` en index.html)** se aplica sobre el terreno ya tallado por las vías, en la malla general y en el parche cercano (2,5 m):
1. Calles con rasante recta entre sus esquinas.
2. Cada casa del casco en una plataforma a nivel del andén (+15 cm), sin alejarse más de 2,5 m del terreno natural de su centro. El patio vuelve a la ladera en unos 6 m.
3. Casas del campo en una plataforma de 13 m, y edificios públicos en la suya.
4. Plaza en un plano con pendiente de 6 % como mucho.
5. De nuevo las calles.

Límites y efectos:
- Ningún punto se corta ni se rellena más de 4 m.
- La transición al terreno natural es de 1,3 veces el escalón (taludes de unos 37°).
- No se toca el agua.
- Tapias, cercas, huertas y corrales siguen el terreno (`marcoSuelo`).
- `aplicarVia()` rehace la explanación cuando cambian las casas.

**Capturas:** 62a/62b y 63a/63b (antes y después), 64 y 65.

**Muros de contención**
- La plaza, los edificios públicos, las casas del campo y las calles (en la segunda pasada) marcan sus bordes; ahí el talud se acorta a 1,2 m.
- Al terminar la explanación, en cada borde (cada 2 m), si el terreno explanado y el de afuera (2,6 m más allá) difieren más de 1,1 m, va un muro de piedra.
  - El muro es una cara que cubre el talud corto (muro en talud), con corona de 50 cm en el lado alto.
  - Se calculan en el parche cercano (`su.muros`) y se dibujan en `murosDeContencion`.
- La plaza ahora busca tierra firme (`_sitio_plaza`, `PLAN_V = 13`): se corre hasta 80 m a lo largo de la calle real, o pasa al otro lado, hasta que toda la manzana quede a 6 m o más de la orilla y con pendiente media de menos de 20 %. En Loma Redonda la plaza estaba sobre el río.
- Capturas 66–67.

## 11j. Accesibilidad y conexión de lo construido

**Diagnóstico (copia a 15 años)**

| Pueblo | Calles | Pedazos de red sueltos | Tocan una vía | Casas sin calle | Edificios sin calle |
|---|---|---|---|---|---|
| El Caracolí | 132 | 9 | 3 | 0 | 0 |
| Loma Redonda | 233 | 21 | 0 | 8 | 5 de 6 |

- En el campo, 287 de 354 casas quedaban a más de 150 m de una vía.
- Causa principal: las calles empinadas se quitaban y partían la red.

**Cambios (`_reservar_cascos`, `_conectar_calles`, `senderos_vista`)**
- **Escalinatas.** Una calle con más de 18 % de pendiente es escalinata, no desaparece. Solo se hace si una casa, un edificio o la plaza da a ella, y solo el tramo frente a lo construido (±10 m). Así no hay escalinatas a ninguna parte.
- **Conectores.** Los pedazos sueltos de la red de calles se unen con un conector de 6 m al punto más cercano de la red principal (la que toca una vía) o de una vía, hasta 300 m. Llevan puente si cruzan agua y escalinata si suben mucho.
- **Callejones de acceso.** Cada lote con casa o edificio sin calle al frente (a 6 m o más) recibe un callejón de 4 m hasta la red, hasta 90 m.
- **Senderos.** Cada casa del campo, de la más cercana a la red hacia afuera, se une con un sendero al punto más cercano de las vías, de las calles o de otra casa ya conectada, como los caminos de finca en finca. En 3D son cintas de tierra de 1,4 m cerca de la cámara.
- **Resultado:**
  - ninguna casa ni edificio queda sin calle;
  - cada pedazo de la red toca una vía;
  - todas las casas del campo tienen camino.

**Capturas:** 68–70.

## 11k. Regla: ningún elemento construido atraviesa otro; parques, casas por clima y calles

**Regla de Juan (indispensable): ningún elemento construido atraviesa otro.**

Cómo se cumple:
- **Vías y lotes del casco:** toda la casa (esquinas y centro) a 1 m o más del borde de la calzada, y el centro del lote a 5 m.
- **Patios:** se cortan a 1,5 m de una vía, ante otra calle, el agua o la casa de otro lote; se mira a lo ancho de los 8 m.
- **Edificios públicos y plaza:** ninguna vía pasa por su huella. Si no hay sitio bueno para la plaza, se busca hasta 140 m, o del otro lado de la calle real, uno donde ninguna vía la cruce.
- **Vía nueva por el casco:** si atraviesa una casa, un patio o un edificio, el plano se rehace (`PLAN_V = 14`).
- **Conectores y callejones:** se busca el más corto que no atraviese casas, patios ni edificios (`_choca_casco`, `_linea_libre`).
- **Casas del campo** (`_ordenar_casas_campo`, cada mes): fuera de la franja de las vías (10 m del borde), a 10 m o más de la orilla de ríos y lagos y a 16 m o más de otra casa. Si no, se corren al sitio bueno más cercano, hasta 350 m, que puede ser una de sus fincas.
- **Senderos:** no pasan a menos de 9 m de otra casa ni por el casco de un pueblo; se prueban varios destinos.
- **Cercas de las fincas:** se abren en las vías, los senderos (portillo), los solares, los cascos y a menos de 9 m de una casa.
- **Dibujo:** el corral de una finca va del lado sin vía, sin casa y sin la salida de su sendero. Las reses no se paran en las vías. Los árboles de calle no pisan las vías y su copa no pasa de la fachada.

**Auditoría** (scratchpad `auditoria.py`), en las dos partidas, todo en 0:
- lotes con vía encima;
- edificios con vía;
- plazas con vía;
- callejones que cruzan lotes;
- casas del campo a menos de 8 m de una vía o del agua;
- casas del campo a menos de 14 m entre sí;
- senderos sobre casas;
- cercas sobre vías.

Antes había, por ejemplo, 22 lotes con vía, 3 edificios y 43 casas en el agua.

**Parques**
- Fuente octogonal de dos platos.
- Cuatro jardineras con flores.
- Hilera de palmas (o urapanes en tierra fría) por dentro del andén, y un árbol grande por cuadrante (samán, guayacán o aliso).
- Bancas de hierro y listones junto al andén y a lo largo de las diagonales, y faroles.
- El código de vegetación de la plaza queda solo en prado.

**Casas según el clima** (el servidor manda el clima y el pueblo de cada casa):
- **Selva** (≥ 22,5 °C y húmedo): tablas pintadas con listones, sobre pilotes, techo de zinc y chambranas; los ranchos son palafitos de palma.
- **Seco:** bahareque encalado o color tierra, con corredor ancho.
- **Templado (paisa):** fachadas de colores, carpintería y chambranas de color vivo, macetas con flores y teja.
- **Frío** (< 16,5 °C): muros de cal, zócalo y carpintería de un color por pueblo, ventanas pequeñas y chimenea. En la partida de prueba no hay pueblos fríos.

**Calles:** calzada y andenes de 1,2 m con bordillo en el damero, la ladera y los conectores.

**Capturas:** `capturas/recorrido2/`.

## 11l. Pulido: fincas ovaladas, escalinatas angostas, surcos sin moaré

**Forma de las fincas**
- Antes crecían con un BFS desde la semilla, y eso daba rombos en el mapa.
- Ahora `_crecer_lote` (territorio.py) usa una cola de prioridad:
  - Distancia elíptica, 1 a 1,8 veces más larga a lo largo de las curvas de nivel; en lo plano, con una orientación al azar.
  - Más un ruido fijo por celda, que deja el borde irregular.
- **Fincas que ya existían:** se rehacen todas a la vez una sola vez, con `_reformar_lotes` (territorio4.py, `lotes_v = 3`).
  - Es un Voronoi con capacidad: cada finca crece desde su centro, compitiendo con las vecinas, hasta tener su mismo número de celdas.
  - Terreno disponible: el de las fincas más la tierra libre.
  - Los caminos son lindero: ninguna finca queda atravesada por una vía.
  - Lo que ninguna finca toma queda en rastrojo; lo nuevo toma el uso y el cultivo de su finca, y los árboles quedan en tocón.
  - Tarda unos 23 s en la partida de prueba.

**Escalinatas:** 4,5 m en las calles y 4 m en los conectores. Antes heredaban el ancho de la calle, 9 m.

**Surcos sin moaré**
- En `colorFincas`, los surcos (0,9 m), las hileras de los perennes y las terracetas de los potreros se apagan también según su tamaño en pantalla.
- Ese tamaño se mide en metros por píxel con `fwidth`. Por debajo de unos 3 píxeles por periodo queda el color medio.
- Hacía falta porque en las laderas vistas de lado la distancia sola no bastaba.

**Auditoría:** todo en 0 en las dos partidas.

**Capturas:** `capturas/pulido/`.

## 11m. Revisión de la partida de 120 años: borde, caminos, leyenda y series

**Partida revisada:** «Altiplano andino con páramos y nieve» (40 × 20 km), pid 20261201-192423-6382.

**Borde del mapa**
- El modelo de relieve fija los bordes a su nivel base («sifón»). Así, en un millón de años el borde queda hasta 265–444 m más bajo que 300 m adentro.
- La estación quedaba en la celda del borde, al pie de ese despeñadero:
  - Ningún camino llegaba a ella: hacía falta una pendiente del 678 %.
  - El trazador caía en su último recurso, «la más corta», que sale casi recta.
  - La franja baja del borde atraía casas y fincas, y eso formó la comunidad lineal.
- Arreglo:
  - Una franja de 250 m (6 % del lado en mapas chicos) no es habitable: aptitud cero, sin casas nuevas, y las casas que estaban ahí se corren adentro (`_interior`, `_en_interior`).
  - La puerta va a 400 m o más del borde, en tierra firme (`_puerta_adentro`). En las partidas viejas se corre con su nombre (`_migrar_borde`, `borde_v = 1`).
  - Los caminos trazados hasta la puerta vieja, o que salieron rectos, se vuelven a trazar.

**Borde abierto en el motor de relieve** (`orografia.py`, `Parametros.borde_abierto = True`, solo en mapas continentales)
- En cada paso, la cota de cada celda del borde continúa la pendiente de las dos celdas de adentro: z_b = 2·z1 − z2 (`_borde_abierto`).
- Donde el agua sale, queda entre 0,2 % y 60 % de pendiente por debajo de z1; donde entra un río de paso, queda por encima.
- Nunca baja de su cota inicial. Así los ríos conservan su nivel base: sin ese piso, el río más grande cavaba su salida sin fin.
- Se aplica dos veces por paso: justo después del levantamiento (si no, durante la erosión y la difusión el borde queda U·dt más abajo y va tirando de sus vecinas) y al final del paso.
- En la malla fina por bloques, solo son abiertos los lados que son borde del mapa; los que dan a otro bloque siguen fijos.
- Pruebas, 1 millón de años:
  - Altiplano en chico (8 × 4 km): la caída de 130–170 m en los últimos 100 m desaparece; el drenaje por cada borde no cambia.
  - 24 × 12 km en dos etapas: el borde queda a ±9 m del terreno de 1 km adentro (antes de 150 a 306 m más abajo).
  - Efecto en ese mapa: los lagos del borde suben de 3 a 10 ha, el percentil 5 de la cota de 479 a 570 m y la mediana de 877 a 909 m. Las partes bajas quedan más altas porque el borde ya no hunde los ríos de salida.
- Los mapas viejos conservan su despeñadero hasta regenerarlos. La franja no habitable del territorio se queda como protección.

**Caminos**
- Si el trazador no encuentra ruta, ya no se usa la recta. Se usa el camino más barato de la red de carga (`_ruta_rejilla`: Dijkstra en la rejilla de 250 m, suavizado con Chaikin).

**Leyenda**
- La arma el servidor (`leyenda_uso`): solo lo que hay en el mapa, cada cultivo con su color y sus hectáreas.
- La «Red de carga (rejilla)» aparece tenue, para explicar las líneas rectas de 250 m.

**Modo vivo:** la barra se corre encima del cuadro de primera persona.

**Series**
- Explorador (`static/series.js`):
  - Todas las series por año (solo años completos) o por mes; en cuadrícula o superpuestas, cada una en su escala de 0 a 100.
  - Buscador, y las series que siempre dan 0 aparecen atenuadas.
  - CSV de lo marcado.
- Compendio: `compendio.zip`, con:
  - series semanales y anuales;
  - metadatos;
  - series por asentamiento;
  - asentamientos e historia;
  - noticias y eventos.
- Por asentamiento (`_registrar_asentamientos`, cada mes):
  - Un hogar es del asentamiento de su casco o del más cercano a menos de 1,5 km. Los demás van a «resto disperso».
  - Variables: población, hogares, hogares en el casco, ingreso por persona, dinero mediano, hambre, ha de cultivo y de potrero, reses, gallinas, cerdos, arrieros, mineros y categoría.
  - Solo desde que existe esta función; antes no hay datos por asentamiento.

**Hallazgos de la partida que quedan para discutir**
- Minería en cero durante 120 años:
  - Los 10 yacimientos quedaron a 2–17 km de donde vive la gente.
  - El descubrimiento solo pasa con casas a menos de 1,5 km (oro) u 800 m (lo demás).
  - Nadie sale a buscar.
- El carbón vegetal está en el catálogo, pero ningún proceso lo produce. La leña se cuenta al tumbar, pero no se usa.
- Población en auge y caída: unas 900 personas hacia el año 20, unas 260 hacia el 70 y unas 800 al final.
  - Se fundaron 35 asentamientos y murieron 29.
  - El hambre se mantuvo entre el 17 % y el 31 % de los hogares.
- Nunca hubo municipio: el tesoro siempre en cero y ningún camino pasó de trocha.

## 11n. Red única de caminos (acordada con Juan, 2026-12-01)

**Principio:** lo que se ve en el mapa es por donde viaja la carga. Ya no hay una «red de carga» aparte.

**Escalones**
1. **Monte:** ir a pie sin camino. Siempre se puede, pero caro: el costo por km sube con la pendiente, el bosque, el agua y la roca. Es la rejilla de 250 m, que ya no se dibuja.
2. **Sendero:** de cada casa al camino más cercano (hasta 1,5 km). Se calcula con un camino de costo mínimo local sobre la malla fina, que evita las casas de otros, el casco y el agua. El sendero dibujado es el mismo que la economía cobra. Más lejos de 1,5 km, la casa sale por el monte.
3. **Trocha** (nivel 1): la abren los vecinos.
4. **Camino de herradura, carreteable y carretera** (niveles 2–4): los mejora el municipio.

**Cómo se mueve la carga**
- El grafo de transporte junta la rejilla de monte con los tramos reales de los caminos.
- Cada camino aporta aristas entre las celdas de 250 m que recorre. Su costo sale de su largo real y su pendiente, por el factor de su nivel.
- La casa entra a la red por su sendero si le sale más barato que el monte.

**Cómo nacen las trochas**
- **De cada pueblo:** un pueblo lejos de la red (a más de 300 m) pide su trocha al punto de la red que le queda de camino a su mercado, o a la puerta.
- **Por líneas de deseo:** donde la carga cruza el monte con 30 t/año o más por la misma franja, los vecinos abren una trocha desde el extremo de esa franja hasta la red.
- La traza siempre la hace el trazador de vías.

**Quién paga**
- La trocha cuesta jornales, por km según la pendiente, a las familias que la van a usar. Mientras se construye, esas familias tienen menos trabajo para sus fincas.
- El municipio mejora tramos con tráfico por encima del umbral del nivel siguiente. El costo sale del largo real y la pendiente.

**Mejoras, deterioro y cortes**
- Al mejorar, el camino se vuelve a trazar con la pendiente máxima de su nuevo nivel. El trazado viejo queda como trocha (atajo) y se deteriora si nadie lo usa.
- Un tramo con poco tráfico durante tres años baja de nivel hasta cerrarse. El mantenimiento sale del largo real.
- Los derrumbes y las crecientes cortan el tramo que pisan; mientras lo reparan, la carga busca otra ruta o el monte.

**Partidas viejas:** los caminos trazados se vuelven tramos de la red; la rejilla de carga vieja se descarta.

**Implementación** (`app/territorio5.py`, mixin `Fase5`, primero en la herencia de `Partida`)
- Los tramos viven en `trazados` con su eje, nivel, largo real, pendiente media, aristas de la rejilla, tráfico (t/año), estado (`construyendo` o `abierto`), corte y tipo (`pueblo`, `deseo`, `atajo`, `tren`).
- `Partida` define en su cuerpo `_recalcular_transporte`, `_mercado_celda`, `_cmerc`, `_cpuerta` y `_capacidad`. Por eso al final de `territorio.py` se reemplazan por los de `Fase5`: los métodos de la clase ganan sobre los de un mixin.
- Constantes:
  - senderos hasta 1,5 km, resueltos de a 20 m, con factor 0,8 del monte;
  - un pueblo pide trocha si queda a más de 300 m de la red;
  - la trocha cuesta 40 jornales/km × (1 + 4·pendiente);
  - el convite es de 1,5 jornales por semana y familia;
  - como mucho 2 trazados pedidos a la vez.
- Una trocha nueva que sale más de 3 veces más larga que la recta se descarta, y esa zona espera un año.
- Los senderos se rehacen poco a poco, hasta 150 por mes. Se rehace un sendero si la casa cambió, si su camino se cerró o si se abrió otro a menos de 1,6 km.
- Los senderos de las casas del casco cuentan en la economía, pero no se dibujan: ahí se camina por las calles.
- Prueba en la copia «Colonización 2 (red única)» del mapa de 10 km, con el trazador real:
  - en 1,8 años la red pasó de 6 a 17 tramos abiertos, con 2 o 3 trochas siempre en obra;
  - unas 680 casas tienen su sendero;
  - el costo medio de llevar 1 kg a la puerta bajó de 0,0235 a 0,019 $ (unos −20 %).
- La acción `renombrar` del control cambia el nombre de una partida. Al cargar una partida, su id lo manda la carpeta.

## 12. Pendientes conocidos
- La hidrología no se recalcula tras los derrumbes.
- Hay que calibrar los ⚙ contra hechos estilizados: densidades rurales, rendimientos y ritmo de la frontera.
- Rendimiento del motor con poblaciones grandes: hay que medirlo en la fase 1.

## 13. Mapa de prueba
- Continente de 10 × 10 km con celdas de 10 m.
- Cordillera de unos 2.300 m sobre una base de 400 m, con lluvia orográfica de 2.000 mm.
- Una quebrada grande (unos 20 m³/s) entra por el oeste y sale por el este.
- Capas de roca dura y blanda.
- Nombre en Mis mapas: "Prueba territorio 10 km".
