# transfermarkt-soccer-value

La API estima el riesgo de que el valor de mercado de un jugador caiga al menos un 30 % en 12 meses, con una ventana de ±90 días. Fichajes consulta una valoración y recibe una recomendación individual basada en `probabilidad × valor actual`. La decisión final sigue en manos del equipo deportivo.

[Ir al arranque del servicio de predicción](#levantar-el-servicio-de-predicción)

## Ejecutar el proyecto completo

Desde la raíz de `transfermarkt-soccer-value`, usa Python 3.14 y Docker con Compose 2.24.4 o posterior. Necesitas acceso a Internet para la fuente y los artefactos públicos, y una conexión a Snowflake. El comando descarga el snapshot de MLflow desde la release del PSet-3. Pesa unos 1,8 GB y se restaura en dos volúmenes propios de la ejecución. [Compatibilidad de Docker Compose](https://docs.docker.com/reference/compose-file/merge/#replace-value)

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r tests/requirements-api.txt python-dotenv
cp -n .env.example .env
```

Completa `.env` con `K_USER`, `K_PASSWORD`, `K_POSTGRES_PASSWORD` y las variables `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE` y `SNOWFLAKE_DATABASE`. Usa una base de trabajo donde el rol pueda cargar datos y publicar las tablas de la ingesta. La API escribe en el esquema de auditoría configurado por `SNOWFLAKE_SCHEMA_PREDICTIONS`, que existe antes de la ejecución. Si la auditoría usa otra base, indícala con `SNOWFLAKE_DATABASE_PREDICTIONS`. La ingesta vuelve a publicar las tablas de trabajo de esas capas.

Con `.env` preparado, ejecuta un solo comando.

```bash
python scripts/10_end_to_end.py
```

El comando arranca Compose e importa los flujos de Kestra. Pasa de la fuente a Raw, Bronze, Silver, Gold y la OBT. Descarga el CSV y, localmente, ejecuta EDA, ingeniería de características y validación temporal, ajusta los finalistas y los registra en MLflow. Luego usa la API con el champion validado para ejecutar el replay histórico, el lote con deriva de datos y la campaña conceptual. Kestra llama al monitor y lanza el reentrenamiento de demostración en el registro aislado.

La simulación utiliza el dataset regenerado cuando su hash coincide con el experimento congelado. Si la fuente entregó otro snapshot, los finalistas se ajustan y registran con la OBT nueva y el replay de referencia usa el dataset congelado del champion. La salida del comando indica cuál se usó.

**La revisión humana se hace en Kestra.** Al llegar a la pausa, el comando imprime el enlace a la ejecución. Abre la tarea `comparar_modelos` y revisa los resultados en **Logs** o descarga `comparacion.md` desde **Input/Output**. Pulsa **Resume** e indica la decisión y su motivo. Kestra aplica la regla de promoción. Al repetir el mismo comando, guarda el resultado de la decisión en `resolucion.json` en la carpeta local de la corrida.

### Dónde ver el resultado

- El directorio `data/processed/end_to_end/` guarda las URLs de los servicios, el CSV y su linaje, las métricas de los dos modelos, los IDs de los lotes y el enlace de revisión. El comando reutiliza las etapas terminadas de esa corrida.
- Abre la URL de la API impresa al arrancar y añade `/docs` para probar `POST /predecir` con [la ficha de ejemplo](examples/jugador.json). `GET /modelo` devuelve la versión y el `run_id`.
- En la URL de Streamlit, selecciona la campaña registrada en `campana_lista.json` para ver los lotes, las alertas y la resolución del reentrenamiento.

## Pruebas y evidencia

```bash
python -m pytest -q
```

La suite usa el champion exportado y un holdout fijo en `tests/fixtures/`. GitHub Actions ejecuta las pruebas y construye la imagen de la API. Un push exitoso a `main` publica la imagen en GHCR con el SHA del commit. [CI y CD verificados](development-notes/07_reentrenamiento.md#73-publicación-de-la-imagen)

El replay dejó **84,84 % menos depreciación sin alertar** y generó **8,02 % más revisiones** que la heurística. La inferencia online entrega la prioridad al abrir una ficha. La ingesta batch refleja la frecuencia de los snapshots de la fuente. Si Fichajes trabajara con una lista cerrada para una reunión en una fecha fija, podría generar las prioridades en lote antes de la reunión. [Resultado de negocio](development-notes/09_resultado_negocio.md) · [Auditoría por subgrupos](development-notes/08_etica_y_retirada.md)

[Arquitectura](docs/arquitectura.png) · [Modelo dimensional](docs/modelo_dimensional.png) · [Notebooks y CSV de entrega](docs/10_ciclo_integrado.md#evidencia-y-notebooks) · [Cambios respecto al pitch y los PSet anteriores](docs/cambios.md) · [Ejecución por etapas y OBT archivada](docs/10_ciclo_integrado.md)

## Levantar el servicio de predicción

Desde la raíz del repositorio, usa el entorno Python de arriba. Completa `K_USER`, `K_PASSWORD` y `K_POSTGRES_PASSWORD` en tu `.env`. Para guardar predicciones en local basta con `AUDIT_BACKEND=sqlite`. Para guardarlas en Snowflake, completa las credenciales y configura `AUDIT_BACKEND=snowflake`. El esquema de destino debe existir y el tablero necesita permiso de lectura sobre `PREDICCIONES`. [Configuración de la API y permisos](docs/api.md)

```bash
python scripts/levantar_servicio.py
```

En el primer arranque se restaura el registro de la release del PSet-3 y la API carga el alias `champion`, que comienza en la versión 1. `GET /modelo` devuelve la versión y el `run_id` en servicio. El comando importa los flujos de Kestra y queda a la espera de peticiones. La reproducción de la tarea se ejecuta con `10_end_to_end.py`.

| Servicio | Dirección por defecto | Qué consultar |
| --- | --- | --- |
| API | [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | Enviar una ficha a `POST /predecir` y consultar `GET /salud` |
| Streamlit | [127.0.0.1:8501](http://127.0.0.1:8501) | Predicciones guardadas, decisiones y latencia |
| MLflow | [127.0.0.1:5001](http://127.0.0.1:5001) | Versiones y alias del modelo |
| Kestra | [127.0.0.1:8080](http://127.0.0.1:8080) | Flujos y ejecuciones. Usa `K_USER` y `K_PASSWORD` |

Spark y PostgreSQL quedan dentro de la red de Compose. El comando imprime las direcciones activas. Los puertos de Streamlit y Kestra se configuran con `TABLERO_PORT` y `KESTRA_PORT`.

```bash
curl -fsS http://127.0.0.1:8000/predecir \
  -H 'Content-Type: application/json' --data-binary @examples/jugador.json
```

Con el champion v1, la ficha del ejemplo devuelve HTTP 200 y estos campos, entre otros.

```json
{
  "probabilidad": 0.31470773321946327,
  "score_economico": 786769.3330486582,
  "decision": "priorizar_revision",
  "version_modelo": 1
}
```

La respuesta también incluye `id_prediccion`. En Streamlit, pulsa **Actualizar** en **Servicio** para ver la fila por su ID. **Campañas por lotes** muestra los cierres que ya haya procesado el monitor de Kestra. El desempeño se calcula cuando están disponibles las etiquetas. [Qué mide cada vista](docs/06_monitoreo.md)

Para detener los contenedores conservando el registro y la auditoría local, ejecuta `python scripts/levantar_servicio.py --detener`.

### Demo con interfaz web

```bash
python scripts/levantar_servicio.py --frontend
```

Abre [Mercado XI en 127.0.0.1:3000](http://127.0.0.1:3000). En **Jugadores**, abre una ficha y pulsa **Solicitar predicción**. Para comparar varios jugadores, añádelos a **Mi selección** o carga **Riesgo y valor**, luego pulsa **Evaluar selección**. El resultado del lote se ordena por puntaje económico y cada fila incluye el ID para localizarla en Streamlit.

La nota **¿Qué representan estas métricas?** explica las cifras, las decisiones y las selecciones de ejemplo. Puedes abrirla desde la ficha individual o desde el resultado del lote.

El [catálogo incluido](frontend/public/catalogo.json) contiene doce valoraciones históricas de 2024 con nombres e IDs ficticios. Se sirve como archivo estático. La API calcula y registra las predicciones cuando se solicitan, según el backend de auditoría del servicio. `FRONTEND_PORT` cambia el puerto local. [Selección y verificación de las fichas](development-notes/10_integracion_obt.md#catálogo-para-la-demo)
