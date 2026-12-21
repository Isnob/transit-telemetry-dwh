from __future__ import annotations

import os
import subprocess

import docker

DBT_PROJECT_DIR = "/opt/airflow/app/dbt"
DBT_BIN = "/opt/airflow/dbt_venv/bin/dbt"
SPARK_CONTAINER = os.environ.get("SPARK_CONTAINER_NAME", "transit_spark")


def run_in_spark(module: str, *args: str) -> None:
    """Запускает Python-модуль в выделенном контейнере Spark и стримит его логи в Airflow."""
    client = docker.from_env()
    try:
        container = client.containers.get(SPARK_CONTAINER)
        exec_obj = client.api.exec_create(
            container.id,
            ["python", "-u", "-m", module, *args],
        )
        for chunk in client.api.exec_start(exec_obj["Id"], stream=True):
            print(chunk.decode("utf-8", errors="replace"), end="", flush=True)

        exit_code = client.api.exec_inspect(exec_obj["Id"])["ExitCode"]
        if exit_code != 0:
            raise RuntimeError(f"Spark task `{module}` failed with exit code {exit_code}")
    finally:
        client.close()


def run_dbt(*args: str) -> None:
    """Запускает команду dbt против Trino из изолированного dbt_venv со стримингом логов."""
    cmd = [
        DBT_BIN,
        *args,
        "--project-dir",
        DBT_PROJECT_DIR,
        "--profiles-dir",
        DBT_PROJECT_DIR,
    ]
    with subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    ) as proc:
        if proc.stdout is not None:
            for line in proc.stdout:
                print(line, end="", flush=True)
        returncode = proc.wait()
    if returncode != 0:
        raise subprocess.CalledProcessError(returncode, cmd)
