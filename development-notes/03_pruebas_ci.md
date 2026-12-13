# 3. Pruebas automáticas e integración continua

## Contrato y respaldo

**Observación**

El consumidor necesita distinguir una valoración rechazada de una recomendación emitida por el modelo o por la regla de respaldo.

**Decisión**

Probar `/predecir` con una entrada válida, un campo faltante, un tipo incorrecto y una categoría desconocida. Al simular un fallo de carga, comprobar que la API responde 200 con la decisión de la heurística del PSet 3 y marca `respaldo=true`.

**Justificación**

La suite verifica el esquema de una respuesta válida, el campo que produjo cada 422 y la recomendación de respaldo en una ficha mayor de 30 años. [Pruebas de la API](../tests/test_api.py)

## Métrica del champion

**Observación**

La corrida `f988a574d9204765bbd1e7432ac5810f` registró un `test_roc_auc` de `0,7771141219955162`. El servidor de CI necesita una referencia que pueda cargar localmente.

**Decisión**

Exportar el champion v1 con `mlflow.sklearn.save_model` y guardar la copia comprimida junto con el holdout fijo de 63.083 valoraciones en `tests/fixtures/`. El CSV contiene las 49 variables CORE y el objetivo. El exportador comprueba los hashes del dataset y del manifiesto contra el protocolo original antes de seleccionar las filas. La prueba compara el ROC-AUC con la métrica guardada en el registro, con tolerancia absoluta de `1e-6`.

**Justificación**

Usar todo el holdout conserva la población con la que se midió la métrica. La tolerancia cubre el redondeo a seis decimales. `referencia.json` vincula la muestra y la copia del modelo con la corrida y comprueba ambos archivos por SHA-256. [Referencia de la prueba](../tests/fixtures/referencia.json) · [Exportador](../scripts/03_exportar_fixture.py)

## Comportamiento del modelo

**Observación**

El caso de uso prioriza la revisión de valoraciones expuestas a depreciación. Una ficha de ejemplo permite fijar el resto del perfil al comparar dos cambios concretos.

**Decisión**

Probar el champion exportado sobre dos pares de perfiles. El primero cambia una trayectoria estable por dos valoraciones decrecientes con el mismo valor actual. El segundo compara la misma ficha a los 23 y 33 años y recalcula `EDAD_CUADRADA`.

**Justificación**

En la primera ficha, el riesgo estimado sube de `0,383` a `0,544` con el deterioro. En la segunda sube de `0,171` a `0,358` al variar la edad. Las expectativas se limitan a esos casos. [Pruebas de comportamiento](../tests/test_comportamiento.py)

## Integración continua

**Observación**

La API y su imagen pueden cambiar de forma independiente del registro de experimentos.

**Decisión**

En cada push y pull request, GitHub Actions instala las dependencias de prueba en Python 3.14, construye la imagen de la API y ejecuta `pytest` con los artefactos locales.

**Justificación**

La suite se ejecuta con registros temporales y archivos del repositorio. Se verificaron la instalación, la construcción y las pruebas en un clon nuevo y en un push de `model-versioning`. El workflow también declara el evento `pull_request`. [Configuración de CI](../.github/workflows/ci.yml) · [Ejecución de CI](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49146825485)

## Secuencia de trabajo

1. Cubrimos las respuestas válidas, los errores de entrada y el respaldo de la API.
2. Exportamos el champion v1 y el holdout de 63.083 valoraciones. Vinculamos los archivos a la corrida de MLflow y comprobamos el ROC-AUC de referencia.
3. Añadimos las pruebas de comportamiento ante cambios en la trayectoria de valor y en la edad, además de las pruebas de activación y rollback.
4. Configuramos GitHub Actions y comprobamos localmente la construcción de la imagen y las 33 pruebas.

## Primeros pushes a GitHub

**Observación**

Actions construyó la imagen en las tres ejecuciones fallidas. En `da6d457`, el script de publicación ya importaba `api.politica`, que entró en `58310e1`. En `4792c06` y `22ec513`, `pytest` se detuvo durante la recolección porque `tests/test_monitoreo.py` ya importaba `monitoreo` y sus módulos entraron en `9193498`. [Error de política](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49146393603) · [Error de monitoreo](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49146640005)

**Decisión**

Mantener la suite completa y verificar el commit que reúne cada módulo con sus pruebas. En los siguientes cambios, subir juntos los imports nuevos y los archivos que introducen.

**Justificación**

Cada ejecución prueba el árbol del SHA que recibió en el push. En `9193498`, Actions construyó la imagen y pasó las 39 pruebas en 5,81 segundos, con tres avisos de deprecación. Un clon nuevo de ese SHA también pasó las 39 pruebas. [Ejecución de CI](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49146825485/job/151184350229)
