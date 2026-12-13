# 6. Monitoreo

## Deriva de entradas

**Observación**

Necesitábamos distinguir la intervención sobre `EDAD` del cambio habitual entre trimestres. Una regla de PSI mayor a 0,25 para cualquier variable habría señalado entre 9 y 28 de las 52 variables en todos los lotes históricos.

**Prueba y resultado**

Mantuvimos los cortes ajustados a las 279.306 filas de entrenamiento. Probamos el histórico y dos muestras de 2024Q2 del mismo tamaño. En los trimestres de 2018 a 2022, el PSI de edad llegó como máximo a 0,0894. En los 12 trimestres históricos, el máximo fue 0,0758.

| Escenario de 2024Q2 | Fichas | PSI de edad | KS de edad, D | Alerta de edad |
| --- | ---: | ---: | ---: | --- |
| Histórico | 18.275 | 0,00690 | 0,0300 | No |
| Control aleatorio | 4.569 | 0,00681 | 0,0315 | No |
| Deriva inducida | 4.569 | 0,67273 | 0,4005 | Sí |

**Decisión**

Emitir la alerta `DERIVA_EDAD` por lote cuando el PSI de esa variable supere 0,25. Mostrar el PSI de las 52 variables, incluidos los tres campos auxiliares, junto con faltantes, valores fuera del rango observado en entrenamiento y categorías desconocidas. Usar todas las fichas recibidas, incluidas las rechazadas.

**Justificación**

Los dos controles quedaron lejos del corte y el lote inducido lo superó. En el histórico de 2024Q2, KS obtuvo un valor p de 0,000072 con un D de 0,0300. El PSI permite decidir por magnitud del cambio. KS usa una muestra reproducible de hasta 8.192 filas de entrenamiento. Para chi-cuadrado agrupamos categorías con baja frecuencia esperada y registramos la prueba como ausente cuando queda información insuficiente. [Perfil de deriva](../monitoreo/deriva.py) · [Referencia de entrenamiento](../scripts/06_preparar_referencia.py) · [KS](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ks_2samp.html) · [Chi-cuadrado](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.chi2_contingency.html)

## Caída de desempeño

**Observación**

La primera liberación de etiquetas en 2024Q3 tuvo 44 fichas evaluadas y todas eran negativas. Faltaba una regla para distinguir un cierre con datos parciales de una cohorte que ya se puede juzgar.

**Prueba y resultado**

Los cuatro pliegues del champion v1 dan ROC-AUC promedio de 0,77113 y desviación muestral de 0,00738. Al aplicar el corte de dos desviaciones por debajo de la media, la cohorte histórica 2024Q2 cayó a 0,74914 y la siguiente volvió a 0,80030. En la prueba conceptual archivada, con las mismas entradas y resultados futuros modificados, seis cohortes quedaron por debajo del corte.

**Decisión**

Mostrar el desempeño parcial en cada cierre y evaluar la alerta cuando toda la cohorte haya completado la ventana de madurez. Exigir al menos 500 etiquetas y 50 casos por clase. Emitir `AUC_BAJO` con ROC-AUC inferior a 0,75637. Comparar la capacidad de revisión con la heurística sobre las fichas puntuadas.

**Justificación**

