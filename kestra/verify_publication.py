"""Generate a Kestra flow that exercises the production publication SQL in scratch tables."""

from pathlib import Path

import yaml


def fixture():
    flow_path = Path(__file__).with_name("ingesta.yml")
    main = yaml.safe_load(flow_path.read_text(encoding="utf-8"))
    ingestion = next(task["tasks"] for task in main["tasks"] if task["id"] == "ingest_assets")
    sql = {task["id"]: task["sql"] for task in ingestion if "sql" in task}
    sql.update({task["id"]: task["sql"] for task in
                next(task["then"] for task in ingestion if task["id"] == "merge_temporal_range")})
    template = next(task for task in ingestion if task["id"] == "publish_snapshot")
    connection = {key: value for key, value in template.items() if key not in ("id", "sql")}
    schema = "PSET2_RETRY_{{ execution.id }}"
    scratch = "{{ envs.snowflake_database }}." + schema
    live = scratch + ".fixture"
    loaded = live + "_LOAD_{{ execution.id }}"
    merged = live + "_MERGED_{{ execution.id }}"

    def render(command):
        return (sql[command].replace("{{ envs.snowflake_bronze_schema }}", schema)
                .replace("{{ taskrun.value }}", "fixture")
                .replace("{{ outputs.select_candidate[taskrun.value].values.kind }}", "MERGED")
                .replace("{{ inputs.backfill_start }}", "2025-01-10").replace("{{ inputs.backfill_end }}", "2025-01-20")
                .replace("{% if taskrun.value == 'transfers' %}transfer_date{% else %}date{% endif %}", "date"))

    def query(name, statement):
        return {"id": name, **connection, "sql": statement}

    def assert_rows(name, table, values):
        return query(name, f"""EXECUTE IMMEDIATE $$
DECLARE
  found VARCHAR;
  wrong_snapshot EXCEPTION (-20003, 'Unexpected rows in the validation snapshot.');
BEGIN
  SELECT LISTAGG(amount, ',') WITHIN GROUP (ORDER BY amount) INTO :found FROM {table};
  IF (found IS DISTINCT FROM '{values}') THEN
    RAISE wrong_snapshot;
  END IF;
END;
$$""")

    publish = render("publish_snapshot")
    injected = (publish.replace("published INTEGER;", "published INTEGER;\n  response_lost EXCEPTION "
                                "(-20002, 'Simulated failure after the committed SWAP.');", 1)
                .replace(f"SWAP WITH {merged};", f"SWAP WITH {merged};\n    RAISE response_lost;", 1))
    if "RAISE response_lost" not in injected:
        raise ValueError("The fixture must inject its failure immediately after the production SWAP")
    return {
        "id": "pset2_retry_validation",
        "namespace": main["namespace"],
        "description": "Inject a failure after SWAP and verify the production publication guard.",
        "inputs": [{"id": "check_stale", "type": "BOOL", "defaults": False}],
        "taskDefaults": [main["taskDefaults"][0]],
        "tasks": [
            query("create_scratch", f"CREATE TRANSIENT SCHEMA IF NOT EXISTS {scratch}"),
            query("create_live", f"CREATE TABLE IF NOT EXISTS {live} (date VARCHAR, amount INTEGER)"),
            query("seed_live", f"INSERT OVERWRITE INTO {live} VALUES "
                  "('2025-01-01',1), ('2025-01-10',2), ('2025-02-01',3), (NULL,4), ('bad-date',5)"),
            query("prepare_load", render("prepare_load_table")),
            query("seed_load", f"INSERT OVERWRITE INTO {loaded} VALUES "
                  "('2025-01-10',10), ('2025-01-20',20), ('2025-01-21',21)"),
            query("prepare_merged", render("prepare_merged_snapshot")),
            query("replace_interval", render("replace_date_range")),
            query("repeat_interval", render("replace_date_range")),
            query("publish_with_failure", injected),
            query("repeat_publication", publish),
            assert_rows("verify_published", live, "1,3,4,5,10,20"),
            assert_rows("verify_displaced", merged, "1,2,3,4,5"),
            {"id": "verify_stale_execution", "type": "io.kestra.plugin.core.flow.If",
             "condition": "{{ inputs.check_stale }}", "then": [
                 query("publish_later_snapshot", f"CREATE OR REPLACE TABLE {live} COMMENT = 'later run' "
                       "AS SELECT NULL::VARCHAR AS date, 99 AS amount"),
                 query("attempt_stale_publication", publish),
             ]},
            query("drop_scratch", f"DROP SCHEMA IF EXISTS {scratch}"),
        ],
        "errors": main["errors"] + [
            {"id": "verify_later_snapshot", "type": "io.kestra.plugin.core.flow.If",
             "condition": "{{ inputs.check_stale }}",
             "then": [dict(assert_rows("verify_later_rows", live, "99"), allowFailure=True)]},
            query("drop_failed_scratch", f"DROP SCHEMA IF EXISTS {scratch}"),
        ],
    }


if __name__ == "__main__":
    print(yaml.safe_dump(fixture(), sort_keys=False))
