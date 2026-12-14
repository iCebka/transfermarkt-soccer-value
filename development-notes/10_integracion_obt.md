# 10. Entrega de la OBT al ciclo de modelado

## Bronze

**Observación**

La fuente publica doce CSV comprimidos. Su contenido puede cambiar entre dos ejecuciones.

**Decisión**

Descargar cada archivo a Kestra y cargarlo en un stage de Snowflake con una ruta por ejecución. Bronze guarda los campos de origen y añade archivo, posición e instante de ingesta. Publicar la tabla candidata con `SWAP` una vez cargada y retirar los archivos del stage cuando termina esa publicación.

**Justificación**

La marca de la ejecución viaja con la tabla durante el intercambio. El reintento puede reconocer una publicación aplicada y rechazar una candidata anterior a la tabla vigente. Para volver a procesar una fuente histórica hay que conservar el snapshot. [Flujo de ingesta](../kestra/ingesta.yml)

## Silver

**Observación**

En la corrida archivada, las doce fuentes sumaron 7.497.433 filas en Bronze y 7.497.417 en Silver.

**Decisión**

Tipar y normalizar los campos en dbt. Conservar los valores ausentes como `NULL`. Aplicar las reglas de validez y duplicados de cada tabla. En valoraciones, mantener una copia de las filas idénticas y excluir las claves jugador-fecha con valores contradictorios.

**Justificación**

La clave de una valoración queda definida antes de construir los históricos. Los metadatos de origen permiten contrastar los campos tipados con Bronze. [Modelo Silver de valoraciones](../dbt/models/silver/player_valuations.sql) · [Controles de calidad](../dbt/analyses/football_quality.sql)

## Gold

**Observación**

Valoraciones, partidos, eventos y transferencias tienen granos distintos. Una unión por jugador puede multiplicar las valoraciones si cruza dos hechos sin una regla temporal.

**Decisión**

Mantener cuatro dimensiones y cuatro tablas de hechos. La valoración tiene una fila por jugador y fecha. Las dimensiones opcionales pueden quedar ausentes. Spark arma el contexto hasta la fecha de cada valoración siguiendo las ventanas del PSet-3.

**Justificación**

dbt compara la cardinalidad de cada hecho con sus filas elegibles en Silver. Spark comprueba que cada unión conserva el número de valoraciones. [Pruebas de hechos](../dbt/tests/gold/) · [Construcción de la OBT](../spark/obt_player_valuation.py)

## CSV para el ciclo local

**Observación**

Spark genera una OBT de 175 columnas a partir de Gold. La tarea de Kestra entrega ese CSV y publica el mismo conjunto de columnas en `GOLD.OBT_PLAYER_VALUATION`. Las primeras 135 reproducen el paso 05 del PSet-3. Las 40 restantes contienen los insumos retrospectivos que el paso 07 consultaba en Gold.

**Decisión**

Usar el CSV ampliado como entrada del ciclo local. En 06, aplicar las máscaras originales a las columnas base y conservar las claves aprobadas. En 07, recuperar por esas claves los insumos de la OBT y usar `derivar` del PSet-3. En 08, aplicar la selección congelada y reproducir el formato de los 21 conteos que el CSV histórico escribe con `.0`. La auditoría del minuto `−1` queda en dbt, donde está el detalle de los eventos.

**Justificación**

La prueba local ejecutó Spark 3.5.9 sobre el Gold archivado con corte al 12 de junio de 2026. La comparación encontró cero diferencias en las 655.694 filas de 04 y 05. Con el CSV ampliado como única entrada de datos, se reprodujeron las 655.605 filas de 06, las 243 columnas de 07 con tolerancia absoluta y relativa de `1e-12` y las 68 columnas de 08 con igualdad exacta de los valores leídos. Al escribir los conteos con el formato histórico, el CSV 08 obtuvo el SHA-256 original `6194c733714b67272391f60b03bbaea19dbc6f1b65299cdccdac9e853e15ebd0`. El cargador aceptó el archivo con los manifiestos originales de entrenamiento y validación. El entrenamiento tiene 279.306 observaciones.

## Preparación integrada

**Observación**

