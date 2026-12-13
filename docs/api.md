# Servicio de predicción

FastAPI usa el modelo y la política de MLflow según el [contrato](04_contrato_api.md). El registro restaurado y sus artefactos se mantienen fuera de Git.

## Arranque

Usa Docker Compose 2.24 o posterior desde la raíz. Si ya tienes una instancia local de la API en el puerto 8000 o de MLflow en el 5001, detén esos servicios antes de arrancar otra instancia. Cada proyecto Compose usa sus propios volúmenes.

1. Usa [`.env.example`](../.env.example) como plantilla para `.env` y configura `AUDIT_BACKEND=snowflake` si quieres enviar las predicciones a Snowflake. Docker Compose pasa a la API las variables declaradas en [`.env.api.example`](../.env.api.example). Un `.env.api` local puede sobrescribir esa configuración. Git ignora ambos archivos locales.
2. Prepara `../pset-3/mlflow/snapshot.tar.gz` y su suma de comprobación según la [guía de artefactos](reproducibilidad.md#obtener-los-artefactos-congelados).
3. Construye las imágenes y, si el registro está vacío, importa el snapshot con MLflow detenido. El script de importación usa `realpath` y `sha256sum`.

```bash
docker compose build mlflow api
bash scripts/import_mlflow.sh ../pset-3/mlflow/snapshot.tar.gz
docker compose up -d mlflow
curl -fsS --retry 10 --retry-all-errors http://localhost:5001/health
```

Para el registro inicial sin políticas, publica los tags de `champion` v1 y `challenger` v2. El comando monta el archivo de políticas y su CSV de evidencia.

```bash
docker compose run --rm --no-deps \
  -v "$PWD/config/politica_inicial.json:/tmp/politica_inicial.json:ro" \
  -v "$PWD/outputs/csvs/04_politica_individual_holdout.csv:/tmp/politica_holdout.csv:ro" \
  mlflow python scripts/04_publicar_politica.py --uri http://mlflow:5000 \
  --policy /tmp/politica_inicial.json --evidence /tmp/politica_holdout.csv --apply
```

Inicia la API y comprueba que `/modelo` muestre `respaldo=false`, el `run_id` y los dos umbrales.

```bash
docker compose up -d --wait api
curl -fsS http://localhost:8000/modelo
```

El registro interno usa http://mlflow:5000 y su interfaz local usa http://localhost:5001. Swagger está en http://localhost:8000/docs.

## Consultas

```bash
curl -fsS http://localhost:8000/salud
curl -fsS http://localhost:8000/modelo
curl -fsS -H 'Content-Type: application/json' -d @examples/jugador.json http://localhost:8000/predecir
curl -fsS -H 'Content-Type: application/json' -d @examples/plantilla.json http://localhost:8000/predecir/lote
```

Dentro de Compose usa http://api:8000. Envía las 49 columnas CORE originales y los cinco campos adicionales del contrato. Los conteos se envían como enteros JSON y los dos campos de minutos admiten `null`. Puedes incluir `obt_snapshot` para identificar el origen de la observación. El lote acepta entre 1 y 5000 valoraciones sin repetir jugador y fecha. Cada decisión es individual. La respuesta conserva el orden y utiliza la misma versión para todo el lote.

Con REFRESH_SECONDS=0 la API consulta champion en cada solicitud. Si el intervalo es positivo, la primera solicitud tras su vencimiento actualiza el modelo y la política. Cada solicitud conserva su versión hasta terminar. El hash policy_hash corresponde al texto UTF-8 del tag. El hash entrada_sha256 usa el JSON validado, claves ordenadas, separadores compactos y sin campos opcionales ausentes.

Si falta el modelo o la política, la API aplica la heurística de edad y minutos. El campo `error` indica el motivo. En ese modo, probabilidad, clase, score y umbrales quedan en `null`. Las categorías se comprueban contra el vocabulario cuando el modelo está disponible.

Para activar el respaldo manual, establece `FORCE_FALLBACK=true` en `.env`, o en `.env.api` si ese archivo fija el interruptor. Recrea solo la API con `docker compose up -d --no-build --no-deps --force-recreate api`. Comprueba en `/salud` que el motivo sea `respaldo_manual` y en `/predecir` que la respuesta use `modo=heuristica`. Para volver al champion, restablece `false`, repite el comando y comprueba la versión en `/modelo`.

## Auditoría y pruebas

SQLite guarda cada resultado en `/data/demo.db`. Para escribir directo en Snowflake, configura `AUDIT_BACKEND=snowflake` y las variables `SNOWFLAKE_*` en `.env`. `SNOWFLAKE_DATABASE_PREDICTIONS` tiene prioridad sobre la base general `SNOWFLAKE_DATABASE`. El esquema de predicciones se fija con `SNOWFLAKE_SCHEMA_PREDICTIONS` y por defecto es `PUBLIC`. Recrea la API para aplicar cambios en `.env`.

La primera predicción usa la tabla `PREDICCIONES` del esquema configurado. Si la tabla falta, la API ejecuta [el DDL del repositorio](../sql/predicciones.sql) con `CREATE TABLE IF NOT EXISTS` y vuelve a insertar la fila. La base y el esquema deben existir. El rol necesita acceso al warehouse, a la base y al esquema, y permiso de `INSERT` en la tabla. Para crearla también necesita `CREATE TABLE` en el esquema. Si ese permiso corresponde a otro rol, ese rol puede crear la tabla antes de arrancar. [Permisos de creación en Snowflake](https://docs.snowflake.com/en/sql-reference/sql/create-table#access-control-requirements)

`SALIDA` conserva el resultado completo. La latencia mide el tiempo hasta la decisión y excluye la escritura. Un error de auditoría devuelve 503. Las solicitudes inválidas devuelven 422. La [nota del punto 2](../development-notes/02_servicio_prediccion.md) contiene el ID verificado en Snowflake.

```bash
python -m pip install -r tests/requirements-api.txt
python -m pytest -q
```

La suite crea un registro temporal para probar el cambio de alias. Las pruebas del modelo cargan la copia exportada del champion v1 y reproducen el ROC-AUC sobre las 63.083 observaciones del holdout. El modelo y la muestra están en `tests/fixtures/`. La tolerancia absoluta de `1e-6` admite el redondeo a seis decimales. GitHub Actions construye la imagen y ejecuta la suite en cada push y pull request. [Decisiones de pruebas y CI](../development-notes/03_pruebas_ci.md)

En un registro local aislado, ejecuta `bash rollback.sh --local`. La demo usa los comandos de versionado para mover `champion` de 1 a 2 y volver a 1. Comprueba la versión, el `run_id`, el hash y los umbrales tanto en `/modelo` como en `/predecir`. El registro de los movimientos queda en `/mlflow/rollback-eventos.jsonl` dentro del volumen de MLflow. Si el proceso se interrumpe, confirma el alias antes de reanudar el servicio.
