# 9. Resultado de negocio

El champion v1 dejó **84,84 % menos depreciación sin alertar** que la regla vigente. Para lograrlo generó **2.756 revisiones adicionales**, un **8,02 %** más. El resultado justifica mantener la predicción como apoyo en un piloto supervisado. La política actual todavía excede la capacidad acordada.

## Qué evaluamos

**Observación.** Fichajes necesita detectar a tiempo las depreciaciones que merecen una revisión exhaustiva. La meta es reducir en al menos el 50 % la depreciación monetaria sin alertar, manteniendo la carga de revisión del procedimiento vigente.

**Decisión.** Comparamos tres procedimientos en la campaña histórica de Kestra. El modelo aplica el umbral individual sobre probabilidad por valor actual. La heurística prioriza a jugadores mayores de 30 años o con una caída de participación superior a un tercio. El escenario sin revisión deja todas las fichas sin priorizar.

**Justificación.** Los tres se evalúan sobre las mismas 63.011 fichas con predicción válida y etiqueta definitiva al 12 de junio de 2026. La carga se mide sobre las 138.715 fichas puntuadas de los doce lotes porque se incurre en ella antes de conocer el resultado. La API rechazó 327 de las 139.042 fichas recibidas. De esos rechazos, 72 tenían etiqueta definitiva y quedan fuera de la comparación monetaria. [Campaña histórica y cobertura](05_simulacion_produccion.md#resultados-en-kestra-y-snowflake)

La unidad es la valoración de un jugador en una fecha. El evento es una caída de al menos el 30 % del valor de mercado a 12 meses, con una ventana de ±90 días. Para cada procedimiento, sumamos la diferencia entre el valor actual y el futuro en los casos positivos que no se priorizaron. La reducción frente a la heurística es uno menos el cociente entre ambos importes. Sin revisión, el importe incluye a todos los positivos de la misma población. La cifra mide exposición observada en valoraciones de mercado. Convertirla en impacto sobre transferencias exige seguir las decisiones y los precios efectivos de compra y venta. [Definición de la métrica](https://github.com/iCebka/pset-3/blob/pset3-v1.0.0/docs/09_pipeline_validacion.md)

## Resultado monetario

![Comparación acumulada. Modelo 2.060, heurística 13.590 y sin revisión 24.091 millones de euros de depreciación no alertada.](../outputs/figs/09_exposicion_total.png)

La depreciación sin alertar con el modelo fue de **2.060,315 M€**, frente a **13.589,650 M€** con la heurística y **24.090,590 M€** si ninguna ficha se hubiera priorizado. La reducción frente a ese último escenario fue del **91,45 %**. El resultado agregado pondera cada lote por la depreciación observada. Se calcula con las sumas en euros de toda la población evaluada.

En los seis lotes completamente maduros, la reducción frente a la heurística estuvo entre **63,32 % y 90,50 %**. El 48,66 % de 2025Q1 procede de 994 etiquetas disponibles al cierre y puede variar cuando madure el resto. Los cinco lotes posteriores ya generaron decisiones y carga. Su resultado monetario seguirá pendiente hasta que haya etiquetas definitivas.

![Exposición sin alertar en los doce trimestres. Seis lotes completos, un lote parcial y cinco sin etiquetas definitivas.](../outputs/figs/09_exposicion_por_cohorte.png)

| Lote | Estado | Etiquetas evaluadas | Modelo M€ | Heurística M€ | Sin revisión M€ | Reducción vs. heurística | Revisiones modelo / heurística |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2023Q3 | Maduro | 4.159 | 116,650 | 318,900 | 585,250 | 63,42 % | 919 / 1.357 |
| 2023Q4 | Maduro | 16.415 | 467,430 | 3.362,240 | 6.545,905 | 86,10 % | 5.526 / 5.221 |
| 2024Q1 | Maduro | 5.156 | 165,380 | 1.740,860 | 2.378,155 | 90,50 % | 1.655 / 1.109 |
| 2024Q2 | Maduro | 15.908 | 528,965 | 4.182,350 | 5.931,165 | 87,35 % | 4.454 / 4.390 |
| 2024Q3 | Maduro | 1.982 | 88,015 | 239,965 | 368,565 | 63,32 % | 399 / 386 |
| 2024Q4 | Maduro | 18.397 | 671,425 | 3.701,610 | 8.207,100 | 81,86 % | 5.207 / 4.683 |
| 2025Q1 | Parcial | 994 | 22,450 | 43,725 | 74,450 | 48,66 % | 1.385 / 605 |
| 2025Q2 | Sin etiquetas definitivas | 0 | — | — | — | — | 4.755 / 4.862 |
| 2025Q3 | Sin etiquetas definitivas | 0 | — | — | — | — | 495 / 420 |
| 2025Q4 | Sin etiquetas definitivas | 0 | — | — | — | — | 5.880 / 5.778 |
| 2026Q1 | Sin etiquetas definitivas | 0 | — | — | — | — | 1.579 / 677 |
| 2026Q2 | Sin etiquetas definitivas | 0 | — | — | — | — | 4.848 / 4.858 |
| **Total observado** | | **63.011** | **2.060,315** | **13.589,650** | **24.090,590** | **84,84 %** | **37.102 / 34.346** |

## ¿Valió la pena actuar según la predicción?

**Como apoyo a la revisión, sí hay evidencia a favor.** El modelo dejó menos exposición sin alertar en los seis trimestres completamente maduros. En 2023Q3 también cumplió las dos condiciones del objetivo: redujo un **63,42 %** la depreciación sin alertar con **919 revisiones frente a 1.357**. Es el único lote maduro que se mantuvo dentro de la capacidad de la heurística.

**Para adoptar la política con la capacidad actual, la evidencia sigue incompleta.** En nueve de los doce lotes, el modelo superó el número de revisiones de la heurística. De las 37.102 recomendaciones, 31.592 correspondieron a fichas de al menos 2 millones de euros. En las dos bandas inferiores de valor aumentó la depreciación no alertada. El piloto debe medir la mejora con una cola que respete el presupuesto y mantener la revisión humana para los segmentos con cobertura o atención insuficiente. [Auditoría de capacidad y subgrupos](08_etica_y_retirada.md)

![Diferencia de revisiones frente a la heurística por lote. Nueve lotes superan la capacidad y tres quedan por debajo.](../outputs/figs/09_carga_de_revision.png)

## Reentrenamiento y siguientes pasos

La campaña histórica usó el champion v1 en todos sus lotes. El reentrenamiento ocurrió en la campaña conceptual al cierre simulado del **31 de marzo de 2025**, cuando se detectó la segunda cohorte madura con AUC bajo. El gráfico de esa ejecución marca el cierre y la resolución. Las cifras corresponden al escenario con etiquetas intervenidas.

![Comparación del reentrenamiento en el cierre del 31 de marzo de 2025. El challenger conserva casi la misma pérdida omitida y excede la carga de revisión.](../outputs/figs/09_reentrenamiento_demo.png)

El challenger v3 dejó **175.000 EUR menos** de depreciación sin alertar en las **16.437** fichas reservadas de 2023Q4. La mejora relativa frente a la heurística fue de **0,002496 puntos porcentuales**, por debajo de los **2,6248** exigidos. También pidió ocho revisiones más que el champion y 1.339 más que la heurística. El flujo recibió una aprobación humana y bloqueó la promoción por estos resultados. La API de la copia siguió sirviendo v1, por lo que el reentrenamiento no cambió la versión en servicio ni produjo un efecto operativo sobre los lotes posteriores. [Trazabilidad y decisión](07_reentrenamiento.md#74-resultado-de-la-demostración) · [Comparación del candidato](../outputs/csvs/07_comparacion_demo.csv)

Lo que sigue para un piloto es validar una política individual dentro de la capacidad vigente sobre cohortes nuevas. La primera prioridad es comprobar si conserva la reducción monetaria y mejora la atención de los grupos que quedaron fuera de la revisión.

## Datos y reproducción

El [CSV de resultados](../outputs/csvs/09_resultado_negocio.csv) conserva los valores exactos en euros, los conteos, las fechas de madurez y la versión por lote. El evaluador coteja los conteos de los doce lotes y las pérdidas de modelo y heurística con los resúmenes de Kestra. Desde el repositorio, con los artefactos del punto 5 y las dependencias del proyecto, ejecutar `python scripts/09_resultado_negocio.py ../pset-3 --comparacion-demo outputs/csvs/07_comparacion_demo.csv` para regenerar el CSV y las figuras. [Evaluador](../scripts/09_resultado_negocio.py)
