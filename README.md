# transfermarkt-soccer-value

La API estima el riesgo de que el valor de mercado de un jugador caiga al menos un 30 % en 12 meses, con una ventana de ±90 días. Fichajes consulta una valoración y recibe una recomendación individual de revisión basada en `probabilidad × valor actual`. La decisión final sigue en manos del equipo deportivo. [Contrato de la API](docs/04_contrato_api.md)

## Patrón de despliegue

La inferencia es online. La prioridad debe llegar en la misma consulta en la que Fichajes revisa la ficha. La ingesta está configurada para miércoles y sábado, con activación explícita. El replay histórico abarcó 139.042 valoraciones en 1.078 días. Son unas 129 por día calendario, con un pico de 2.296, cifras de simulación que orientan el dimensionamiento. Una valoración desactualizada puede cambiar tanto el riesgo como la prioridad monetaria y consumir una plaza de revisión que otra ficha necesita. Una reunión con una lista cerrada y una fecha de decisión fija justificaría generar todas las prioridades en batch antes de la reunión. [Campaña histórica](development-notes/05_simulacion_produccion.md) · [Frecuencia de ingesta](docs/ingesta.md)

## Desde un clon limpio

Usa Docker con Compose v2 y Python 3.14 para los comandos locales. La suite usa los artefactos pequeños incluidos en `tests/fixtures/`. El recorrido integrado requiere una cuenta de Snowflake y los archivos de la release del PSet-3. [Requisitos y artefactos](docs/reproducibilidad.md)

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r tests/requirements-api.txt python-dotenv
python -m pytest -q
cp -n .env.example .env
```

Completa `.env` con las credenciales locales de Kestra y, para la integración, con las de una base de trabajo en Snowflake. Git ignora `.env` y `.env.api`. Los servicios se construyen desde este repositorio. El arranque del modelo requiere restaurar MLflow en un volumen vacío.

## Orden de ejecución

| Etapa | Qué ejecutar y comprobar |
| --- | --- |
| Fuente → Raw → Bronze → Silver → Gold → OBT | Arranca Kestra y Spark, importa los flujos de ingesta y ejecuta `elt_football_it1`. Comprueba que Kestra publique `GOLD.OBT_PLAYER_VALUATION` y entregue el CSV `dataset_base`. [Ingesta](docs/ingesta.md) |
| OBT → EDA, features y modelo | Para repetir el experimento congelado, prepara el PSet-3 en `../pset-3` y usa sus notebooks y archivos procesados. La OBT nueva ya se cotejó con las etapas 05 a 08. La integración del recorrido local desde una OBT nueva sigue pendiente en el punto 10. [Reproducción y alcance](docs/reproducibilidad.md) · [Paridad de la OBT](development-notes/10_integracion_obt.md) |
| Registro → API | Restaura el snapshot de MLflow, publica el tag de política y comprueba `GET /modelo` y `POST /predecir`. SQLite sirve para una prueba local. La simulación usa `AUDIT_BACKEND=snowflake`. [Arranque de la API y rollback](docs/api.md) |
| Simulación → monitoreo | Genera la referencia de entrenamiento y los manifiestos. Importa los flujos en el orden de las guías. Los lotes históricos llaman a la API, guardan las predicciones y liberan sus etiquetas a medida que maduran. Streamlit lee `SIMULACION.MONITOREO`. [Simulación](docs/05_simulacion.md) · [Monitoreo](docs/06_monitoreo.md) |
| Reentrenamiento | Reproduce la campaña conceptual en la copia de MLflow. Kestra deja la comparación en pausa para revisión humana. En la demostración registrada, la regla de promoción bloqueó el cambio y la API siguió sirviendo v1. [Reentrenamiento y CD](docs/07_reentrenamiento.md) |

Tras construir la imagen de Kestra, restaurar MLflow y publicar la política inicial, puedes levantar todos los servicios con `docker compose up -d --build --wait`. Los servicios quedan disponibles en sus puertos por defecto. [Kestra](http://localhost:8080/), [MLflow](http://localhost:5001/), [Swagger](http://localhost:8000/docs) y [Streamlit](http://localhost:8501/).

## Resultados y estado de entrega

- [Resultado de negocio](development-notes/09_resultado_negocio.md). Comparación de los doce lotes, carga de revisión y resolución del reentrenamiento.
- [Ética operativa](development-notes/08_etica_y_retirada.md). Cobertura regional y por precio, criterios de retirada y respaldo manual.
- [Cambios de la entrega](docs/cambios.md). Cambios respecto a los PSet anteriores y enlace a los memos.
- [Plan de cierre](development-notes/plan.md). Evidencia validada y pendientes de integración, entrega y GitHub.

El código de entrega vive en la raíz del repositorio. `api/` contiene el servicio, `kestra/`, `dbt/` y `spark/` la ejecución de datos, `src/` y `scripts/` la lógica del proyecto, `monitoreo/` el tablero y `tests/` las pruebas. `.github/workflows/` está en la raíz para que GitHub detecte CI y CD. Los resultados versionados están en `outputs/` y las guías en `docs/`.