El validador original calculaba las transformaciones al mismo tiempo que abría los CSV históricos. Podía demostrar la paridad, pero todavía faltaba una salida de producción que se generara sin esos archivos de referencia.

**Decisión**

Compartir las transformaciones entre el validador y el comando local. El dataset se escribe antes de comparar el protocolo con la referencia. El comando arranca o reutiliza una ejecución de Kestra, o acepta el CSV local. Permite detenerse tras la preparación, retomar el entrenamiento y solicitar la campaña usando los flujos operativos. [Comando y ejemplos](../docs/10_ciclo_integrado.md)

**Justificación**

La OBT descargada de Kestra y una nueva OBT generada en Spark desde los siete Gold archivados dieron el mismo SHA-256 de entrada. Cada una produjo 655.605 filas tras excluir 89 valoraciones. Coincidieron los hashes del dataset 08, del manifiesto de split y del manifiesto CV. Con 279.306 filas de entrenamiento y 63.083 de holdout, el Random Forest y HGB recién ajustados dieron ROC-AUC de `0,7771141219955162` y `0,7759054029370898`, respectivamente. El champion exportado obtuvo el mismo resultado que el Random Forest recién ajustado. [Resultados de los modelos](../outputs/csvs/10_modelos_regenerados.csv)

En un Kestra temporal, el orquestador lanzó un flujo de prueba, descargó un CSV de 1.200 filas y recuperó el mismo ID al repetir el comando. El ensayo del dataset completo registró los dos finalistas en un MLflow aislado. Preparó 139.042 solicitudes y 63.083 etiquetas definitivas para el replay sin escribir en las tablas de la campaña. [Lotes preparados](../outputs/csvs/10_lotes_regenerados.csv)

### Arranque completo desde el repositorio

