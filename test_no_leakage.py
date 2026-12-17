"""
test_no_leakage.py
==================
Comprueba que NO hay fuga de datos: las variables calculadas para el minuto t
deben ser idénticas aunque borremos todo lo que ocurre después de ese minuto.

Si alguna variable "mirase al futuro", al recortar la partida su valor cambiaría
y el test fallaría.

USO
    python test_no_leakage.py
"""

import copy
import json
import random
from pathlib import Path

import process_matches as pm

N_PARTIDAS = 50  # partidas a comprobar (elegidas al azar, con semilla fija)


def recortar(timeline, t):
    """Copia del timeline SIN ningún dato posterior al minuto t."""
    recortado = copy.deepcopy(timeline)
    frames = recortado["info"]["frames"][: t + 1]       # fuera los frames futuros
    T = frames[t]["timestamp"]
    for fr in frames:
        fr["events"] = [ev for ev in fr["events"] if ev["timestamp"] <= T]
    recortado["info"]["frames"] = frames
    return recortado


def main():
    archivos = sorted(pm.RAW_DIR.glob("*_match.json"))
    random.Random(0).shuffle(archivos)

    comprobaciones = 0
    for ruta_match in archivos[:N_PARTIDAS]:
        mid = ruta_match.name.replace("_match.json", "")
        ruta_tl = pm.RAW_DIR / f"{mid}_timeline.json"
        if not ruta_tl.exists():
            continue

        match = json.loads(ruta_match.read_text(encoding="utf-8"))
        timeline = json.loads(ruta_tl.read_text(encoding="utf-8"))

        for t in pm.CORTES:
            completo = pm.features_en_minuto(match, timeline, t)
            if completo is None:
                continue
            truncado = pm.features_en_minuto(match, recortar(timeline, t), t)
            assert completo == truncado, (
                f"FUGA DE DATOS en {mid}, minuto {t}: las variables cambian al "
                f"quitar el futuro.\n  completo: {completo}\n  recortado: {truncado}"
            )
            comprobaciones += 1

    # Segunda comprobación: ninguna columna de entrada puede ser una "prohibida".
    ejemplo = pm.features_en_minuto(
        json.loads(archivos[0].read_text(encoding="utf-8")),
        json.loads((pm.RAW_DIR / archivos[0].name.replace("_match", "_timeline")).read_text(encoding="utf-8")),
        pm.CORTES[0],
    )
    prohibidas = set(ejemplo) & pm.COLUMNAS_PROHIBIDAS
    assert not prohibidas, f"Hay columnas prohibidas entre las variables: {prohibidas}"

    print(f"OK: {comprobaciones} comprobaciones (partida x minuto) sin fuga de datos.")


if __name__ == "__main__":
    main()