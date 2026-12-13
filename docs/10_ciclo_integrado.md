# Ejecutar el ciclo integrado

Para ejecutar la ruta completa desde un clon, usa `python scripts/10_end_to_end.py` después de preparar `.env`. Ese comando arranca Compose, importa los flujos, prepara el registro y deja el enlace a la revisión humana. Los pasos siguientes sirven para repetir una etapa concreta o trabajar con una OBT archivada. [Arranque de la entrega](../README.md#ejecutar-el-proyecto-completo)

## De la fuente al registro

Levanta Kestra según la guía de ingesta e importa los flujos del repositorio. Para una ingesta nueva, Kestra publica Bronze, Silver y Gold y Spark entrega `dataset_base` y `linaje_obt`. El manifiesto registra el corte de los datos, el SHA-256 del CSV y las tablas Gold consultadas en un mismo instante de Snowflake. Time Travel conserva ese acceso según la retención de la cuenta. Guarda el CSV y su manifiesto como un par. [Ingesta](ingesta.md) · [Snowflake Time Travel](https://docs.snowflake.com/en/sql-reference/constructs/at-before)

Con `.env` configurado y MLflow disponible, ejecuta lo siguiente desde la raíz. `--lanzar-ingesta` solicita un refresh de las tablas configuradas en Snowflake. Si ya tienes la OBT, usa `--ejecucion ID` para descargarla de Kestra, o `--obt RUTA --origen MANIFIESTO` para leer los archivos locales. Los CSV antiguos sin manifiesto requieren `--snapshot AAAA-MM-DD`.

```bash
python scripts/10_ejecutar_ciclo.py --lanzar-ingesta \
  --salida data/processed/ciclo_01 --preparar-replay \
  --mlflow-uri http://localhost:5001 --registrar-como transfermarkt-integracion
```

La primera ejecución guarda el ID de Kestra. Al repetir el comando con la misma ruta, reutiliza la descarga, comprueba los hashes de las etapas terminadas y continúa. Cambia `--salida` para iniciar otra ingesta. Usa `--solo-preparar` para detenerte tras la preparación y `--intermedios` para guardar los CSV de 06 y 07. `--corte` fija el comienzo del holdout y por omisión conserva el corte histórico del 1 de julio de 2023.

El proceso local lee la OBT, depura altura y edad, calcula características retrospectivas y aplica la selección del PSet-3. La EDA escribe exclusiones, cobertura, prevalencia por segmento y perfiles del conjunto de desarrollo. El protocolo genera las particiones con purga por maduración. Después se ajustan los dos finalistas con los hiperparámetros aprobados. Con `--mlflow-uri` se registran corridas, firmas, protocolo y linaje. `--registrar-como` crea versiones sin mover alias.

## Reproducir el experimento congelado

Obtén el paquete procesado del [tag del PSet-3](reproducibilidad.md#obtener-los-artefactos-congelados). Para la OBT puedes reutilizar la salida de la ejecución `62MWDJNA8d2cP1lBEzbcS7` si aún está disponible en Kestra, o generarla desde los Gold archivados con Spark. En el segundo caso, monta la carpeta Gold en el contenedor como solo lectura y conserva la carpeta de salida en el host. El comando de Spark con `--gold-dir` está en la [guía de ingesta](ingesta.md#comprobación-local-de-spark).

```bash
python scripts/10_ejecutar_ciclo.py \
  --obt data/processed/obt/05_dataset_base.csv \
  --origen data/processed/obt/05_linaje_obt.json \
  --referencia ../pset-3/data/processed/09_protocolo.json \
  --verificar-champion --preparar-replay --salida data/processed/pset3_regenerado
```

Para el CSV descargado de la ejecución histórica, usa [el manifiesto correspondiente](../config/obt_pset3_origen.json). La referencia se lee después de generar el dataset y sus particiones. Deben coincidir los tres SHA-256 del protocolo y el ROC-AUC del champion exportado sobre las 63.083 filas del holdout. Para una OBT nueva, omite `--referencia` y `--verificar-champion`.

## Continuar con la operación

La [guía de la API](api.md) sirve el champion del registro. Configura Snowflake para auditoría, prepara la referencia del monitor e importa los flujos de reentrenamiento, monitoreo y lotes. En la corrida integrada, `--preparar-replay` solo genera los manifiestos. `--ejecutar-replay` añade la carga en Snowflake y lanza en orden los lotes de Kestra. Usa `--escenario RUTA` para añadir un manifiesto de deriva del mismo dataset y `--etiqueta-campana` para distinguir un ensayo. El flujo de lotes llama al monitor y este solicita el reentrenamiento cuando se cumple la regla. Si llega una revisión humana, se atiende en Kestra. [Simulación](05_simulacion.md) · [Monitoreo](06_monitoreo.md) · [Reentrenamiento](07_reentrenamiento.md)

## Evidencia y notebooks

Los [notebooks](../notebooks/) tienen las salidas guardadas. Los notebooks 01, 02, 05 y 06 pueden leer otra ejecución si se define `PSET4_CORRIDA` con la ruta del directorio de salida. Los resultados de candidatos y tuning conservan la evidencia del [PSet-3 congelado](https://github.com/iCebka/pset-3/tree/pset3-v1.0.0/notebooks).

La muestra de entrega reúne las campañas instrumentada y conceptual. [Predicciones comprimidas](predicciones.csv.gz) · [Monitoreo](monitoreo.csv) · [Alertas](alertas.csv) · [Corridas](corridas.csv) · [Reentrenamientos](reentrenamientos.csv)

```bash
gzip -dc docs/predicciones.csv.gz > docs/predicciones.csv
```

El CSV de predicciones completo supera el límite de GitHub para archivos individuales. Se versiona comprimido. Para volver a exportar, indica las campañas y los registros MLflow correspondientes al [exportador](../scripts/10_exportar_entrega.py).
