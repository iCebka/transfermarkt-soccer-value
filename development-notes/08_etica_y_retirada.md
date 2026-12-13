# 8. Ética operativa y criterios de retirada

## 8.1 Desempeño por subgrupo

**Observación**

El PSet-1 señaló el riesgo de trasladar el modelo entre mercados. En el PSet-3, la EDA encontró menos registros de partidos en varias ligas fuera de Europa. Queríamos saber si esa diferencia afecta la calidad del ranking, la atención que reciben los jugadores y el resultado económico de la política individual. [EDA del PSet-3](https://github.com/iCebka/pset-3/blob/pset3-v1.0.0/docs/06_eda.md)

**Prueba y resultados**

Unimos las predicciones históricas del champion v1 con la tabla 08 por jugador y fecha. Asignamos la región con la competición de esa valoración y la confederación de `DIM_COMPETITION`. La unión reprodujo la confederación de las 655.694 filas de la OBT del PSet-3. La región describe el mercado en que se observó al jugador. Cuando falta la correspondencia conservamos la ficha como región desconocida. Contrastamos la distribución del entrenamiento con el tráfico posterior al corte y usamos el vocabulario del champion exportado para reproducir los rechazos de la API.

La auditoría reprodujo los conteos de la campaña de Kestra. Hubo 139.042 fichas, 138.715 predicciones y 327 rechazos. Al 12 de junio de 2026, 63.083 fichas tenían etiqueta definitiva y 63.011 de ellas tenían predicción válida. Calculamos ROC-AUC y errores de revisión sobre esas 63.011 fichas. Las tasas de clase y de decisión usan todas las fichas puntuadas, tengan o no etiqueta. Para las comprobaciones trimestrales usamos seis cohortes completamente maduras. [Conteos de Kestra](../outputs/csvs/05_lotes_kestra.csv) · [Evaluador reproducible](../scripts/08_auditar_subgrupos.py)

| Región | Entrenamiento | Fichas en replay | Con minutos de 180 días | Evaluadas | ROC-AUC | Priorizar | Seguimiento |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Europa | 225.480 (80,73 %) | 79.873 | 59,91 % | 33.698 | 0,7781 | 35,67 % | 64,33 % |
| América | 10.271 (3,68 %) | 17.339 | 2,50 % | 7.971 | 0,7643 | 36,92 % | 63,08 % |
| Asia | 5.519 (1,98 %) | 8.869 | 1,75 % | 3.790 | 0,7215 | 9,83 % | 90,17 % |
| Desconocida | 38.036 (13,62 %) | 32.961 | 8,24 % | 17.552 | 0,7497 | 4,28 % | 95,72 % |

En el entrenamiento hubo 23 competiciones europeas y ocho fuera de Europa. Ninguna ficha del entrenamiento o del replay quedó asociada a una competición africana. Fuera de Europa, el 2,24 % de las fichas del replay tenía minutos conocidos frente al 59,91 % en Europa. El AUC combinado fuera de Europa fue 0,7566. La diferencia con Europa fue de 2,15 puntos de AUC. Un remuestreo de 300 réplicas por jugador, con semilla 42, dio un intervalo percentil del 95 % de 0,61 a 3,85 puntos. La brecha describe la población observada y varió por trimestre. América recibió tanta atención como Europa en el agregado, con diferencias internas. Brasil tuvo un 51,28 % de revisiones prioritarias y Japón un 3,71 %. En Asia, el modelo dejó sin priorizar al 72,43 % de los positivos. La heurística dejó sin priorizar al 50,18 % sobre esas mismas fichas.

También probamos tres bandas de valor de mercado del jugador. Para aproximar el segmento económico del club, usamos la mediana de las valoraciones disponibles de otros jugadores del club en la fecha de la ficha. Los cuartiles 25 y 75 en entrenamiento fueron 300.000 y 800.000 EUR. La mediana aproxima el contexto de mercado. El dataset no contiene presupuestos de los clubes.

| Valor del jugador | Evaluadas | ROC-AUC | Clase de riesgo | Priorizar | Seguimiento | Falsos negativos de revisión | Reducción monetaria vs. heurística |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Menos de 500.000 EUR | 25.883 | 0,7611 | 11,58 % | 0,00 % | 100,00 % | 100,00 % | −106,26 % |
| De 500.000 a menos de 2 millones EUR | 19.871 | 0,7626 | 23,21 % | 12,94 % | 87,06 % | 72,07 % | −12,36 % |
| Desde 2 millones EUR | 17.257 | 0,7579 | 31,11 % | 85,54 % | 14,46 % | 5,73 % | 97,32 % |

Por debajo de 416.289,57 EUR, incluso una probabilidad de 1 deja el score bajo el umbral económico del champion. Hubo 56.436 fichas por debajo del corte, con 3.320 positivos entre las predicciones evaluadas. En el grupo de menos de 500.000 EUR hubo cero revisiones prioritarias en los seis trimestres completamente maduros. El modelo dejó 409,17 millones EUR de depreciación observada sin alertar en ese grupo, frente a 198,38 millones con la heurística. El extremo alto recibió 31.592 de las 37.102 revisiones del modelo. El ROC-AUC se mantuvo entre 0,7579 y 0,7626 en las tres bandas.

En clubes con mediana de hasta 300.000 EUR hubo 16.369 fichas evaluadas, AUC de 0,7719 y 5,43 % de revisiones prioritarias. En clubes por encima de 800.000 EUR hubo 20.738, AUC de 0,7811 y 56,69 % de revisiones prioritarias. En el estrato de mediana baja, el AUC fue 0,7910 en Europa y 0,7120 fuera de Europa, con 7.380 y 1.330 fichas evaluadas. Al cruzar por valor del jugador, el grupo de menos de 500.000 EUR quedó sin priorizar tanto en Europa como en América y Asia agrupadas.

**Decisión**

Usar **valor del jugador y región de la competición** como ejes principales de auditoría. Conservar la mediana del club como diagnóstico complementario. Aplicar el modelo como ayuda en un piloto supervisado. Mantener una vía de revisión humana para fichas de bajo valor, mercados sin cobertura validada, competición desconocida y rechazos de la API.

**Justificación**

El precio explica una exclusión operativa medible incluso donde el ranking por probabilidad ordena el riesgo. En mercados con datos poco completos, usar la salida como filtro único limitaría el acceso de jugadores y clubes a una revisión. El club también perdería señales relevantes para mercados y presupuestos donde una depreciación pequeña en términos absolutos puede ser importante. El resultado global fue una reducción del 84,84 % de depreciación no alertada, con 37.102 revisiones frente a 34.346 de la heurística, un 8,02 % más. La política aún incumple la restricción de capacidad y empeora el indicador en las dos bandas inferiores de valor.

Para reproducir la auditoría, ejecutar `python scripts/08_auditar_subgrupos.py ../pset-3` desde el repositorio con los archivos del replay del punto 5. En `data/simulacion/subgrupos/` quedan los conteos de entrenamiento, los resultados por grupo y trimestre y el resumen agregado.

## 8.2 Costo del error

**Observación**

Medimos errores de la **decisión de revisión prioritaria** entre fichas con etiqueta definitiva. Hubo 10.818 falsos positivos y 7.408 falsos negativos en el histórico. La banda desde 2 millones EUR tuvo una tasa de falsos positivos del 80,53 %. La de menos de 500.000 EUR dejó los 3.566 positivos sin priorizar.

**Decisión**

Imputar el costo operativo de un falso positivo a Fichajes y al cuerpo técnico, que destinan tiempo a revisar una ficha y pueden desplazar otras revisiones. El falso negativo deja exposición sin investigar. Su costo económico lo asume el club y su costo operativo recae en Fichajes y dirección deportiva. El jugador o su club de origen pueden perder atención si el caso queda fuera del proceso. Una ficha rechazada o sin etiqueta se registra por separado.

**Justificación**

La etiqueta compara dos valoraciones observadas. En la simulación medimos la carga en fichas revisadas y la exposición en euros de valor de mercado. Estimar horas exige medir tiempos de revisión. El efecto sobre el precio efectivo o la carrera del jugador depende de decisiones posteriores y exigiría evidencia de esas operaciones.

## 8.3 Criterios de ajuste y retirada

**Observación**

El replay ya mostró exceso de revisiones, exclusión de un rango de valor y deterioro técnico aislado. Necesitamos respuestas distintas para cada caso. Las reglas con etiquetas se aplican a cohortes completas, con al menos 500 etiquetas y 50 por clase para cada segmento evaluado.

**Decisión**

| Condición | Umbral y ventana | Respuesta |
| --- | --- | --- |
| Pérdida de capacidad | Más revisiones que la heurística en dos lotes consecutivos sobre las mismas fichas puntuadas | Detener la ampliación del piloto y ajustar la asignación de revisiones. Si la cola excede la capacidad, usar el procedimiento vigente con control humano. |
| Pérdida de utilidad económica | Reducción inferior al 50 % en dos cohortes maduras consecutivas. Dos valores de 0 % o menos en un segmento justifican retirar allí la priorización exclusiva del modelo. | Auditar etiquetas, pérdidas y carga antes de comparar un candidato. Si un modelo corregido sigue en 0 % o menos durante dos nuevas cohortes globales, volver al último champion validado o activar el respaldo. |
| Exclusión de un segmento | Cero revisiones prioritarias y al menos 50 positivos en dos cohortes maduras consecutivas de un segmento evaluable | Retirar el uso del score como único filtro en ese segmento y añadir revisión humana dentro de la capacidad disponible. Validar cualquier política alternativa antes de ampliar su uso. |
| Deterioro técnico | Dos cohortes maduras consecutivas con ROC-AUC bajo el corte de CV del champion. Para v1, 0,756367230 | Abrir el reentrenamiento según 7.1. La promoción requiere la comparación económica y una decisión humana. |

**Justificación**

La capacidad se excedió en nueve de doce lotes. La primera racha comenzó en 2023Q4 y 2024Q1, con 5.526 frente a 5.221 y 1.655 frente a 1.109. La reducción global de los seis trimestres maduros fue de 63,32 % a 90,50 %. En cambio, las bandas de menos de 500.000 EUR y de 500.000 a menos de 2 millones quedaron bajo 0 % en los seis. La banda inferior reunió 187 y 706 positivos en las primeras dos cohortes y obtuvo cero revisiones. Estas condiciones ya justifican acotar el piloto. La heurística también pierde señal si faltan minutos. El control humano sigue siendo necesario en los mercados con cobertura débil. [Disparador técnico](07_reentrenamiento.md#71-disparador)

## 8.4 Interruptor de respaldo

**Decisión**

Exponer `FORCE_FALLBACK` en la plantilla de entorno y documentar la recreación de la API. La activación manual usa la heurística de edad y participación, identifica el motivo como `respaldo_manual` y conserva la auditoría de la respuesta.

**Verificación**

Con la misma imagen de la API, probamos dos instancias temporales con auditoría local. En modo modelo, `/salud` informó `ok` y `/modelo` devolvió la versión 1. Con el interruptor activo, `/salud` indicó respaldo y `/predecir` devolvió una decisión heurística sin probabilidad ni versión. En lote, 33 años implicó revisión por edad. A los 25 años, 199 minutos frente a 300 implicaron revisión y 200 frente a 300 mantuvieron seguimiento. La API de trabajo conservó el mismo champion. La suite verifica además la recuperación del mismo modelo y su política al desactivar el interruptor. [Procedimiento de activación](../docs/api.md#consultas) · [Prueba de integración](../tests/test_api.py)

## 8.5 Supervisión humana y objetivo de negocio

**Observación**

El memo del PSet-1, secciones 3.3 y 3.4, asignó al director deportivo y al cuerpo técnico la decisión final sobre mantener, ceder o vender, considerando factores deportivos y de negociación fuera del modelo. La alerta anticipaba qué ficha revisar. El objetivo original medía la reducción de ventas a un precio menor o igual al de adquisición.

**Decisión**

Mantener la decisión final en dirección deportiva y el cuerpo técnico. Fichajes usa la alerta para abrir una revisión exhaustiva y puede incorporar fichas que el modelo dejó en seguimiento cuando su cobertura, precio o contexto lo justifica. Registrar quién revisó la ficha y la razón de la decisión. El presupuesto de revisiones del procedimiento vigente limita esa selección.

La unidad vigente es jugador-fecha. El modelo estima la probabilidad de una depreciación de al menos 30 % a 12 meses, con tolerancia de ±90 días. La política prioriza con probabilidad por valor actual y se compara con la heurística de edad superior a 30 años o caída de participación superior a un tercio. La meta operativa es reducir al menos 50 % la depreciación monetaria no alertada manteniendo la capacidad de revisión.

**Justificación**

Se conserva el principio de supervisión del PSet-1 y se explicita la intervención humana desde la priorización. Así se pueden revisar casos que el score deja fuera antes de tomar una decisión sobre un fichaje o una plantilla. Detectar temprano la exposición podría mejorar el momento de negociar una incorporación, cesión o traspaso. Demostrar menos transferencias desfavorables requeriría observar operaciones, condiciones de adquisición y venta y la actuación del club. [Memo del PSet-1, págs. 4–5](../docs/historial/Pset1_memo_silva_santellan_almeida_torres.pdf)

## Secuencia de trabajo

1. Recuperamos el criterio humano del memo y verificamos el linaje de las regiones en Gold.
2. Reconstruimos la cobertura de entrenamiento y del replay, incluidos los rechazos, y medimos región, precio y contexto del club.
3. Documentamos los costos, los límites de uso y los criterios con evidencia de las cohortes maduras.
4. Probamos el interruptor desde HTTP y añadimos una comprobación de retorno al champion en la suite.
