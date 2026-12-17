"""
process_matches.py
==================
Convierte los JSON de data/raw/ en una tabla (CSV) con UNA FILA POR PARTIDA Y MINUTO.

    match_id | patch | minute | gold_diff | xp_diff | ... | blue_win

Todas las variables "_diff" se calculan como  equipo AZUL (100) - equipo ROJO (200)
y SOLO con información disponible hasta el minuto t (sin fuga de datos).

No se guarda ningún nombre de jugador ni puuid: la tabla es anónima.

USO
    python process_matches.py
"""

import json
from collections import Counter
from pathlib import Path

import pandas as pd

RAW_DIR = Path("data/raw")
INDEX_FILE = Path("data/state/index.jsonl")
OUT_FILE = Path("data/processed/dataset.csv")

# Minutos de corte (coinciden con docs/definicion_problema.md).
CORTES = [5, 10, 15, 20, 25]

# Tipos de monstruo épico que contamos y el nombre de columna que les damos.
# Los nombres de tipo son los que devuelve la API; el script imprime al final
# los que realmente aparecen en tus datos para que puedas comprobarlo.
MONSTRUOS = {
    "DRAGON": "dragones_diff",
    "RIFTHERALD": "heraldos_diff",
    "BARON_NASHOR": "barones_diff",
    "HORDE": "larvas_diff",
}

AZUL, ROJO = 100, 200


def otro(equipo):
    """Devuelve el equipo contrario."""
    return ROJO if equipo == AZUL else AZUL


# ----------------------------------------------------------------------
# CÁLCULO DE VARIABLES EN UN MINUTO t
# ----------------------------------------------------------------------
def features_en_minuto(match, timeline, t):
    """
    Devuelve un dict con las variables de una partida en el minuto t, o None
    si esa partida no tiene un frame válido en ese minuto.

    GARANTÍA ANTI-FUGA: solo se usan
      - el frame número t (la "foto" del minuto t), y
      - los eventos cuyo timestamp es <= al del frame t.
    Nada de lo que ocurra después puede influir en el resultado
    (lo comprueba test_no_leakage.py).
    """
    frames = timeline["info"]["frames"]
    if t >= len(frames):
        return None

    frame = frames[t]
    T = frame["timestamp"]  # milisegundos desde el inicio de la partida

    # El último frame de la partida es la "foto final" y no cae en un minuto
    # exacto. Si el timestamp no coincide (margen de 5 s), descartamos el corte.
    if abs(T - t * 60_000) > 5_000:
        return None

    # participantId (1..10) -> equipo (100 o 200), tomado del resumen de la partida.
    equipo_de = {p["participantId"]: p["teamId"] for p in match["info"]["participants"]}

    # --- Variables del frame (estado acumulado en el minuto t) ---
    oro = {AZUL: 0, ROJO: 0}
    xp = {AZUL: 0, ROJO: 0}
    nivel = {AZUL: 0, ROJO: 0}
    subditos = {AZUL: 0, ROJO: 0}
    for pid, pf in frame["participantFrames"].items():
        eq = equipo_de[int(pid)]
        oro[eq] += pf["totalGold"]
        xp[eq] += pf["xp"]
        nivel[eq] += pf["level"]
        subditos[eq] += pf["minionsKilled"] + pf["jungleMinionsKilled"]

    # --- Variables de eventos (acumulados hasta T) ---
    kills = {AZUL: 0, ROJO: 0}
    asistencias = {AZUL: 0, ROJO: 0}
    torres = {AZUL: 0, ROJO: 0}      # torres DESTRUIDAS por cada equipo
    placas = {AZUL: 0, ROJO: 0}      # placas de torreta destruidas por cada equipo
    monstruos = {m: {AZUL: 0, ROJO: 0} for m in MONSTRUOS}

    # frames[:t+1] ya excluye los frames posteriores; el filtro por timestamp es un cinturón extra.
    for fr in frames[: t + 1]:
        for ev in fr["events"]:
            if ev["timestamp"] > T:
                continue
            tipo = ev["type"]

            if tipo == "CHAMPION_KILL":
                asesino = ev.get("killerId", 0)   # 0 = sin campeón (torre, súbdito...)
                if asesino in equipo_de:
                    kills[equipo_de[asesino]] += 1
                for a in ev.get("assistingParticipantIds", []):
                    if a in equipo_de:
                        asistencias[equipo_de[a]] += 1

            elif tipo == "BUILDING_KILL" and ev.get("buildingType") == "TOWER_BUILDING":
                # teamId = equipo DUEÑO de la torre destruida -> la destruyó el contrario.
                torres[otro(ev["teamId"])] += 1

            elif tipo == "TURRET_PLATE_DESTROYED":
                placas[otro(ev["teamId"])] += 1

            elif tipo == "ELITE_MONSTER_KILL":
                eq = ev.get("killerTeamId")
                mt = ev.get("monsterType")
                if eq in (AZUL, ROJO) and mt in monstruos:
                    monstruos[mt][eq] += 1

    feats = {
        "gold_diff": oro[AZUL] - oro[ROJO],
        "xp_diff": xp[AZUL] - xp[ROJO],
        "level_avg_diff": (nivel[AZUL] - nivel[ROJO]) / 5,
        "cs_diff": subditos[AZUL] - subditos[ROJO],
        "kills_diff": kills[AZUL] - kills[ROJO],
        "assists_diff": asistencias[AZUL] - asistencias[ROJO],
        "torres_diff": torres[AZUL] - torres[ROJO],
        "placas_diff": placas[AZUL] - placas[ROJO],
    }
    for mt, columna in MONSTRUOS.items():
        feats[columna] = monstruos[mt][AZUL] - monstruos[mt][ROJO]
    return feats


