# 7. Reentrenamiento y despliegue continuo

## Estado al iniciar

Los puntos 2, 4 y 5 tienen evidencia en la infraestructura local y Snowflake. El punto 3 tiene CI configurada. Falta la primera ejecución en GitHub. El punto 6 registró métricas y alertas para 13 lotes instrumentados. El tablero mostró sus primeras marcas de reentrenamiento con datos de prueba. La demostración de 7.4 añadió una marca de una ejecución completa. [Plan de cierre](plan.md) · [Verificación de monitoreo](06_monitoreo.md#verificación-en-kestra-y-snowflake)

El punto 1 explica por qué el equipo consulta el riesgo al abrir una ficha y cuándo convendría una entrega por lotes. Usa los volúmenes del replay y el calendario de la ingesta. [Requisito de servicio](../README.md#patrón-de-despliegue) · [Simulación](05_simulacion_produccion.md)

El punto 2 aplica los umbrales individuales acordados en el PSet-4. La sustitución de Top-K ya está justificada en las notas y queda trasladarla a `docs/cambios.md` para la entrega. [Comparación de políticas](umbrales.md)

## 7.1 Disparador

**Observación**

El histórico de Kestra registró un ROC-AUC de 0,749137 en 2024Q2 y de 0,80030 en la cohorte siguiente. Necesitábamos medir qué reglas distinguen esa caída aislada de un deterioro persistente. También queríamos comprobar si la reducción monetaria y el exceso de revisiones servían para decidir cuándo volver a entrenar. [Evidencia de la campaña](05_simulacion_produccion.md#resultados-en-kestra-y-snowflake)

**Prueba y resultados**

Recalculamos las métricas del champion v1 con las predicciones archivadas, unidas a las etiquetas por jugador y fecha. Verificamos los hashes, la identidad del modelo y la madurez de cada etiqueta. En cada escenario quedaron seis cohortes completamente maduras y evaluables hasta el 12 de junio de 2026. El histórico local puntúa algunas fichas que la API real rechazó por vocabulario. La cohorte 2024Q2 tuvo 15.920 fichas evaluables y AUC de 0,749139 en el cálculo local, frente a 15.908 y 0,749137 en Kestra.

Usamos cuatro pliegues temporales del champion. Para el indicador económico recuperamos los pliegues con el mismo umbral individual del servicio. Probamos umbrales a 1, 1,5, 2, 2,5 y 3 desviaciones estándar muestrales de la media, con rachas de uno, dos y tres trimestres. Para Brier cruzar el umbral significa subir. En las demás métricas significa bajar. También probamos el exceso de revisiones de la heurística y el corte exploratorio de 50 % de reducción monetaria. Ese corte corresponde al indicador simulado en euros. El objetivo original del PSet-1 mide transferencias desfavorables. [Pliegues técnicos](https://github.com/iCebka/pset-3/blob/pset3-v1.0.0/outputs/csvs/14_folds.csv) · [Pliegues económicos](../outputs/csvs/04_umbrales_folds.csv) · [Objetivo de negocio y proxy](https://github.com/iCebka/pset-3/blob/pset3-v1.0.0/docs/09_pipeline_validacion.md)

| Indicador | Media CV | Desv. muestral | Corte a dos desviaciones |
| --- | ---: | ---: | ---: |
| ROC-AUC | 0,771129 | 0,007381 | < 0,756367230 |
| Average Precision | 0,511942 | 0,034324 | < 0,443293747 |
| Brier | 0,146350 | 0,013530 | > 0,173410469 |
| Reducción monetaria frente a la heurística | 80,5110 % | 2,6248 pp | < 75,261439 % |

Primer cierre que habría solicitado reentrenamiento con dos cohortes consecutivas.

| Regla | Histórico | Control aleatorio | Deriva de edad | Deriva conceptual |
| --- | --- | --- | --- | --- |
| ROC-AUC | Sin disparo | Sin disparo | Sin disparo | 2025-03-31 |
| Average Precision | Sin disparo | Sin disparo | Sin disparo | Sin disparo |
| Brier | Sin disparo | Sin disparo | Sin disparo | 2025-03-31 |
| Reducción monetaria < 75,26 % | Sin disparo | Sin disparo | 2025-12-31 | Sin disparo |
| Reducción monetaria < 50 % | Sin disparo | Sin disparo | Sin disparo | Sin disparo |
| Revisiones por encima de la heurística | 2025-03-31 | 2025-03-31 | 2025-03-31 | 2025-03-31 |

Con una sola cohorte bajo el corte de ROC-AUC se habría disparado el 30 de septiembre de 2025 en el histórico y en el control aleatorio, con AUC de 0,749139 y 0,747979. Tres cohortes habrían retrasado la señal conceptual al 30 de junio de 2025. Con dos, las cohortes inducidas 2023Q3 y 2023Q4 dieron **0,655739** y **0,650640**, con **4.161** y **16.437** etiquetas definitivas. Sus reducciones monetarias fueron 62,98 % y 86,42 %. El lote de edad 2024Q2 dio AUC de **0,768943**, Brier de **0,183308** y reducción monetaria de **70,96 %**.

Para probar sensibilidad, redujimos el valor futuro en 10 %, 20 %, 35 % y 50 % sobre el mismo subconjunto de jóvenes del escenario conceptual archivado. Conservamos las entradas, las probabilidades y las fechas de madurez. Recalculamos el target original tras cada intervención. Aplicamos cada intensidad en todos los trimestres y solo en 2023Q4 para comprobar que un choque aislado no iniciara otra corrida. [Generador original](../scripts/05_preparar_escenarios.py)

| Reducción inducida del valor futuro | AUC 2023Q3 con choque persistente | AUC 2023Q4 con choque persistente | Primer disparo por AUC | Primer disparo por Brier |
| ---: | ---: | ---: | --- | --- |
| 10 % | 0,782152 | 0,772987 | Sin disparo | Sin disparo |
| 20 % | 0,770024 | 0,754773 | Sin disparo | Sin disparo |
| 35 % | 0,685060 | 0,691379 | 2025-03-31 | 2025-06-30 |
| 50 % | 0,655739 | 0,650640 | 2025-03-31 | 2025-03-31 |

Ninguna intervención aislada disparó la regla de dos cohortes por AUC. En el choque persistente del 20 %, tres cohortes cruzaron el corte de dos desviaciones y quedaron separadas por recuperaciones. Con dos cohortes consecutivas, la primera fecha del escenario conceptual y la ausencia de disparos en los controles se mantuvieron para los cinco cortes de AUC probados. Seis cohortes maduras y un mecanismo sintético de deterioro limitan las conclusiones sobre otros tipos de deriva.

**Decisión**

Solicitar reentrenamiento cuando el champion tenga dos trimestres consecutivos completamente maduros y evaluables con ROC-AUC inferior a la media de su CV menos dos desviaciones estándar muestrales. Para v1, el límite es **0,756367230455662**. Cada trimestre requiere 500 etiquetas definitivas y al menos 50 por clase. Una recuperación, un trimestre insuficiente o ausente, o un cambio de versión reinician la racha. Una solicitud en evaluación impide duplicar corridas para el mismo deterioro. `AUC_BAJO` queda como alerta por cohorte en 6.3. `DERIVA_EDAD` sigue abriendo una revisión de datos.

Programar una revisión anual el **30 de junio** como cierre común de temporada. Iniciar una corrida si hay cohortes nuevas con etiquetas definitivas y una ventana que permita reservar la más reciente para comparar. En el replay, el cierre de 2024 habría omitido el entrenamiento por falta de cohortes maduras. El cierre de 2025 disponía de 2023Q3, 2023Q4 y 2024Q1. El 30 de junio de 2026 queda fuera del snapshot.

**Justificación**

El AUC conserva la métrica primaria del PSet-3, distingue el deterioro persistente en el replay y detecta el choque de 35 % un trimestre antes que Brier. La reducción monetaria y la capacidad siguen decidiendo la promoción. Usarlas como disparador confundía cambios de composición o de carga con deterioro del ranking en estos experimentos. La revisión anual permite considerar un nuevo modelo aunque el deterioro observado sea gradual o intermitente. [Criterios de desempeño](06_monitoreo.md#caída-de-desempeño) · [Regla de promoción](04_versionado_modelo.md#criterio-de-promoción)

**Reproducción**

Desde el repositorio, con los manifiestos, resultados y predicciones archivados del punto 5, ejecutar `python scripts/07_evaluar_disparadores.py ../pset-3`. El comando guarda los pliegues, cortes, resultados por cohorte, grilla de reglas y evaluación de calendario en `data/simulacion/disparadores/`. [Evaluador](../scripts/07_evaluar_disparadores.py)

## 7.2 Flujo y control de la promoción

**Decisión.** Kestra genera un ID por solicitud y registra la detección, el entrenamiento, la comparación, la decisión y la verificación en Snowflake. El primer ensayo restaura un snapshot verificado en un volumen separado. El registro activo requiere habilitación explícita. El calendario de cierre de temporada quedó configurado y deshabilitado durante la demostración. [Flujo](../kestra/reentrenamiento.yml) · [Guía de operación](../docs/07_reentrenamiento.md)

**Justificación.** El ID conserva el vínculo con la campaña y con la ejecución de origen. El pipeline reutiliza `src/pipeline.py`, los hiperparámetros efectivos y la política individual del champion. Las filas de entrenamiento tienen etiqueta definitiva antes del inicio de la cohorte reservada. El informe de comparación registra el hash de la reserva. La pausa recoge una decisión y un motivo, y la promoción exige además que el informe cumpla la regla económica y de capacidad. El flujo verifica el modelo en servicio por HTTP. [Preparación del entrenamiento](../src/reentrenar.py) · [Regla de promoción](04_versionado_modelo.md#criterio-de-promoción)

## 7.3 Publicación de la imagen

**Observación**

El push a `main` del commit `afe1517d8699eafae94575e899fbaeaae7ca38741d8ed68bb217150a0800fe3a` construyó la API y pasó las 39 pruebas. CD publicó la imagen de ese commit en GHCR. El digest que anunció el workflow coincidió con el del registro y el de la imagen que ejecutó Compose, `sha256:785e3f0a76377605e504f7568d476b1216c54598be26199ddf5948b4aa6498d8`. El manifiesto se pudo consultar sin credenciales de Docker y contiene una imagen ejecutable `linux/amd64`. [CI en main](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49148084703) · [Publicación en GHCR](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49148349771)

**Decisión**

Desplegar la etiqueta por SHA mediante `API_IMAGE` y arrancar la API con `--no-build`. Para comprobar este despliegue se restauró el snapshot de MLflow en un proyecto Compose temporal y se configuró SQLite para la auditoría. [Comandos de arranque](../docs/07_reentrenamiento.md#consumir-la-imagen-del-commit-probado)

**Justificación**

Se comprobó la etiqueta OCI de revisión dentro del contenedor. Cuando `/salud` indicó que el modelo estaba listo, `/modelo` devolvió `champion` v1 con la corrida `f988a574d9204765bbd1e7432ac5810f`. Una predicción válida devolvió `0,3147077332` y recomendó priorizar la revisión. Se recuperó la fila `f2b29c56-776a-43ad-be26-87eef59077e1` de `PREDICCIONES` en SQLite con esa misma versión y corrida. Una entrada vacía devolvió HTTP 422.

## 7.4 Resultado de la demostración

La campaña conceptual `7f58d5ad36bfafb54021` reprodujo siete lotes con champion v1. Al cierre simulado del 31 de marzo de 2025, la segunda cohorte madura bajo el corte generó la solicitud `565bb6382b581640366d9c2f`. Las cohortes 2023Q3 y 2023Q4 tuvieron ROC-AUC de **0,655951** y **0,650452** en el replay por API. El candidato se ajustó con **379.829** filas históricas y se comparó sobre **16.437** etiquetas definitivas de 2023Q4. La reserva se puntuó por ambos modelos fuera de línea con el mismo conjunto. En el replay HTTP, 22 de esas valoraciones etiquetadas habían sido rechazadas por vocabulario.

| Procedimiento | ROC-AUC | Depreciación sin alertar (EUR) | Revisiones |
| --- | ---: | ---: | ---: |
| Champion v1 | 0,650640 | 951.907.500 | 4.873 |
| Challenger v3 | 0,650028 | 951.732.500 | 4.881 |
| Heurística | — | 7.011.442.500 | 3.542 |

El challenger mejoró **0,002496 puntos porcentuales** frente al champion. El margen exigido era de **2,6248 puntos**. También excedió los dos límites de revisión. La persona que revisó el informe seleccionó **aprobar** en Kestra. El flujo registró la decisión y bloqueó la promoción al reevaluar la regla. Confirmamos por HTTP que la copia siguió sirviendo v1, con el mismo modelo y política que la API activa. [Comparación exacta](../outputs/csvs/07_comparacion_demo.csv)

| Hora UTC del 13 de diciembre de 2026 | Evidencia |
| --- | --- |
| 14:19:26 | El monitor detectó la racha y generó la solicitud. |
| 14:19:31 | Kestra recibió la solicitud y arrancó el subflujo. El primer intento falló al serializar el artefacto, antes de registrar una versión. |
| 14:22:48 | El reintento con el mismo ID registró v3 en la copia. Se acotaron los tipos de serialización al pipeline generado por el proyecto. |
| 14:22:50 | Se guardó la comparación y la ejecución `45OeO0pDdYLCsGH5AwCMzK` quedó en pausa. |
| 14:24:23 | Kestra registró la reanudación. El formulario guardó el nombre declarado, la decisión y el motivo. La autenticación local no expuso una cuenta verificable en esta salida. |
| 14:24:29 | Quedó registrada la comprobación por HTTP del champion v1. |

Streamlit mostró el estado pendiente y las cifras de ambos modelos mientras Kestra estaba en pausa. El artefacto v3 cargó en la imagen de la API con la firma CORE esperada. Como la promoción quedó bloqueada, las siguientes predicciones de la copia siguen correspondiendo a v1. [Historial exportado](../outputs/csvs/07_eventos_demo.csv) · [Resultado de negocio](09_resultado_negocio.md#reentrenamiento-y-siguientes-pasos)
