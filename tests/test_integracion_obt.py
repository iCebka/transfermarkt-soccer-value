import csv
import json

import httpx
import pandas as pd
import pytest

from src.ingesta_kestra import descargar, esperar, lanzar
from src.preparar_obt import esquema_obt, etapas_obt, preparar_obt


def crear_obt(archivo, datos):
    base, insumos, textos = esquema_obt()
    columnas = [*base, *insumos]
    with archivo.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columnas)
        writer.writeheader()
        for id_jugador, altura in datos:
            fila = dict.fromkeys(columnas, 1)
            fila.update(dict.fromkeys(textos, "2018-01-01"))
            fila.update(PLAYER_ID=id_jugador, HEIGHT_IN_CM=altura, EDAD=26 + id_jugador, POSITION="Midfield")
            writer.writerow(fila)


def test_preparar_obt_cero_exclusiones_y_conteos_decimales(tmp_path):
    obt = tmp_path / "obt.csv"
    resultado = tmp_path / "salida"
    resultado.mkdir()
    crear_obt(obt, [(1, 180), (2, 190)])

    assert preparar_obt(obt, resultado) == {"filas_obt": 2, "filas_excluidas": 0, "filas_modelo": 2}
    assert pd.read_csv(resultado / "06_filas_excluidas.csv").empty
    modelo = pd.read_csv(resultado / "08_dataset_modelo.csv", dtype=str)
    assert modelo.EDAD_CUADRADA.tolist() == ["729", "784"]
    assert modelo.N_TRANSFER_HIST.tolist() == ["1.0", "1.0"]


def test_rechaza_duplicado_entre_bloques(tmp_path):
    obt = tmp_path / "obt.csv"
    crear_obt(obt, [(1, 180), (1, 95)])
    with pytest.raises(ValueError, match="entre bloques"):
        list(etapas_obt(obt, tamano=1))


def test_descarga_la_salida_de_la_ejecucion(tmp_path):
    pendientes = iter(["RUNNING", "SUCCESS"])
    uri = "kestra:///company/team/obt.csv"

    def respuesta(request):
        if request.method == "POST":
            assert request.url.path.endswith("/company.team/elt_football_it1")
            assert b'refresh' in request.content
            return httpx.Response(200, json={"id": "ABC"})
        if request.url.path.endswith("/file"):
            assert request.url.params["path"] == uri
            return httpx.Response(200, content=b"jugador\n1\n")
        assert request.url.path.endswith("/ABC")
        return httpx.Response(200, json={
            "namespace": "company.team", "flowId": "elt_football_it1", "state": {"current": next(pendientes)},
            "outputs": {"dataset_base": uri},
        })

    with httpx.Client(base_url="http://test/api/v1/main/executions/", transport=httpx.MockTransport(respuesta)) as cliente:
        ejecucion = lanzar(cliente)
        estado = esperar(cliente, ejecucion, intervalo=0)
        archivo = tmp_path / "obt.csv"
        descargar(cliente, ejecucion, estado["outputs"]["dataset_base"], archivo)
    assert archivo.read_text() == "jugador\n1\n"


def test_rechaza_ejecucion_de_otro_flujo():
    respuesta = {"namespace": "company.team", "flowId": "otro", "state": {"current": "SUCCESS"}}
    with httpx.Client(base_url="http://test/", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, content=json.dumps(respuesta)),
    )) as cliente, pytest.raises(ValueError, match="no corresponde"):
        esperar(cliente, "ABC", intervalo=0)
