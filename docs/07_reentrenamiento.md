# Reentrenamiento y publicación de la API

## Preparar la demostración

La campaña conceptual usa sus propias etiquetas en Snowflake y la API de prueba en el puerto 8002. Su registro está en el puerto 5002 y usa un volumen separado. El restaurador verifica el hash y exige un volumen vacío. Con las dependencias del proyecto instaladas y el `.env` local configurado, prepara el dataset y la referencia.

```bash
mkdir -p data/reentrenamiento
cp ../pset-3/data/processed/{08_dataset_modelo.csv,09_protocolo.json} data/reentrenamiento/
python scripts/06_preparar_referencia.py ../pset-3
docker compose build kestra mlflow api tablero
docker compose --profile reentrenamiento-demo create --no-build mlflow-demo
bash scripts/import_mlflow.sh ../pset-3/mlflow/snapshot.tar.gz mlflow-demo
docker compose --profile reentrenamiento-demo up -d --no-build --wait kestra tablero mlflow-demo api-demo
python scripts/04_publicar_politica.py --uri http://localhost:5002 --apply
```

Comprueba el champion con `GET /modelo` en el puerto 8002. Importa `reentrenamiento.yml`, `monitoreo.yml` y `produccion_lotes.yml` en ese orden. Carga el manifiesto conceptual generado según la guía del punto 5 y ejecuta sus lotes de 2023Q3 a 2025Q1. Usa el identificador de campaña de la carga y el `run_id` de la API de prueba.

```bash
python scripts/05_replay_snowflake.py --env-file .env cargar \
  data/simulacion/campana/escenarios/deriva_concepto/manifest.json \
  --etiqueta demo-reentrenamiento-v1
```

Las dos cohortes maduras bajo el corte generan una solicitud. El monitor lanza `reentrenamiento` como subflujo asíncrono y registra el identificador de origen. Queda programado el cierre del 30 de junio a las 08:00 de Guayaquil. Para usar el registro operativo se requiere habilitar `REENTRENAR_ACTIVO=true` en Kestra. El equipo puede habilitar el disparador de calendario cuando el flujo pase a operación. La demostración mantiene esas opciones deshabilitadas. [Preparación de lotes](05_simulacion.md) · [Regla del disparador](../development-notes/07_reentrenamiento.md#71-disparador)

## Revisar la comparación

En Kestra, abre **Executions**, busca el flujo `company.team.reentrenamiento` y abre una ejecución en estado **PAUSED**. En la tarea `comparar_modelos` consulta **Logs** o descarga `comparacion.md` desde **Input/Output**. El informe muestra la cohorte, las pérdidas omitidas, el número de revisiones y cada condición de promoción. En [Streamlit](http://localhost:8501), selecciona la campaña conceptual y abre **Alertas y reentrenamiento** para consultar el mismo estado y las cifras.

En la ejecución pausada, pulsa **Resume**. Completa la resolución, tu nombre y el motivo. El flujo comprueba las identidades en MLflow y solo cambia el alias en una aprobación elegible. Al terminar, `resolucion.json` identifica la versión antes y después y la versión confirmada por HTTP. Kestra aporta la cuenta y la hora de reanudación cuando están disponibles. [Pausa en Kestra 1.3.37](https://kestra.work/plugins/core/flow/io.kestra.plugin.core.flow.pause)

## Consultar el historial

```sql
SELECT SOLICITUD, EVENTO, FECHA_UTC, DETALLE
FROM SIMULACION.EVENTOS_REENTRENAMIENTO
WHERE SOLICITUD = '<id de solicitud>'
ORDER BY FECHA_UTC;
```

La fecha UTC corresponde al evento operativo. El cierre simulado, la cohorte reservada y los identificadores de Kestra y MLflow se conservan en el detalle. Se registra un evento por fase de la solicitud. Los reintentos recuperan la corrida y la comparación con la misma identidad. Si se promueve en la copia, `previous_champion` permite revertir allí con el gestor de versionado apuntando al puerto 5002. [Gestor de versionado](../scripts/04_gestion_versiones.py)

## Consumir la imagen del commit probado

`cd.yml` se ejecuta después de un push a `main` que pasó CI. Publica en GHCR la imagen del mismo SHA y deja su referencia en el resumen del workflow. Con MLflow en marcha y la política activa, copia la etiqueta exacta a `API_IMAGE` y recrea la API con esa imagen.

```bash
export API_IMAGE='ghcr.io/<propietario>/<repositorio>/api:<sha>'
docker compose pull api
docker compose up -d --no-build --no-deps --wait api
curl -fsS http://localhost:8000/modelo
```

La imagen verificada en esta entrega corresponde a `linux/amd64`. La promoción del modelo exige evidencia de desempeño y una decisión humana en Kestra. [Evidencia del despliegue](../development-notes/07_reentrenamiento.md#73-publicación-de-la-imagen) · [Publicación en GHCR](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images)
