#!/bin/sh
set -eu

spark_class=$(/opt/spark-venv/bin/python -c 'from pathlib import Path; import pyspark; print(Path(pyspark.__file__).parent / "bin" / "spark-class")')
"$spark_class" org.apache.spark.deploy.master.Master --host spark --port 7077 &
master=$!
"$spark_class" org.apache.spark.deploy.worker.Worker --host spark spark://spark:7077 &
worker=$!
trap 'kill "$master" "$worker" 2>/dev/null || true' INT TERM EXIT
while kill -0 "$master" 2>/dev/null && kill -0 "$worker" 2>/dev/null; do
    sleep 2
done
exit 1
