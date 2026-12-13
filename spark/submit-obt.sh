#!/bin/sh
set -eu

export JAVA_HOME=/opt/java17
exec spark-submit \
  --master spark://spark:7077 \
  --driver-memory "${SPARK_DRIVER_MEMORY:-2g}" \
  --executor-memory "${SPARK_EXECUTOR_MEMORY:-2g}" \
  --conf spark.cores.max="${SPARK_CORES_MAX:-4}" \
  --conf spark.driver.host=kestra \
  --conf spark.driver.bindAddress=0.0.0.0 \
  --conf spark.sql.shuffle.partitions=32 \
  --conf spark.ui.showConsoleProgress=false \
  --repositories https://repo.maven.apache.org/maven2 \
  --packages net.snowflake:spark-snowflake_2.12:3.2.2-spark_3.5,net.snowflake:snowflake-jdbc:4.0.2 \
  /workspace/project/spark/obt_player_valuation.py --output-dir "$PWD"
