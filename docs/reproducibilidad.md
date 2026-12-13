# Reproducir el proyecto desde un clon

## Alcance

Las pruebas de la API, la métrica del champion y el rollback probado en un registro temporal usan las copias de `tests/fixtures/`. Se ejecutan con Python 3.14, sin credenciales de Snowflake. Docker construye la imagen desde el mismo contexto que usa CI.

El recorrido integrado utiliza una base de trabajo en Snowflake y dos artefactos de la [release del PSet-3](https://github.com/iCebka/pset-3/releases/tag/pset3-v1.0.0). El paquete de datos procesados contiene el CSV 08 y los manifiestos del split. El snapshot contiene el registro de MLflow y sus artefactos. Ambos corresponden al experimento congelado. Usar un dataset recién extraído para repetir sus cifras alteraría la población y los hashes de referencia.

## Obtener los artefactos congelados

Los comandos de las guías se ejecutan desde la raíz del PSet-4 y esperan el PSet-3 en `../pset-3`. Para una instalación nueva, el tag `pset3-v1.0.0` fija tanto el código como las sumas de comprobación. La ruta de replay requiere aproximadamente 2,3 GB de descarga y espacio adicional para extraer los datos y restaurar el registro.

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

CI construyó la imagen y pasó las 39 pruebas en un push a `model-versioning`. La publicación de la imagen se verifica con un push de `main` que supere CI, incluido el que genera un merge. El resumen del workflow indica la etiqueta SHA que acepta `API_IMAGE` en Compose. Guarda la evidencia del workflow antes de cerrar la entrega. [Ejecución de CI](https://github.com/iCebka/transfermarkt-soccer-value/actions/runs/49146825485) · [Workflow de CD](../.github/workflows/cd.yml) · [Arranque desde GHCR](07_reentrenamiento.md#consumir-la-imagen-del-commit-probado)

El punto 10 requiere además integrar los notebooks, el recorrido local desde una OBT recién generada y los CSV de entrega. En el punto 11 quedan el documento técnico, la presentación y el video. [Plan de cierre](../development-notes/plan.md)
