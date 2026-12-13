# Modelos dbt de Transfermarkt

La ingesta de Kestra ejecuta `dbt build` primero para Silver y luego para Gold. Las fuentes Bronze y los destinos Silver y Gold usan los esquemas configurados en `.env`. Los análisis de `analyses/` conservan los controles de calidad y el conteo de eventos con minuto `−1`. [Arranque de la ingesta](../docs/ingesta.md) · [Decisiones de capas](../development-notes/10_integracion_obt.md)
