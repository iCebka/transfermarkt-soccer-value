# Ingesta de Transfermarkt

## Arranque local

Usa Docker Compose 2.24 o posterior. Copia [`.env.example`](../.env.example) a `.env` y configura `K_POSTGRES_PASSWORD`, `K_USER` y `K_PASSWORD`. Kestra pide un correo y una contraseña de al menos ocho caracteres con mayúscula, minúscula y número. `KESTRA_PORT` controla el puerto local. PostgreSQL guarda el estado de Kestra y Spark levanta un worker. [Autenticación de Kestra](https://kestra.io/docs/administrator-guide/basic-auth-troubleshooting)

```bash
docker compose build kestra
docker compose up -d --wait kestra
docker compose ps kestra kestra-db spark
```

El worker de Spark usa la imagen que construye Kestra. Desde **Flows** en Kestra, crea primero el flujo de ingesta y luego el de backfill con el contenido de sus YAML. El disparador de miércoles y sábado a las 08:00 de Guayaquil viene desactivado. Puedes ejecutar ambos flujos desde la interfaz. [Kestra](http://localhost:8080) · [Ingesta](../kestra/ingesta.yml) · [Backfill](../kestra/backfill.yml) · [Configuración de disparadores](https://kestra.io/docs/workflow-components/disabled)

## Primera ingesta

Configura `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE` y `SNOWFLAKE_DATABASE` en `.env`. Usa una base destinada a la ingesta. El flujo puede crear los objetos iniciales y reemplaza las tablas que publica. El rol debe poder cargar el stage, construir las capas y ejecutar `SWAP` sobre las tablas Bronze. Los esquemas predeterminados son `BRONZE`, `SILVER` y `GOLD`. Docker Compose aplica los cambios de `.env` al volver a ejecutar el comando de arranque.

Ejecuta `company.team.elt_football_it1` con `mode=refresh` y las doce fuentes predeterminadas. En **Outputs**, `dataset_base` entrega `05_dataset_base.csv` de 175 columnas. Spark publica esas columnas en `OBT_PLAYER_VALUATION` del esquema Gold configurado. `dataset_base_pset3` entrega la proyección histórica de 135 columnas. La OBT ampliada incluye los 40 insumos que necesita la adaptación local de 07. [Contrato de la OBT](../development-notes/10_integracion_obt.md)

Para un backfill, ejecuta `company.team.backfill_football_it1` con las fuentes y las dos fechas inclusivas. Las fuentes con fecha sustituyen el intervalo y las demás se vuelven a cargar completas. El flujo comparte la cola de la ingesta y reconstruye Silver, Gold y la OBT.

## Comprobación local de Spark

```bash
docker compose exec -T -w /workspace/project -e JAVA_HOME=/opt/java17 kestra \
  /opt/spark-venv/bin/python -m spark.verify_obt
```

La prueba cubre el objetivo y los agregados históricos con datos pequeños. Para reproducir la OBT desde un Gold archivado, `spark/obt_player_valuation.py` acepta `--gold-dir` y `--output-dir`.
