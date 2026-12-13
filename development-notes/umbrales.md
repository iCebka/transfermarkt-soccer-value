# Comparación de las políticas de decisión

La evaluación mantiene el Random Forest v1 y el mismo score económico, `probabilidad × valor actual`. La diferencia entre políticas está en dónde se corta el ranking. Top-K usa el número de alertas de la heurística en el lote. El PSet 4 usa un score mínimo fijo de 416.289,57 EUR. Este último da una decisión económica inmediata para una fila y fija qué score es aceptable. Top-K fija la carga de revisión de cada lote respecto a la heurística. Esa carga de referencia puede variar entre lotes. [PSet 3](https://github.com/iCebka/pset-3/blob/pset3-v1.0.0/docs/16_model_registry.md) · [Política por versión](04_versionado_modelo.md#política-por-versión)

## Comparación con datos históricos

| Prueba | Política | Revisiones | Reducción de depreciación no alertada vs. heurística |
| --- | --- | ---: | ---: |
| Holdout de 63.083 filas como lote único | Top-K del PSet 3 | 13.628 | 78,58 % |
| Mismo holdout | Umbral económico fijo del PSet 4 | 16.869 | 84,84 % |
| Replay de 139.042 valoraciones | Top-K por trimestre | 34.350 | 82,40 % |
| Mismo replay | Top-K por mes | 34.350 | 81,07 % |
| Mismo replay | Umbral económico fijo del PSet 4 | 37.136 | 84,84 % |

En el holdout, el umbral fijo incluyó todos los casos seleccionados por Top-K y añadió 3.241 revisiones (+23,78 %). De esos casos adicionales, 1.044 registraron la caída que define el objetivo. La mejora de 6,25 puntos porcentuales se obtuvo con esa carga adicional. [Resultados del PSet 3](https://github.com/iCebka/pset-3/blob/pset3-v1.0.0/outputs/csvs/15_politicas.csv) · [Resultados del PSet 4](../outputs/csvs/04_politica_individual_holdout.csv)

En el replay, calculé el ranking del PSet 3 con el tráfico completo de cada período, usando su desempate original. Verifiqué los hashes de los archivos de predicciones y resultados y uní las etiquetas definitivas por jugador y fecha. Las revisiones de la tabla se cuentan sobre todo el tráfico. La reducción económica se calcula sobre las mismas 63.083 filas con resultado definitivo al cierre. El fijo excedió a la heurística en 10 de 12 trimestres y en 2.786 revisiones totales (+8,11 %). En 2025Q1 generó 1.386 frente a 605. La comparación es retrospectiva sobre el snapshot disponible. [Preparación del replay](../docs/05_simulacion.md) · [Desempeño histórico](../docs/05_reporte_deriva.md)

El umbral económico fijo fue calibrado fuera del holdout para aproximar la carga agregada de los cuatro pliegues de 2018 a 2021. Sumó 38.338 alertas, igual que la heurística, y la superó en dos pliegues. En esos cuatro pliegues recuperé una reducción media de 80,42 % con Top-K y 80,51 % con el fijo. Las desviaciones estándar entre pliegues fueron 3,97 y 2,62 puntos porcentuales, respectivamente. Si se aplica un margen de una desviación estándar para promoción, debe corresponder a la política elegida. [Resultados OOF del umbral fijo](../outputs/csvs/04_umbrales_folds.csv)

## Decisión del equipo

El equipo prioriza la evaluación individual y deja Top-K en pausa. La política operativa usa los dos umbrales por versión del PSet 4. La decisión de una valoración se emite al procesarla. Los lotes sirven para simular el tráfico, liberar resultados maduros y medir métricas. La heurística sigue como respaldo y referencia para medir el exceso de revisiones.

Se conserva la distinción entre probabilidad, clase y acción, la calibración OOF y el registro de la política junto a la versión en MLflow. Para el champion v1, el corte probabilístico de 0,291935 determina la clase. El corte de 416.289,57 EUR sobre el score determina la revisión prioritaria. Se usan los valores completos registrados. El exceso histórico del 8,11 % queda como resultado operativo para el monitoreo. [Umbrales por versión](../config/politica_inicial.json) · [Resultados del PSet 4](../outputs/csvs/04_politica_individual_holdout.csv)