El comando anterior empezaba con Kestra, la API y el registro ya configurados. `10_end_to_end.py` arranca un proyecto Compose aislado, importa los flujos y restaura los dos registros antes de iniciar la ingesta y el ciclo local. La API sirve el champion congelado y los finalistas recién ajustados se registran para evaluación. Si la OBT cambia, el replay del champion conserva su dataset de referencia. La campaña conceptual usa el registro de demostración y deja la decisión de promoción en Kestra. [Ruta principal del README](../README.md#ejecutar-el-proyecto-completo) · [Orquestador](../scripts/10_end_to_end.py)

La prueba aislada levantó Compose, restauró ambos registros, importó los cinco flujos y descargó la OBT de 655.694 filas entregada por un flujo de prueba de Kestra. A partir del CSV se reprodujo el dataset y se registraron los dos finalistas. La prueba del coordinador verificó 12 lotes históricos, uno con deriva de datos y siete conceptuales hasta 2025Q1, además de la recuperación de la decisión. Queda ejecutar el comando completo contra una base nueva de trabajo en Snowflake.

## Trazabilidad de una predicción

La fila `00079492-4b0c-4940-933e-7de54eaaec17` de `PREDICCIONES` corresponde a v1 y a la corrida `f988a574d9204765bbd1e7432ac5810f`. Su `obt_snapshot` incluye el SHA-256 del dataset 08 del replay. El manifiesto de la prueba del champion confirma que ese mismo dataset y ese split se usaron en el entrenamiento original. La OBT ampliada que lo regeneró tiene SHA-256 `b89402c73d2fd9e3d2cb76f1020139a95d1283ab68a1d025e2343980afcdd7cb`. El manifiesto de origen identifica la ejecución de Kestra y los siete Gold archivados con cuyos CSV se volvió a generar la OBT. [Referencia del champion](../tests/fixtures/referencia.json) · [Origen de la OBT](../config/obt_pset3_origen.json) · [Predicciones exportadas](../docs/predicciones.csv.gz)

En nuevas corridas el manifiesto documenta el instante de Snowflake que Spark usa al leer Gold. Se comprobó una lectura de Gold en ese instante con Time Travel. El registro del modelo incluye los hashes del CSV y el protocolo junto a las referencias de origen. [Implementación de Spark](../spark/obt_player_valuation.py)

## Secuencia de trabajo

1. Integramos la ingesta, las capas de datos y la OBT ampliada de Spark.
2. Reutilizamos las etapas 06 a 08 y verificamos el dataset y las particiones a partir del CSV.
3. Ajustamos y registramos ambos finalistas en el registro temporal y comprobamos la descarga y reanudación de Kestra.
4. Consultamos la predicción histórica, exportamos la evidencia de las dos campañas y ejecutamos los siete notebooks.

## Prueba del Compose integrado

Arrancaron PostgreSQL, Kestra, Spark, MLflow y la API. Kestra importó la ingesta y el backfill con el disparador de actualización desactivado. El flujo rechazó un intervalo invertido y detuvo la ejecución sin conexión configurada antes de crear objetos en Snowflake.

En la ejecución local `246VxufILSNtUqOMdMwMKB`, Kestra recibió respuesta de `/salud`, `dbt parse` generó un manifiesto con 20 modelos y 12 fuentes en los esquemas configurados y Spark contó 20 filas en el worker. Pasaron siete pruebas de la OBT y las 33 pruebas de la API y el versionado. [Guía de ingesta](../docs/ingesta.md)

## Ingesta en Snowflake

Kestra completó la ejecución `62MWDJNA8d2cP1lBEzbcS7` con el `.env` local. Snowflake confirmó 12 tablas Bronze marcadas con el ID de esa ejecución. dbt completó 97 tareas de Silver y 69 de Gold sin errores. `OBT_PLAYER_VALUATION` tiene 655.694 claves jugador-fecha únicas, 175 columnas y corte al 12 de junio de 2026. Se descargó el CSV ampliado desde Kestra y el validador reprodujo las etapas 05 a 08 del PSet-3 dentro de la tolerancia documentada. El CSV quedó en `data/processed/ingesta_62MWDJNA8d2cP1lBEzbcS7/05_dataset_base.csv`.

## Arranque del servicio

**Observación.** Reproducir la entrega implica ejecutar ingesta, entrenamiento y replay. Para consultar una valoración alcanza con cargar el champion y registrar la respuesta.

**Decisión.** Añadimos un arranque de Compose para la API, MLflow, Kestra y Streamlit. El registro y el SQLite viven en volúmenes propios del servicio. Streamlit lee el mismo destino de auditoría que la API.

**Justificación.** Así las predicciones que se envían durante una sesión se pueden consultar con su versión, decisión y latencia. Las ejecuciones de Kestra permanecen disponibles para el trabajo por lotes.

Restauramos el snapshot del PSet-3 y verificamos que la API cargara `champion` v1, con `run_id` `f988a574d9204765bbd1e7432ac5810f`. Kestra mostró cinco flujos y cero ejecuciones. En un SQLite temporal, la ficha del README devolvió HTTP 200 y apareció en Streamlit. Otra ficha con la marca de replay quedó fuera de la vista de servicio.

## Catálogo para la demo

**Observación.** Los dos ejemplos originales de la API recomiendan priorizar la revisión. La demo también debe mostrar fichas en seguimiento y cómo cambia el orden al considerar el valor de mercado.

**Decisión.** Usamos doce valoraciones de 2024 del dataset congelado. El catálogo asigna nombres e IDs ficticios y conserva las variables de cada valoración. La interfaz pide los resultados a la API y la marca `demo-catalogo-v1` queda registrada en las predicciones.

**Justificación.** Con el champion v1, Mateo Soler obtuvo 71,2 % de riesgo y un puntaje de 1.068.544 €. Nicolás Ferreyra obtuvo 24,8 % y 24.796.884 €, lo que lo coloca primero. Tomás Salvat quedó en seguimiento con 23,4 % y 164.048 €. Esas tres fichas forman la selección **Riesgo y valor**.

Para regenerar el JSON, ejecuta `python frontend/preparar_catalogo.py --dataset ruta/08_dataset_modelo.csv` con el registro de referencia disponible en el puerto 5001. El script verifica el hash del dataset, puntúa las fichas con el champion de referencia y guarda sus entradas. [Artefactos congelados](../docs/reproducibilidad.md#obtener-los-artefactos-congelados)

En Chromium verificamos la vista móvil y de escritorio, la búsqueda sin tildes y las predicciones desde la ficha y la selección. La prueba dejó 16 registros en un SQLite temporal. El lote de doce fichas devolvió ocho para revisión y cuatro para seguimiento.
