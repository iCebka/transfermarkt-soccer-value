# Simulación de producción

El histórico usa las valoraciones posteriores al corte del entrenamiento, desde julio de 2023 hasta el cierre del snapshot en junio de 2026. Se toma el dataset de 08 y su protocolo congelado del PSet-3. Cada trimestre simula tráfico para el champion v1. [Preparación de lotes](../scripts/05_preparar_lotes.py)

## Preparación

Con el `.env` configurado, arranca Kestra y restaura el registro de MLflow según las guías de [ingesta](ingesta.md) y [API](api.md). Para la simulación, la API necesita guardar en Snowflake.

```bash
AUDIT_BACKEND=snowflake docker compose up -d --build --wait api kestra
python scripts/05_preparar_lotes.py ../pset-3 --out data/simulacion/campana/historico \
  --report data/simulacion/campana/lotes.csv
python scripts/05_preparar_escenarios.py --source data/simulacion/campana/historico/manifest.json \
  --out data/simulacion/campana/escenarios --reports data/simulacion/campana
python scripts/05_replay_snowflake.py --env-file .env cargar \
  data/simulacion/campana/historico/manifest.json \
  data/simulacion/campana/escenarios/deriva_datos/manifest.json
```

La carga imprime el identificador de campaña y guarda los insumos en `SIMULACION.LOTES`, `SIMULACION.ENTRADAS` y `SIMULACION.ETIQUETAS`, dentro de la base de ingesta. La carpeta `../pset-3` debe tener los artefactos procesados del PSet-3 y su protocolo 09. El cliente local requiere las dependencias de prueba de la API y `python-dotenv`.

## Ejecución

Prepara la referencia del champion e importa `reentrenamiento.yml`, `monitoreo.yml` y `produccion_lotes.yml` en ese orden. Usa el identificador que devolvió la carga como `campana` y toma `version` y `run_id` de `/modelo`. Ejecuta el escenario `historico` con un `lote` por trimestre, desde `2023Q3` hasta `2026Q2`. Para la intervención, ejecuta `2024Q2` con `escenario=deriva_datos`. [Preparación del monitoreo](06_monitoreo.md) · [Flujo de simulación](../kestra/produccion_lotes.yml)

Kestra lee las fichas de Snowflake y llama a la API. Las predicciones quedan en `PREDICCIONES` y los rechazos por categorías desconocidas en `SIMULACION.RECHAZOS`. Un reintento recupera ambos resultados antes de enviar fichas pendientes. El campo `obt_snapshot` identifica el CSV, la campaña y el escenario.

El archivo `resumen.json` contiene el conteo de solicitudes, predicciones y rechazos, además del desempeño por cohorte con las etiquetas maduras al cierre simulado. Las métricas se calculan sobre las observaciones con etiqueta definitiva y predicción válida. La reducción de depreciación no alertada compara el modelo con la heurística sobre esas mismas filas. [Resultados de la campaña](../development-notes/05_simulacion_produccion.md)
