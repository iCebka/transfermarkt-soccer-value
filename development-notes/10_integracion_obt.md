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

## Pendiente de integración

Incorporar los cambios de 06 y 07 y la escritura de 08 cuando se trasladen los scripts y notebooks del PSet-3. El validador admite el diccionario versionado `outputs/csvs/08_diccionario_seleccion.csv` cuando falta `docs/08_decisiones_columnas.csv`. Usa el backend de cadenas de pandas `python` para reproducir las operaciones de 07. [Validador de paridad](../spark/validate_pset3_integration.py)

## Prueba del Compose integrado

Arrancaron PostgreSQL, Kestra, Spark, MLflow y la API. Kestra importó la ingesta y el backfill con el disparador de actualización desactivado. El flujo rechazó un intervalo invertido y detuvo la ejecución sin conexión configurada antes de crear objetos en Snowflake.

En la ejecución local `246VxufILSNtUqOMdMwMKB`, Kestra recibió respuesta de `/salud`, `dbt parse` generó un manifiesto con 20 modelos y 12 fuentes en los esquemas configurados y Spark contó 20 filas en el worker. Pasaron siete pruebas de la OBT y las 33 pruebas de la API y el versionado. [Guía de ingesta](../docs/ingesta.md)

## Ingesta en Snowflake

Kestra completó la ejecución `62MWDJNA8d2cP1lBEzbcS7` con el `.env` local. Snowflake confirmó 12 tablas Bronze marcadas con el ID de esa ejecución. dbt completó 97 tareas de Silver y 69 de Gold sin errores. `OBT_PLAYER_VALUATION` tiene 655.694 claves jugador-fecha únicas, 175 columnas y corte al 12 de junio de 2026. Se descargó el CSV ampliado desde Kestra y el validador reprodujo las etapas 05 a 08 del PSet-3 dentro de la tolerancia documentada. El CSV quedó en `data/processed/ingesta_62MWDJNA8d2cP1lBEzbcS7/05_dataset_base.csv`.
