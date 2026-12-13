# 5. Simulación de producción

## Tráfico y etiquetas

**Observación**

El PSet-3 fija el dataset de modelado y el horizonte de 12 meses ±90 días. El histórico posterior al corte tiene 139.042 valoraciones repartidas en 12 trimestres y 63.083 etiquetas definitivas al cierre del snapshot.

**Decisión**

Cargar las fichas y etiquetas en tablas separadas de Snowflake. Ejecutar los lotes históricos en orden. Para el cálculo de desempeño, unir las etiquetas definitivas cuya fecha de madurez sea igual o anterior al cierre simulado con las predicciones emitidas para esa cohorte.

**Justificación**

La API recibe las 49 variables CORE y los metadatos de la valoración. Las etiquetas llegan al análisis de desempeño cuando se cierra su ventana. [Preparación de lotes](../scripts/05_preparar_lotes.py) · [Flujo de Kestra](../kestra/produccion_lotes.yml)

## Reinicios y cobertura

**Observación**

Un país de nacimiento fuera del vocabulario del modelo provoca un 422 y la API rechaza el bloque completo. La conexión también puede cortarse entre la confirmación de Snowflake y la respuesta a Kestra.

**Decisión**

Registrar las filas rechazadas y reenviar las fichas válidas. En un reintento, consultar por campaña y valoración las predicciones y rechazos existentes. La API confirma cada solicitud en Snowflake con inserciones de hasta 200 filas por sentencia, dentro de una transacción.

**Justificación**

`2023Q3` produjo 6.163 predicciones y 6 rechazos. Al ejecutar el trimestre por segunda vez, el total de nuevas predicciones fue cero. El informe del trimestre contabiliza también las fichas rechazadas. [Escritura de la API](../api/snowflake_db.py) · [Reproducción en Snowflake](../scripts/05_replay_snowflake.py)

## Deriva inducida

**Observación**

En `2024Q2`, los jugadores mayores de 30 años representan el 18,25 % de las 18.275 fichas históricas.

**Decisión**

Tomar una muestra de 4.569 fichas sin reemplazo y darle a cada valoración de un jugador mayor de 30 años diez veces el peso de selección de las demás. Usar la semilla 42 y guardar la intervención con los metadatos del lote.

**Justificación**

La muestra inducida tiene un 55,50 % de mayores de 30 años. En la muestra de control, seleccionada al azar con el mismo tamaño, la proporción fue del 18,43 %. [Generador del escenario](../scripts/05_preparar_escenarios.py)

## Resultados en Kestra y Snowflake

La campaña `a3fdd9ee349765234121` completó los doce trimestres con el champion v1. Snowflake confirmó 138.715 predicciones únicas y 327 rechazos en 139.042 solicitudes históricas. El escenario con deriva produjo 4.566 predicciones únicas y 3 rechazos. El reintento de `2023Q3` completó sin añadir filas a `PREDICCIONES`.

Al corte simulado del 12 de junio de 2026, 63.011 valoraciones tenían etiqueta definitiva y predicción. Las otras 72 etiquetas definitivas correspondían a fichas rechazadas. En las fichas evaluadas, la depreciación no alertada fue de 2.060 millones de euros con el modelo y 13.590 millones con la heurística, una reducción simulada del 84,84 %. [Conteos e ID de ejecución por trimestre](../outputs/csvs/05_lotes_kestra.csv)

| Cohorte de predicción | Valoraciones evaluadas | ROC-AUC |
| --- | ---: | ---: |
| 2023Q3 | 4.159 | 0,793 |
| 2023Q4 | 16.415 | 0,784 |
| 2024Q1 | 5.156 | 0,817 |
| 2024Q2 | 15.908 | 0,749 |
| 2024Q3 | 1.982 | 0,800 |
| 2024Q4 | 18.397 | 0,774 |
| 2025Q1 | 994 | 0,811 |

## Secuencia de trabajo

1. Separamos las fichas históricas en 12 trimestres y preparamos las entregas de etiquetas según su fecha de madurez.
2. Construimos el lote con deriva de edad en `2024Q2` y una muestra de control del mismo tamaño.
3. Cargamos los datos en Snowflake y conectamos Kestra con la API. El flujo registra los rechazos por categoría desconocida y vuelve a enviar las fichas válidas del bloque.
4. Ejecutamos `2023Q3` y lo repetimos para comprobar que el reintento no duplicaba predicciones.
5. Procesamos los demás trimestres y el lote con deriva. Cotejamos los conteos en Snowflake y calculamos el desempeño sobre las cohortes con etiquetas maduras en cada cierre.