# Columnas que NUNCA deben ser variables de entrada (el test las vigila).
COLUMNAS_PROHIBIDAS = {"duracion", "duration", "game_duration", "gameDuration"}


# ----------------------------------------------------------------------
# LECTURA DE DATOS
# ----------------------------------------------------------------------
def leer_indice():
    """Devuelve los registros 'ok' de data/state/index.jsonl."""
    registros = []
    with open(INDEX_FILE, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea:
                r = json.loads(linea)
                if r["status"] == "ok":
                    registros.append(r)
    return registros


def cargar(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


# ----------------------------------------------------------------------
# PRINCIPAL
# ----------------------------------------------------------------------
def main():
    registros = leer_indice()
    print(f"Partidas válidas en el índice: {len(registros)}")

    filas = []
    monstruos_vistos = Counter()
    edificios_vistos = Counter()
    sin_archivos = 0

    for r in registros:
        mid = r["match_id"]
        ruta_m = RAW_DIR / f"{mid}_match.json"
        ruta_t = RAW_DIR / f"{mid}_timeline.json"
        if not (ruta_m.exists() and ruta_t.exists()):
            sin_archivos += 1
            continue

        match = cargar(ruta_m)
        timeline = cargar(ruta_t)

        # Variable objetivo: 1 si ganó el equipo azul (100), 0 si ganó el rojo (200).
        ganador = next(t["teamId"] for t in match["info"]["teams"] if t["win"])
        azul_gana = int(ganador == AZUL)
        parche = ".".join(match["info"]["gameVersion"].split(".")[:2])

        # Inventario de tipos de evento (solo para diagnóstico al final).
        for fr in timeline["info"]["frames"]:
            for ev in fr["events"]:
                if ev["type"] == "ELITE_MONSTER_KILL":
                    monstruos_vistos[ev.get("monsterType")] += 1
                elif ev["type"] == "BUILDING_KILL":
                    edificios_vistos[ev.get("buildingType")] += 1

        for t in CORTES:
            feats = features_en_minuto(match, timeline, t)
            if feats is None:
                continue  # la partida terminó antes de este minuto
            filas.append({"match_id": mid, "patch": parche, "minute": t, **feats,
                          "blue_win": azul_gana})

    if sin_archivos:
        print(f"AVISO: {sin_archivos} partidas del índice no tienen archivos en data/raw/")

    df = pd.DataFrame(filas)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT_FILE, index=False)
    print(f"\nTabla guardada en {OUT_FILE}: {df.shape[0]} filas x {df.shape[1]} columnas")

    # ------------------------------------------------------------------
    # INFORME DE CALIDAD
    # ------------------------------------------------------------------
    print("\n=== INFORME ===")
    print("Filas por minuto de corte (las partidas cortas no aportan a los minutos altos):")
    print(df.groupby("minute")["match_id"].nunique().to_string())

    print(f"\nProporción de victorias del equipo azul: {df.drop_duplicates('match_id')['blue_win'].mean():.3f}")
    print("Valores nulos por columna (debería ser todo 0):")
    print(df.isna().sum().to_string())

    # Comprobación de coherencia (NO es el modelo): ¿acierta quien va por delante en oro?
    df["_azul_por_delante"] = (df["gold_diff"] > 0).astype(int)
    acierto = (df["_azul_por_delante"] == df["blue_win"]).groupby(df["minute"]).mean()
    print("\nComprobación de coherencia: % de veces que gana el equipo con más oro")
    print(acierto.round(3).to_string())

    print("\nTipos de monstruo épico en tus datos:", dict(monstruos_vistos))
    print("Tipos de edificio destruido en tus datos:", dict(edificios_vistos))
    print("Parches:", df.drop_duplicates("match_id")["patch"].value_counts().to_dict())


if __name__ == "__main__":
    main()