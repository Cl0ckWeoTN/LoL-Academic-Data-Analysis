"""
download_matches.py
===================
Descarga por lotes partidas de SoloQ de jugadores de élite, con su timeline.

FASES
  A. Obtener jugadores de la liga Challenger (opcionalmente Grandmaster).
  B. Listar las últimas partidas de cada jugador y juntar IDs candidatos
     (un set elimina duplicados: la misma partida aparece en el historial de
     sus 10 participantes).
  C. Para cada ID candidato: descargar el resumen, aplicar filtros y, solo si
     es válida, descargar su timeline y guardar ambos archivos.

REANUDABLE
  Todo el progreso se guarda en data/state/. Si cierras el script (Ctrl+C) o
  se corta, al volver a lanzarlo continúa donde se quedó sin repetir peticiones.

USO
    python download_matches.py --target 5      # prueba pequeña (empieza por aquí)
    python download_matches.py --target 1000   # muestra del TFM
"""

import argparse
import json
import random
from collections import Counter
from pathlib import Path

import riot_client as riot

# ----------------------------------------------------------------------
# PARÁMETROS (coinciden con docs/definicion_problema.md)
# ----------------------------------------------------------------------
QUEUE_SOLOQ = 420            # clasificatoria en solitario
MIN_DURATION_S = 15 * 60     # descarta remakes y partidas de menos de 15 min
POOL_FACTOR = 1.5            # reunir 1,5x IDs candidatos por los que se descartarán
SEED = 42                    # semilla: el orden aleatorio será reproducible

STATE_DIR = Path("data/state")
STATE_FILE = STATE_DIR / "state.json"      # jugadores ya listados + IDs candidatos
INDEX_FILE = STATE_DIR / "index.jsonl"     # una línea por partida procesada


# ----------------------------------------------------------------------
# ESTADO (para poder parar y reanudar)
# ----------------------------------------------------------------------
def cargar_estado():
    """Lee state.json; si no existe, empieza desde cero."""
    if STATE_FILE.exists():
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"players_done": [], "match_ids": []}


def guardar_estado(estado):
    riot.guardar_json(estado, STATE_FILE)


def cargar_indice():
    """
    Lee index.jsonl. Formato JSON Lines: cada línea es un JSON independiente.
    Se usa porque se puede AÑADIR una línea por partida sin reescribir el
    archivo entero, y si el script se corta solo se pierde, como mucho, la
    última línea. Devuelve {match_id: registro}.
    """
    indice = {}
    if INDEX_FILE.exists():
        with open(INDEX_FILE, encoding="utf-8") as f:
            for linea in f:
                linea = linea.strip()
                if linea:
                    registro = json.loads(linea)
                    indice[registro["match_id"]] = registro
    return indice


