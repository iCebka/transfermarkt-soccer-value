# Reproducir el proyecto desde un clon

## Alcance

Las pruebas de la API, la métrica del champion y el rollback probado en un registro temporal usan las copias de `tests/fixtures/`. Se ejecutan con Python 3.14, sin credenciales de Snowflake. Docker construye la imagen desde el mismo contexto que usa CI.

El recorrido integrado utiliza una base de trabajo en Snowflake y dos artefactos de la [release del PSet-3](https://github.com/iCebka/pset-3/releases/tag/pset3-v1.0.0). El paquete de datos procesados contiene el CSV 08 y los manifiestos del split. El snapshot contiene el registro de MLflow y sus artefactos. Ambos corresponden al experimento congelado. Usar un dataset recién extraído para repetir sus cifras alteraría la población y los hashes de referencia.

## Obtener los artefactos congelados

La ruta principal del README descarga y verifica los artefactos que necesita en el directorio de ejecución. Los comandos históricos por etapas que aparecen abajo usan el PSet-3 en `../pset-3`. El tag `pset3-v1.0.0` fija tanto el código como las sumas de comprobación. La descarga de ambos paquetes requiere aproximadamente 2,3 GB y espacio adicional para la extracción.

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone --branch pset3-v1.0.0 --single-branch \
  https://github.com/iCebka/pset-3.git ../pset-3
(
  cd ../pset-3
  set -e
  release=https://github.com/iCebka/pset-3/releases/download/pset3-v1.0.0
  test ! -e data/processed
  curl -fL "$release/processed.tar.gz" -o processed.tar.gz
  sha256sum -c docs/processed.tar.gz.sha256
  tar -xzf processed.tar.gz
  test ! -e mlflow/snapshot.tar.gz
  curl -fL "$release/snapshot.tar.gz" -o mlflow/snapshot.tar.gz
  cd mlflow
  sha256sum -c snapshot.tar.gz.sha256
)
```

Si el directorio existe, verifica los artefactos presentes con los hashes publicados antes de reutilizarlos. La prueba por subgrupos requiere también `data/gold/dim_competition.csv` del PSet-3. Para reconstruir su modelado o ejecutar todos sus notebooks, sigue las instrucciones del tag para descargar con Git LFS los datos Gold y restaurar `artifacts.tar.gz`. [Guía de reproducción del PSet-3](https://github.com/iCebka/pset-3/blob/pset3-v1.0.0/README.md)

## Configuración local

En el PSet-4, define `K_POSTGRES_PASSWORD`, `K_USER` y `K_PASSWORD` en `.env`. Para la ingesta y el replay integrado, completa las variables `SNOWFLAKE_*` de [la plantilla](../.env.example). El rol debe poder publicar las tablas de ingesta y escribir en el esquema de auditoría configurado. Usa una base y esquemas de trabajo porque una ingesta completa vuelve a publicar esas tablas. [Ingesta y permisos](ingesta.md) · [Auditoría de la API](api.md#auditoría-y-pruebas)

La [guía de la API](api.md#arranque) restaura MLflow desde ese snapshot e incorpora la política del PSet-4. La [guía de simulación](05_simulacion.md) usa los artefactos procesados para reconstruir los lotes. El [flujo de reentrenamiento](07_reentrenamiento.md) monta el CSV 08 en un entorno de demostración con registro separado.

## Qué se valida con GitHub

CI construyó la imagen y pasó las 39 pruebas en `model-versioning` y en `main`. El workflow de CD publicó la imagen del SHA probado en `main`. Se descargó esa imagen por su etiqueta, se levantó la API con Compose y se verificó una predicción con el champion v1. [CI en main](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49148084703) · [Publicación](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49148349771) · [Arranque desde GHCR](07_reentrenamiento.md#consumir-la-imagen-del-commit-probado)

El comando integrado genera el dataset 08 y los manifiestos desde el CSV de la OBT. El recorrido se verificó también con una OBT producida localmente a partir de los Gold archivados. Los notebooks y los CSV de entrega están enlazados en la guía del ciclo. [Ciclo integrado](10_ciclo_integrado.md) · [Plan de cierre](../development-notes/plan.md)
