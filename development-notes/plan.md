# Plan de cierre del PSet 4

El PSet 3 y las decisiones del equipo fijan el contrato. Se conservan la unidad jugador-fecha, `TARGET_CAIDA30_12M`, la ventana de 12 meses ±90 días, la OBT, las 49 variables CORE, la heurística y los modelos registrados. El PSet 2 refactorizado aporta la implementación de datos. Las observaciones de las versiones anteriores de los PSet 1 y 2 quedan fuera de los requisitos de esta refactorización por decisión del equipo. El [diagnóstico](diagnostico.md) conserva la evidencia previa y el alcance de la entrega.

## Primero, integrar la API y el registro

El equipo priorizó la evaluación individual y dejó Top-K en pausa. Las decisiones vigentes de este hito están en [Servicio de predicción](02_servicio_prediccion.md) y [Versionado y registro del modelo](04_versionado_modelo.md). La [comparación de umbrales](umbrales.md) conserva los resultados de ambas políticas.

1. Conservar los endpoints, la validación Pydantic, el registro de predicciones y el respaldo que cubren las pruebas. Concentrar en un solo módulo la resolución de `champion`, la carga de la versión concreta y la exposición del `run_id`. El cambio de alias se comprueba en `/modelo` y en la siguiente inferencia con la misma imagen. Mantener un solo comando de rollback para la demo.
2. Mantener una sola implementación de la política individual en la ruta operativa. `/predecir` devuelve probabilidad, clase y recomendación en la misma respuesta. La clase usa el umbral probabilístico y la revisión prioritaria usa el umbral de `probabilidad × valor actual`. Ambos vienen de la misma versión de MLflow que produjo la predicción. La simulación puede enviar bloques. Cada fila conserva la decisión que obtendría en una solicitud individual con esa versión. [Umbrales iniciales](../config/politica_inicial.json)
3. Ordenar el repositorio alrededor de `api/`, `src/`, `tests/` y un Compose, bajo la estructura de entrega `proyecto_final/`. Mantener `.github/workflows/` en la raíz Git. Hacer primero el ajuste funcional y después los movimientos que cambien rutas, mounts o imports, para comprobar las pruebas en cada paso. Tomar del laboratorio de la semana 12 la organización pequeña de servicio, registro y pruebas. Usar el target, el modelo, la política y los alias de este proyecto.

El primer hito usa los ejemplos, el modelo y el snapshot de MLflow disponibles. Incluye la paridad entre solicitudes individuales y en bloque, una entrada 422, la auditoría, el respaldo y el cambio de alias con rollback. El productor debe serializar los conteos como enteros y registrar los rechazos por categorías desconocidas al preparar la simulación. Los resultados deben identificar versión, `run_id` y umbrales aplicados.

### Verificación del primer hito

La API y los comandos de versionado comparten la validación de la política de MLflow. La API, la comparación de candidatos y el replay reutilizan el mismo cálculo de la decisión individual. El generador conserva como enteros los campos del esquema que lo requieren. El cambio de estructura de carpetas se reserva para integrar las capas de datos.

Pasaron 22 pruebas, incluida la métrica del holdout de 63.083 filas. Con los dos artefactos del snapshot y una API local se comprobó el rollback v1 → v2 → v1 por HTTP sin reiniciar el servicio, además de la paridad individual y por bloque, dos casos de 422 y la auditoría en SQLite. Las 139.042 filas regeneradas pasan Pydantic. En 327 filas el vocabulario del champion devuelve 422 para `COUNTRY_OF_BIRTH`. El replay de 2023Q3 reprodujo 919 revisiones sobre 6.169 solicitudes.

La API y MLflow arrancaron en Docker Compose con el snapshot restaurado. Se verificó una predicción por HTTP y se recuperó de SQLite por ID. En una segunda prueba se configuró la API para escribir directo en Snowflake y se recuperó la fila de `PREDICCIONES.PUBLIC.PREDICCIONES` por el ID de la respuesta. La carga periódica con Kestra queda como trabajo futuro. [Evidencia del punto 2](02_servicio_prediccion.md)

