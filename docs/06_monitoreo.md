# Monitoreo

## Predicciones del servicio

El [arranque del servicio](../README.md#levantar-el-servicio-de-predicción) activa la vista **Servicio**. Consulta hasta 500 predicciones recientes en `PREDICCIONES`, en el SQLite de la API o en el esquema de auditoría de Snowflake. Excluye las filas con la marca de replay `pset3:` en `obt_snapshot`. Pulsa **Actualizar** para volver a consultar la tabla.

La tasa de revisión y el recuento de respaldos se calculan sobre las filas mostradas. El p95 usa el tiempo que mide la API antes de la escritura. Los rechazos HTTP, el PSI y el desempeño con etiquetas se consultan por campaña cuando el flujo de lotes ha registrado esas métricas.

## Arranque de la simulación

Restaura el `.env` local y prepara la referencia con el dataset y los pliegues congelados del PSet-3. El archivo generado contiene los cortes de PSI, una muestra de entrenamiento para KS y la referencia de ROC-AUC del champion v1.

```bash
python scripts/06_preparar_referencia.py ../pset-3
docker compose up -d --build --wait kestra tablero
```

Importa `reentrenamiento.yml`, `monitoreo.yml` y `produccion_lotes.yml` en ese orden. El flujo de producción llama al monitor cuando termina el lote y si falla durante la predicción. También puedes llamar al monitor directamente con `campana`, `escenario`, `lote`, `version` y `run_id` para medir una ejecución histórica ya registrada. [Monitor](../kestra/monitoreo.yml) · [Flujo de producción](../kestra/produccion_lotes.yml)

## Verificación con los lotes de 2024Q2

Con la campaña `a3fdd9ee349765234121`, ejecuta el monitor para `2024Q2` en `historico` y en `deriva_datos`. Usa la versión 1 y el `run_id` de la campaña. Solo el escenario inducido debería disparar `DERIVA_EDAD`. Kestra escribe las alertas en su log y el resumen en `SIMULACION.MONITOREO` de la base de ingesta.

Para medir la latencia y los errores HTTP, vuelve a preparar la campaña con una etiqueta nueva. Así se conservan las predicciones de la campaña original.

```bash
python scripts/05_replay_snowflake.py --env-file .env cargar \
  data/simulacion/campana/historico/manifest.json \
  data/simulacion/campana/escenarios/deriva_datos/manifest.json \
  --etiqueta monitor-01
AUDIT_BACKEND=snowflake docker compose up -d --wait api
```

Ejecuta la simulación con la nueva `campana` y los mismos datos, tal como indica la [guía del punto 5](05_simulacion.md). Las campañas previas muestran `sin_telemetria` para HTTP. El tablero en [localhost:8501](http://localhost:8501) consulta `MONITOREO` y muestra en **Alertas y reentrenamiento** la comparación pendiente o la resolución de cada solicitud. [Decisiones y comparaciones](../development-notes/06_monitoreo.md) · [Verificación del reentrenamiento](07_reentrenamiento.md)
