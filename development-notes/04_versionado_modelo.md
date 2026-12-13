# 4. Versionado y registro del modelo

## Registro de partida

**Observación**

El PSet 3 cerró con 142 corridas, Random Forest CORE #23 como `champion` y HistGradientBoosting CORE como `challenger`.

**Decisión**

Restaurar el snapshot del Registry de MLflow en un entorno independiente. Usar Random Forest v1 e HistGradientBoosting v2 como versiones iniciales y conservar sus corridas originales.

**Justificación**

La restauración mantiene el vínculo con el entrenamiento y permite probar cambios de alias sobre una copia del registro. [Procedimiento de restauración](../scripts/import_mlflow.sh)

## Política por versión

**Observación**

Los umbrales individuales del PSet 4 se calibraron con las predicciones fuera de muestra de 2018 a 2021. En el holdout, el umbral económico de v1 redujo 84,84 % la depreciación no alertada frente a la heurística, con 23,78 % más revisiones.

**Decisión**

Publicar los umbrales y la variación de validación cruzada en el tag `pset4.individual_policy_v1` de cada versión. El corte de v1 es 0,291935 para la clase y 416.289,57 EUR para el score de revisión. La API y los comandos de versionado leen y validan el mismo tag. Mantener la calibración de partida y medir el exceso de revisiones por período.

**Justificación**

El modelo y su política se recuperan juntos al activar una versión. El exceso observado se puede medir sin reajustar el corte con datos del holdout. [Calibración y comparación](umbrales.md) · [Umbrales completos](../config/politica_inicial.json)

## Criterio de promoción

**Observación**

En la comparación inicial, v2 mejoró la reducción de depreciación no alertada en 0,24 puntos porcentuales y superó la carga permitida. La desviación estándar de esa métrica entre los pliegues del champion es de 2,62 puntos porcentuales.

**Decisión**

Evaluar champion y challenger en la misma cohorte madura y reservada. Para promover, exigir una mejora mayor a una desviación estándar del champion, una carga que no supere a la heurística ni al champion y aprobación humana. Se registró el rechazo de v2 en la comparación inicial.

**Justificación**

La comparación exige una mejora por encima de la variación histórica y evita obtenerla a costa de ampliar la lista de revisión. La pausa de aprobación del flujo de reentrenamiento se integra en el punto 7. [Comparación inicial y movimientos](../outputs/versionado/eventos.jsonl) · [Regla de promoción](../scripts/04_gestion_versiones.py)

## Rollback y trazabilidad

**Observación**

Un cambio de `champion` puede afectar la probabilidad, la clase y la recomendación de las siguientes solicitudes.

**Decisión**

Guardar la versión reemplazada en `previous_champion` y restaurarla moviendo `champion`. Registrar el actor, el motivo y las versiones involucradas. Guardar en cada predicción la versión que realmente atendió la solicitud, su `run_id` y el hash de su política.

**Justificación**

La prueba v1 → v2 → v1 en Docker Compose confirmó por HTTP que `/modelo` y `/predecir` tomaron conjuntamente el artefacto y los umbrales de cada versión, sin reiniciar la API. La predicción de prueba consultada por ID en Snowflake conservó la versión 1 y el `run_id` del Random Forest. [Comando de demostración](../rollback.sh) · [Evidencia en Snowflake](02_servicio_prediccion.md#verificación-en-snowflake)

La suite repite los comandos de activación y rollback contra un Registry SQLite temporal. Verifica la versión y la política por HTTP, además de los eventos de solicitud y aplicación. Hay pruebas separadas para el margen de promoción y los límites de revisiones. [Integración con el Registry](../tests/test_api.py) · [Criterios de promoción](../tests/test_versionado.py)

## Secuencia de trabajo

1. Restauramos el registro de MLflow del PSet-3 con Random Forest v1 e HistGradientBoosting v2.
2. Publicamos la política individual como un tag de cada versión. Comparamos ambas versiones con la regla de promoción y registramos el rechazo inicial de v2.
3. Movimos el alias de v1 a v2 para la prueba y lo devolvimos a v1. En cada cambio, verificamos por HTTP el modelo y los umbrales activos.
4. Consultamos la predicción de prueba en Snowflake para comprobar que conservaba la versión y el `run_id` que devolvió la API.
