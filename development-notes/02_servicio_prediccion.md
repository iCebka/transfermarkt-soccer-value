# 2. Servicio de predicción

## Una decisión por valoración

**Observación**

El modelo estima el riesgo de una caída de al menos el 30 % a 12 meses, con una ventana de ±90 días. La política Top-K del PSet 3 requiere conocer las demás valoraciones antes de recomendar una revisión.

**Decisión**

`POST /predecir` recibe una valoración jugador-fecha y responde con probabilidad, clase de riesgo y recomendación. La clase se compara con el umbral probabilístico. La prioridad de revisión se decide al comparar `probabilidad × valor actual` con el umbral económico. `POST /predecir/lote` aplica la misma regla a cada fila con una sola versión del modelo para toda la solicitud.

**Justificación**

Fichajes puede consultar un expediente en cuanto llega la valoración. La respuesta en bloque conserva la decisión de cada fila aunque cambie el orden. La prueba por HTTP con diez valoraciones reprodujo las decisiones de las solicitudes individuales. [Contrato de la API](../docs/04_contrato_api.md)

## Entradas y validación

**Observación**

El pipeline de MLflow incluye las transformaciones aprendidas y espera 49 características CORE. Los JSONL históricos serializaban algunos conteos como `2.0`. Además, 327 valoraciones incluyen un país de nacimiento ausente del vocabulario del champion.

**Decisión**

Enviar las características CORE, el identificador de jugador, la fecha, el valor actual y los dos campos de minutos que usa el respaldo. El productor escribe los conteos como enteros JSON y conserva los nulos permitidos. FastAPI devuelve 422 con el campo afectado ante faltantes, tipos o rangos inválidos y categorías desconocidas cuando el modelo está activo.

**Justificación**

La API recibe las características en el formato que espera el pipeline. Las 139.042 solicitudes regeneradas pasan la validación de Pydantic. Una entrada con un país desconocido devolvió 422 en la prueba por HTTP. [Esquema de entrada](../api/esquemas.py) · [Preparación de solicitudes](../scripts/05_preparar_lotes.py)

## Modelo activo y respaldo

**Observación**

`champion` puede cambiar entre solicitudes. También puede faltar el modelo o su política, o fallar la inferencia.

**Decisión**

La API resuelve `champion` en MLflow y sirve la versión concreta con sus umbrales. `GET /salud` indica si el modelo está cargado y `GET /modelo` devuelve nombre, alias, versión y `run_id`. Ante un fallo o al activar `FORCE_FALLBACK`, el servicio usa la heurística de edad y minutos e identifica el respaldo en la respuesta.

**Justificación**

Una solicitud conserva la misma versión hasta terminar. El consumidor puede distinguir una recomendación del modelo de una recomendación de la heurística. La [sección 4](04_versionado_modelo.md) describe la prueba de cambio de alias.

## Registro de predicciones

**Observación**

Los resultados llegan después de la predicción y el modelo puede haber cambiado para entonces.

**Decisión**

Escribir directamente en Snowflake con `AUDIT_BACKEND=snowflake` antes de devolver una predicción exitosa. Docker Compose toma del `.env` local las variables de conexión y prioriza la base de predicciones sobre la base de ingesta. La API escribe los resultados de cada solicitud en una transacción, con hasta 200 filas por `INSERT`. Si falta `PREDICCIONES`, la API ejecuta el DDL con el rol configurado y reintenta el primer `INSERT`. Cada fila incluye ID, fecha UTC, entrada, salida, versión, `run_id` y latencia hasta la decisión. Si falla la escritura, la API devuelve 503. La demostración local usa SQLite.

**Justificación**

El ID permite encontrar la fila y reconstruir la decisión con el modelo y la política que estaban en servicio. La escritura directa confirma el registro en la misma solicitud. Si la tabla ya existe, la ruta normal solo requiere permisos para escribir en ella. La creación automática se verifica con una conexión simulada. [Auditoría y arranque](../docs/api.md) · [Tabla PREDICCIONES](../sql/predicciones.sql)

## Verificación local

Docker Compose construyó ambas imágenes y arrancó la API con el snapshot restaurado de MLflow. Se verificó la versión activa, la equivalencia entre una solicitud individual y un bloque, y los 422 por campo faltante, tipo incorrecto y categoría desconocida. La consulta a SQLite por ID devolvió la entrada, la salida, la versión, el `run_id` y la latencia de la predicción. Con `FORCE_FALLBACK=true`, la imagen respondió por HTTP con la decisión heurística. [Guía de arranque](../docs/api.md)

## Verificación en Snowflake

Se creó `PREDICCIONES.PUBLIC.PREDICCIONES` con el DDL del repositorio. `POST /predecir` respondió 200 con el champion v1. Una consulta por `ID_PREDICCION` recuperó exactamente una fila y confirmó que la entrada, la salida, el `run_id`, la versión y la latencia coincidían con la predicción de prueba.

- ID de la predicción `17d1b16f-7571-4770-a57b-43d6126b40e1`
- ID de la consulta de verificación `01c908fc-010a-71bc-0000-0013e6d2c10d`

El DDL se ejecutó con `ACCOUNTADMIN`, propietario del esquema. La API usó `SYSADMIN` y los roles secundarios ya activos de la cuenta configurada en `.env`. La sesión con solo `SYSADMIN` carece de acceso a ese esquema.

La simulación del punto 5 probó la escritura por bloques con los doce trimestres históricos y el lote con deriva inducida. Kestra llamó a la API durante la campaña. [Validación de la simulación](05_simulacion_produccion.md#resultados-en-kestra-y-snowflake)

## Trabajo futuro

Evaluar una carga periódica con Kestra si hace falta desacoplar la escritura del tiempo de respuesta de la API. Para el punto 2 se usa la escritura directa verificada.

## Secuencia de trabajo

1. Ajustamos el contrato de la API a las 49 variables CORE y a la decisión individual por valoración. Corregimos los conteos de los JSONL que llegaban como decimales.
2. Conectamos `champion` en MLflow con la API y probamos el respaldo heurístico cuando el modelo no estaba disponible.
3. En Docker Compose, comparamos las respuestas individuales y por bloque, probamos los rechazos y recuperamos una predicción de SQLite por ID.
4. Configuramos el backend Snowflake y comprobamos que la fila en `PREDICCIONES` coincidía con la respuesta de la API. Durante la simulación agrupamos las inserciones y verificamos la escritura por bloques.