Los puntos 3 y 4 quedan verificados localmente. La suite carga el champion exportado, reproduce su métrica sobre el holdout, comprueba dos perfiles de negocio y prueba el rollback en un registro temporal. `ci.yml` construye la imagen y ejecuta las pruebas en cada push y pull request. Falta observar la primera ejecución en GitHub tras publicar los cambios. [Pruebas y CI](03_pruebas_ci.md) · [Versionado](04_versionado_modelo.md)

## Ingesta y simulación verificadas

Kestra, dbt y Spark ya comparten el Compose con MLflow y la API. La ingesta en Snowflake publicó la OBT de 175 columnas y el CSV descargado pasó la comparación con las etapas 05 a 08 del PSet-3. Queda incorporar la adaptación de 06 a 08 al ciclo local cuando se trasladen sus scripts y notebooks. [Integración de la OBT](10_integracion_obt.md)

El punto 5 completó doce trimestres históricos y un lote con deriva inducida. Kestra leyó de Snowflake, llamó a la API y evaluó las cohortes con etiquetas maduras al cierre simulado. [Simulación de producción](05_simulacion_produccion.md)

El punto 6 comprobó el flujo de monitoreo en Snowflake y Streamlit con una repetición instrumentada de los trece lotes. La alerta de edad apareció solo en el lote inducido. [Monitoreo](06_monitoreo.md)

El punto 8 auditó cobertura, desempeño y decisiones por mercado y rango de valor. Documentó los criterios de retirada y verificó el interruptor de respaldo por HTTP. [Ética operativa](08_etica_y_retirada.md)

Kestra ejecutó el reentrenamiento, comparó el candidato y recogió la decisión humana en la copia de MLflow. La regla de promoción bloqueó el cambio y se verificó el champion v1 por HTTP. [Demostración del punto 7](07_reentrenamiento.md#74-resultado-de-la-demostración)

El punto 9 incluye la comparación histórica de las tres estrategias, la carga de revisión y la resolución del reentrenamiento en la campaña conceptual. [Resultado de negocio](09_resultado_negocio.md)

## Verificación antes de publicar

En una copia con los archivos candidatos a subir, pasaron 39 pruebas, Compose validó la configuración con `.env.example` y se construyó la imagen de la API. La copia quedó fuera de los datos, credenciales y volúmenes de trabajo. A partir del paquete procesado de la release del PSet-3 con su SHA-256 verificado, se generaron la referencia de 279.306 filas de entrenamiento y los doce lotes de replay, con 139.042 solicitudes y 63.083 etiquetas definitivas. [Cómo reproducir la verificación](../docs/reproducibilidad.md)

## Trabajo pendiente

1. Verificar CI con el primer push de `model-versioning`. Después del merge, comprobar CI en `main`, la publicación por SHA en GHCR y el arranque de Compose con la imagen publicada. [Despliegue continuo](../docs/07_reentrenamiento.md#consumir-la-imagen-del-commit-probado)
2. Integrar las etapas locales desde el CSV de una OBT nueva, incorporar los notebooks ejecutados y preparar los cinco CSV y los diagramas de entrega. Demostrar la trazabilidad desde una fila de `PREDICCIONES` hasta la corrida, la OBT de entrenamiento y sus fuentes Gold. Incorporar el pitch original al historial y contrastar las observaciones formales de entregas anteriores con los cambios. [Reproducción](../docs/reproducibilidad.md) · [Cambios](../docs/cambios.md)
3. Preparar el memo técnico, la presentación y el video con los resultados del punto 9. El video pide mostrar el cambio de modelo tras la aprobación. La campaña realizada aporta evidencia de un rechazo por el criterio de promoción y el ensayo de rollback aporta evidencia del cambio de versión. Queda grabar un caso de promoción aceptada en un registro aislado. [Resultado de negocio](09_resultado_negocio.md) · [Demostración registrada](07_reentrenamiento.md#74-resultado-de-la-demostración)
