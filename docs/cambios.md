# Cambios respecto a los PSet anteriores

| Antecedente | Decisión vigente y evidencia |
| --- | --- |
| PSet-1. La propuesta medía el porcentaje de transferencias desfavorables. | Se mide la depreciación monetaria observada que queda sin alertar, con una meta de reducción del 50 % a la capacidad de revisión vigente. El resultado de la simulación queda en el [informe económico](../development-notes/09_resultado_negocio.md). |
| PSet-1. La propuesta dejaba abierto el porcentaje de caída y planteaba recomendaciones de traspaso o cesión. | El evento congelado en el PSet-3 es una caída de al menos 30 % a 12 meses ±90 días. La API indica prioridad de revisión. Dirección deportiva y cuerpo técnico conservan la decisión final. [Contrato](04_contrato_api.md) · [Supervisión humana](../development-notes/08_etica_y_retirada.md#85-supervisión-humana-y-objetivo-de-negocio) |
| PSet-2. La OBT inicial requería reconstruir información fuera del CSV para operar con el PSet-3. | Spark publica una OBT jugador-fecha de 175 columnas con 40 insumos que permiten adaptar las etapas 06 a 08 para trabajar desde el CSV. Se conserva una proyección histórica de 135 columnas para cotejo. [Ingesta](ingesta.md) · [Decisiones y paridad](../development-notes/10_integracion_obt.md) |
| PSet-3. La política Top-K fijaba la carga de revisión por lote. | El PSet-4 aplica un umbral individual sobre probabilidad por valor actual y conserva por versión el corte de clasificación. El replay midió un 8,02 % más de revisiones frente a la heurística. [Comparación de políticas](../development-notes/umbrales.md) · [Configuración](../config/politica_inicial.json) |

Esta tabla recoge cambios comprobados en el proyecto. El punto 10 también pide contrastar las observaciones formales de los PSet anteriores con la versión de entrega.