El cierre completo evita juzgar una cohorte con los primeros casos que maduran. El corte de CV sirve para revisar caídas. Una cohorte que lo cruza requiere verificar la fuente y las etiquetas antes de decidir si procede entrenar. [Desempeño por cohorte](05_simulacion_produccion.md#resultados-en-kestra-y-snowflake) · [Prueba de deriva conceptual](07_reentrenamiento.md#71-disparador)

| Entradas | Desempeño | Diagnóstico | Acción |
| --- | --- | --- | --- |
| Cambian | Se mantiene | Deriva de datos sin caída observada | Revisar composición y cobertura de la fuente. Continuar el seguimiento del modelo. |
| Cambian | Cae | Deriva de datos y caída de desempeño | Verificar los cambios de entrada y las etiquetas de esa cohorte. Evaluar reentrenamiento si la caída persiste. |
| Estables | Cae | Posible deriva conceptual | Auditar las etiquetas y revisar si cambió la relación entre las entradas y el resultado. Evaluar reentrenamiento si la caída persiste. |

La clasificación de una cohorte compara sus entradas con entrenamiento. Como todos los trimestres históricos tienen alguna variable con PSI superior a 0,25, una caída acompañada de ese cambio exige revisar si ambos hechos guardan relación. El experimento conceptual conserva las mismas fichas y cambia las etiquetas para aislar ese efecto.

## Telemetría, registro y tablero

**Observación**

El punto 5 guardaba una latencia calculada antes de escribir en Snowflake. Los rechazos se contaban por ficha. Necesitábamos medir la solicitud HTTP completa y conservar su estado aunque falle un bloque.

**Prueba y resultado**

En la prueba de un bloque con dos fichas y una categoría desconocida, se registró un intento HTTP 422 y dos fichas enviadas. En el Kestra de pruebas, el flujo llamó al monitor tras un lote exitoso y por la ruta de error tras un fallo simulado.

**Decisión**

Medir en el cliente del replay los intentos HTTP, su duración y los casos sin respuesta. Guardar métricas y alertas en `SIMULACION.MONITOREO`, con una fila por campaña, escenario, lote y corrida. Leer esa tabla desde Streamlit. Registrar las alertas nuevas en el log de Kestra.

**Justificación**

El p50, el p95 y las tasas de 4xx y 5xx usan intentos HTTP. La cobertura de predicción usa fichas únicas. Un reintento físico cuenta en la telemetría y la actualización por clave conserva un solo resumen del lote. [Medición del cliente](../scripts/05_replay_snowflake.py) · [Flujo de monitoreo](../kestra/monitoreo.yml) · [Tablero](../monitoreo/tablero.py)

| Alerta | Regla | Ventana | Severidad | Destinatario | Acción |
| --- | --- | --- | --- | --- | --- |
| `DERIVA_EDAD` | PSI de edad > 0,25 | Lote | Media | Datos | Revisar la composición y la cobertura de la fuente. |
| `AUC_BAJO` | ROC-AUC < 0,75637 | Cohorte madura evaluable | Alta | Modelado | Revisar etiquetas y deriva de la cohorte. |
| `CAPACIDAD` | Más revisiones que la heurística | Lote completo | Media | Fichajes | Revisar la carga frente al presupuesto. |
| `ERROR_HTTP` | Algún 5xx o intento sin respuesta | Lote | Alta | Servicio | Revisar los errores y la escritura de predicciones. |
| `LOTE_FALLIDO` | Ejecución del lote fallida | Lote | Alta | Servicio | Revisar el log y completar las fichas pendientes. |

La alerta `AUC_BAJO` se emite por una cohorte madura. El disparador por desempeño del punto 7 requiere dos cohortes trimestrales consecutivas bajo ese mismo corte. El backtest compara esa regla con las métricas alternativas y mantiene `DERIVA_EDAD` como aviso de calidad de datos. [Elección del disparador](07_reentrenamiento.md#71-disparador)

## Verificación local

Pasaron 37 pruebas. La comparación sobre los doce lotes históricos, el control y el lote inducido produjo una sola alerta de edad. Probamos las marcas de reentrenamiento del tablero con datos de prueba.

## Verificación en Kestra y Snowflake

La campaña `a3fdd9ee349765234121` dejó 13 filas en `MONITOREO`. Solo el lote inducido de 2024Q2 emitió `DERIVA_EDAD`, en la ejecución `4XX4aDFRpeZgLdIRYykUn9`. El reintento `1HaoTR8xBKEoLCMHKdgXlw` conservó una sola fila para ese lote y no volvió a emitir la alerta. Nueve trimestres históricos generaron `CAPACIDAD` al superar las revisiones de la heurística.

Al cierre de 2025Q3, Kestra registró `AUC_BAJO` para la cohorte histórica 2024Q2 con ROC-AUC de 0,74914. La alerta corresponde al trimestre en que terminaron de madurar sus etiquetas. [Evaluación por cohorte](#caída-de-desempeño)

La campaña instrumentada `54f887fc99bc99719219` completó los 13 lotes. Snowflake registró 248 solicitudes HTTP, con 185 respuestas 200 y 63 respuestas 422. No hubo 5xx ni solicitudes sin respuesta. Los resultados coincidieron con la campaña original, con 143.281 predicciones y 330 fichas rechazadas. En el lote inducido, el reintento `2bGlegKL5xyo36XX2T1pk6` conservó las nueve solicitudes y agregó cero predicciones. Streamlit leyó `MONITOREO` y mostró los percentiles de latencia y la alerta de ese lote.

| Lote | Solicitudes HTTP | HTTP 422 | Fichas rechazadas | p50 (s) | p95 (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2023Q3 histórico | 10 | 2 | 6 | 4,38 | 5,84 |
| 2024Q2 inducido | 9 | 3 | 3 | 5,74 | 7,21 |

## Secuencia de trabajo

1. Congelamos los cortes de PSI, las distribuciones y las métricas de CV con los artefactos del PSet-3.
2. Comparamos los trimestres originales, la muestra de control y el lote inducido. Fijamos la alerta de edad y el criterio de desempeño sobre cohortes maduras.
3. Medimos cada solicitud HTTP en el cliente del replay y conectamos el monitor al cierre del lote en Kestra, incluidas las ejecuciones fallidas.
4. Calculamos el monitoreo de la campaña original y repetimos el lote inducido para comprobar la escritura y la emisión de alertas.
5. Ejecutamos los 13 lotes con telemetría, cotejamos los conteos en Snowflake y comprobamos su lectura desde el tablero.