def anotar(registro):
    """Añade una línea al índice y la fuerza a disco al momento."""
    INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(INDEX_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        f.flush()


# ----------------------------------------------------------------------
# FASE A: jugadores
# ----------------------------------------------------------------------
def obtener_jugadores(incluir_grandmaster):
    """Devuelve la lista de puuid de las ligas elegidas, en orden aleatorio reproducible."""
    ligas = ["challengerleagues"]
    if incluir_grandmaster:
        ligas.append("grandmasterleagues")

    puuids = []
    for liga in ligas:
        url = (f"https://{riot.PLATFORM}.api.riotgames.com"
               f"/lol/league/v4/{liga}/by-queue/RANKED_SOLO_5x5")
        datos = riot.riot_get(url)
        puuids += [e["puuid"] for e in datos["entries"] if "puuid" in e]
        print(f"  {liga}: {len(datos['entries'])} jugadores")

    puuids = sorted(set(puuids))            # sin repetidos y orden estable...
    random.Random(SEED).shuffle(puuids)     # ...y luego barajado con semilla fija
    return puuids


# ----------------------------------------------------------------------
# FASE B: IDs candidatos
# ----------------------------------------------------------------------
def listar_partidas(estado, jugadores, tamano_pool, por_jugador):
    """
    Pide a cada jugador sus últimas partidas de SoloQ y acumula los IDs en
    estado["match_ids"] hasta alcanzar 'tamano_pool'. Guarda el estado tras
    cada jugador.
    """
    hechos = set(estado["players_done"])
    candidatos = set(estado["match_ids"])

    for puuid in jugadores:
        if len(candidatos) >= tamano_pool:
            break
        if puuid in hechos:
            continue

        url = (f"https://{riot.REGION}.api.riotgames.com"
               f"/lol/match/v5/matches/by-puuid/{puuid}/ids")
        ids = riot.riot_get(url, params={"queue": QUEUE_SOLOQ, "start": 0,
                                         "count": por_jugador}) or []
        candidatos.update(ids)
        hechos.add(puuid)

        estado["players_done"] = sorted(hechos)
        estado["match_ids"] = sorted(candidatos)
        guardar_estado(estado)
        print(f"  Jugadores listados: {len(hechos)} | IDs únicos: {len(candidatos)}")

    return estado


# ----------------------------------------------------------------------
# FASE C: descarga y filtrado
# ----------------------------------------------------------------------
def procesar_partida(match_id):
    """
    Descarga y valida UNA partida. Devuelve el registro para el índice.

    Orden pensado para ahorrar peticiones: primero el resumen (1 petición); si
    no pasa los filtros, NO se pide el timeline.
    """
    base = f"https://{riot.REGION}.api.riotgames.com/lol/match/v5/matches/{match_id}"

    partida = riot.riot_get(base)
    if partida is None:
        return {"match_id": match_id, "status": "descartada", "motivo": "resumen no disponible"}

    info = partida["info"]
    duracion = info["gameDuration"]
    parche = ".".join(info["gameVersion"].split(".")[:2])   # "16.24.845.1217" -> "16.24"

    if info["queueId"] != QUEUE_SOLOQ:
        return {"match_id": match_id, "status": "descartada", "motivo": "cola distinta de SoloQ"}
    if duracion < MIN_DURATION_S:
        return {"match_id": match_id, "status": "descartada",
                "motivo": "duración < 15 min (remake o rendición)",
                "parche": parche, "duracion_s": duracion}

    timeline = riot.riot_get(base + "/timeline")
    if timeline is None:
        return {"match_id": match_id, "status": "descartada", "motivo": "timeline no disponible"}

    # Todo correcto: se guardan los dos archivos. Solo las partidas "ok" tienen archivos.
    riot.guardar_json(timeline, riot.RAW_DIR / f"{match_id}_timeline.json")
    riot.guardar_json(partida, riot.RAW_DIR / f"{match_id}_match.json")

    ganador = next(t["teamId"] for t in info["teams"] if t["win"])
    return {"match_id": match_id, "status": "ok", "parche": parche,
            "duracion_s": duracion, "equipo_ganador": ganador}


def descargar(candidatos, indice, objetivo):
    """Procesa candidatos en orden aleatorio hasta reunir 'objetivo' partidas válidas."""
    pendientes = [m for m in candidatos if m not in indice]
    random.Random(SEED).shuffle(pendientes)   # mezcla jugadores y fechas, no solo los primeros

    validas = sum(1 for r in indice.values() if r["status"] == "ok")
    print(f"\nPartidas válidas ya descargadas: {validas}/{objetivo} | pendientes de procesar: {len(pendientes)}")

    for match_id in pendientes:
        if validas >= objetivo:
            break
        registro = procesar_partida(match_id)
        anotar(registro)          # se anota SIEMPRE, también las descartadas, para no repetirlas
        indice[match_id] = registro
        if registro["status"] == "ok":
            validas += 1
        print(f"  [{validas}/{objetivo}] {match_id}: {registro['status']}"
              + (f" ({registro['motivo']})" if registro["status"] != "ok" else ""))

    return validas


def resumen(indice):
    """Imprime un resumen final con los datos que irán a la memoria del TFM."""
    ok = [r for r in indice.values() if r["status"] == "ok"]
    print("\n=== RESUMEN ===")
    print(f"Partidas procesadas: {len(indice)} | válidas: {len(ok)}")
    for motivo, n in Counter(r["motivo"] for r in indice.values()
                             if r["status"] != "ok").most_common():
        print(f"  Descartadas por '{motivo}': {n}")
    if ok:
        print("Parches:", dict(Counter(r["parche"] for r in ok)))
        print("Victorias por equipo (100=azul, 200=rojo):",
              dict(Counter(r["equipo_ganador"] for r in ok)))
        media = sum(r["duracion_s"] for r in ok) / len(ok) / 60
        print(f"Duración media: {media:.1f} min")


# ----------------------------------------------------------------------
# PRINCIPAL
# ----------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Descargador por lotes de partidas de LoL")
    parser.add_argument("--target", type=int, default=1000,
                        help="nº de partidas válidas que quieres reunir")
    parser.add_argument("--per-player", type=int, default=20,
                        help="nº de partidas recientes que se piden por jugador")
    parser.add_argument("--grandmaster", action="store_true",
                        help="incluir también Grandmaster además de Challenger")
    args = parser.parse_args()

    # Estimación orientativa para saber a qué atenerse (cada partida válida = 2 peticiones).
    segundos = args.target * 2 * 1.25
    print(f"Objetivo: {args.target} partidas válidas "
          f"(tiempo orientativo: unos {segundos / 60:.0f} min, sin contar la fase B)")

    estado = cargar_estado()
    indice = cargar_indice()

    try:
        print("\n[A] Obteniendo jugadores...")
        jugadores = obtener_jugadores(args.grandmaster)

        print("\n[B] Listando partidas candidatas...")
        tamano_pool = int(args.target * POOL_FACTOR)
        estado = listar_partidas(estado, jugadores, tamano_pool, args.per_player)

        print("\n[C] Descargando partidas...")
        validas = descargar(estado["match_ids"], indice, args.target)
        if validas < args.target:
            print(f"\nAVISO: solo hay {validas} válidas con los candidatos actuales. "
                  "Vuelve a lanzar con --grandmaster o más --per-player para ampliar.")
    except KeyboardInterrupt:
        # Ctrl+C: salida limpia. Nada se pierde porque el progreso se guarda por partida.
        print("\nInterrumpido por el usuario. El progreso está guardado; vuelve a lanzar el script para continuar.")

    resumen(indice)


if __name__ == "__main__":
    main()