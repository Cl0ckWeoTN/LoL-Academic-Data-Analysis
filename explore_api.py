"""
explore_api.py
==============
Primer script de exploración de la API de Riot Games para el TFM.

OBJETIVO: no es descargar datos de forma masiva, sino comprobar
  1. que la API key funciona,
  2. qué campos devuelve cada endpoint,
  3. si el timeline (datos minuto a minuto) está disponible,
  4. cuánto pesan los archivos.

FLUJO DEL SCRIPT
  Liga Challenger  ->  un jugador (puuid)  ->  IDs de sus partidas
        ->  resumen de una partida + su timeline  ->  guardado en data/raw/
"""

import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import requests
from dotenv import load_dotenv

# ----------------------------------------------------------------------
# 1. CONFIGURACIÓN
# ----------------------------------------------------------------------

# load_dotenv() busca un archivo ".env" y carga sus líneas CLAVE=VALOR
# como variables de entorno del proceso. Así la clave nunca aparece en
# el código (y por tanto tampoco en GitHub).
load_dotenv()

# os.getenv("NOMBRE", "valor_por_defecto") lee una variable de entorno.
API_KEY = os.getenv("RIOT_API_KEY")
REGION = os.getenv("RIOT_REGION", "europe")      # cuentas y partidas
PLATFORM = os.getenv("RIOT_PLATFORM", "euw1")    # ligas

# Fallar pronto y con un mensaje claro es mejor que un error críptico después.
if not API_KEY or "pon-aqui" in API_KEY:
    sys.exit("ERROR: falta RIOT_API_KEY. Copia .env.example a .env y pon tu clave.")

# ID de la cola "Clasificatoria en solitario" (SoloQ). Otras: 440 = flexible, 400 = normal.
QUEUE_SOLOQ = 420

# Carpeta donde guardaremos los JSON originales ("raw" = sin tocar).
# parents=True crea carpetas intermedias; exist_ok=True no falla si ya existe.
RAW_DIR = Path("data/raw")
RAW_DIR.mkdir(parents=True, exist_ok=True)

# Límite de la clave de desarrollo: 100 peticiones cada 120 s = 1 cada 1,2 s.
# Esperamos un poco más (1,25 s) para no rozar el límite nunca.
MIN_INTERVAL = 1.25

# Una "Session" reutiliza la conexión HTTP entre peticiones (más rápido)
# y nos permite fijar la cabecera de autenticación UNA sola vez.
session = requests.Session()
session.headers.update({"X-Riot-Token": API_KEY})

# Instante (monotonic) de la última petición, para el control de ritmo.
_last_request_time = 0.0


# ----------------------------------------------------------------------
# 2. FUNCIONES AUXILIARES
# ----------------------------------------------------------------------

def riot_get(url, params=None, max_retries=5):
    """
    Hace un GET a la API de Riot y devuelve el JSON ya convertido en dict/list.

    Gestiona por nosotros los problemas típicos:
      - Ritmo: espera lo necesario para no pasar del límite de peticiones.
      - 429 (Too Many Requests): espera el tiempo que Riot indica y reintenta.
      - 401/403: clave inválida o caducada -> se detiene con un aviso claro.
      - 404: el recurso no existe -> devuelve None.
      - 5xx o fallos de red: reintenta con espera creciente (1, 2, 4, 8... s).
    """
    global _last_request_time  # necesario para poder MODIFICAR la variable de fuera

    for intento in range(1, max_retries + 1):
        # --- Control de ritmo: si hace menos de MIN_INTERVAL de la última, esperamos ---
        espera = MIN_INTERVAL - (time.monotonic() - _last_request_time)
        if espera > 0:
            time.sleep(espera)

        try:
            # timeout evita que el script se quede colgado para siempre si no hay respuesta.
            resp = session.get(url, params=params, timeout=15)
        except requests.exceptions.RequestException as e:
            # Problema de red (sin internet, DNS, timeout...)
            print(f"  [red] {e} (intento {intento}/{max_retries})")
            time.sleep(2 ** intento)
            continue
        finally:
            # "finally" se ejecuta siempre: anotamos cuándo fue esta petición.
            _last_request_time = time.monotonic()

        codigo = resp.status_code

        if codigo == 200:
            return resp.json()  # convierte el texto JSON en dict/list de Python

        if codigo == 429:
            # Riot indica en la cabecera "Retry-After" cuántos segundos esperar.
            segundos = float(resp.headers.get("Retry-After", 5))
            print(f"  [429] Límite superado, esperando {segundos:.0f} s...")
            time.sleep(segundos)
            continue

        if codigo in (401, 403):
            sys.exit(
                f"ERROR {codigo}: clave inválida, caducada o sin permiso para este endpoint. "
                "Revisa que RIOT_API_KEY en tu .env sea la correcta (si usas una "
                "Development key, caduca cada 24 h) y que tu producto tenga acceso a la API."
            )

        if codigo == 404:
            print(f"  [404] No encontrado: {url}")
            return None

        if codigo >= 500:
            print(f"  [{codigo}] Error del servidor de Riot (intento {intento}/{max_retries})")
            time.sleep(2 ** intento)
            continue

        # Cualquier otro código (400, 415...) lanza una excepción con el detalle.
        resp.raise_for_status()

    raise RuntimeError(f"Se agotaron los {max_retries} reintentos para {url}")


def guardar_json(datos, nombre_archivo):
    """
    Guarda 'datos' en data/raw/<nombre_archivo>.
    Conservamos los JSON originales para NO tener que volver a descargarlos
    si más adelante decidimos usar otras variables.
    """
    ruta = RAW_DIR / nombre_archivo
    with open(ruta, "w", encoding="utf-8") as f:
        # ensure_ascii=False conserva tildes/ñ; no usamos indent para ahorrar espacio.
        json.dump(datos, f, ensure_ascii=False)
    kb = ruta.stat().st_size / 1024
    print(f"  Guardado {ruta}  ({kb:.0f} KB)")
    return ruta


# ----------------------------------------------------------------------
# 3. FLUJO PRINCIPAL
# ----------------------------------------------------------------------

def main():
    # ---- PASO 1: jugadores de élite (League-V4, servidor de PLATAFORMA) ----
    print("\n[1] Descargando la liga Challenger...")
    url_liga = (
        f"https://{PLATFORM}.api.riotgames.com"
        "/lol/league/v4/challengerleagues/by-queue/RANKED_SOLO_5x5"
    )
    liga = riot_get(url_liga)
    entradas = liga["entries"]  # lista con un dict por jugador
    print(f"  Jugadores en Challenger: {len(entradas)}")
    # Mostramos qué campos trae cada jugador: así vemos si hay "puuid" directamente.
    print(f"  Campos de cada jugador: {list(entradas[0].keys())}")

    # ---- PASO 2: obtener el PUUID de un jugador ----
    # El PUUID es el identificador universal y permanente de una cuenta;
    # es el que necesita Match-V5 para listar partidas.
    jugador = entradas[0]
    puuid = jugador.get("puuid")

    if not puuid and "summonerId" in jugador:
        # Plan B: si la liga solo da summonerId, lo convertimos en puuid con Summoner-V4.
        print("\n[2] La liga no trae puuid; consultando Summoner-V4...")
        url_summ = (
            f"https://{PLATFORM}.api.riotgames.com"
            f"/lol/summoner/v4/summoners/{jugador['summonerId']}"
        )
        puuid = riot_get(url_summ)["puuid"]

    if not puuid:
        sys.exit("No se pudo obtener un puuid. Revisa los campos impresos arriba "
                 "y la documentación de Riot: la API puede haber cambiado.")
    print(f"  PUUID elegido: {puuid[:12]}...")  # solo mostramos el inicio

    # ---- PASO 3: IDs de sus últimas partidas (Match-V5, servidor REGIONAL) ----
    print("\n[3] Listando sus últimas partidas de SoloQ...")
    url_ids = (
        f"https://{REGION}.api.riotgames.com"
        f"/lol/match/v5/matches/by-puuid/{puuid}/ids"
    )
    # params se añade a la URL como ?queue=420&start=0&count=5
    #   queue -> solo partidas de SoloQ
    #   start -> desde qué posición del historial empezar (0 = la más reciente)
    #   count -> cuántos IDs devolver (máx. 100 por llamada)
    ids_partidas = riot_get(url_ids, params={"queue": QUEUE_SOLOQ, "start": 0, "count": 5})
    print(f"  IDs obtenidos: {ids_partidas}")
    if not ids_partidas:
        sys.exit("Este jugador no tiene partidas de SoloQ recientes. Prueba con otro.")

    match_id = ids_partidas[0]  # trabajamos con la primera para explorar

    # ---- PASO 4: resumen final de la partida ----
    print(f"\n[4] Descargando resumen de {match_id}...")
    partida = riot_get(f"https://{REGION}.api.riotgames.com/lol/match/v5/matches/{match_id}")
    guardar_json(partida, f"{match_id}_match.json")

    info = partida["info"]
    print(f"  Duración: {info['gameDuration'] // 60} min {info['gameDuration'] % 60} s")
    print(f"  Parche (gameVersion): {info['gameVersion']}")
    print(f"  Cola (queueId): {info['queueId']}")
    # info["teams"] tiene 2 equipos (ids 100 = azul, 200 = rojo), cada uno con "win".
    ganador = next(t["teamId"] for t in info["teams"] if t["win"])
    print(f"  Equipo ganador: {ganador}  <- ESTA es la variable objetivo del modelo")
    print(f"  Campos por participante: {len(info['participants'][0])}")

    # ---- PASO 5: timeline minuto a minuto (la clave para predecir durante la partida) ----
    print(f"\n[5] Descargando timeline de {match_id}...")
    timeline = riot_get(
        f"https://{REGION}.api.riotgames.com/lol/match/v5/matches/{match_id}/timeline"
    )
    guardar_json(timeline, f"{match_id}_timeline.json")

    frames = timeline["info"]["frames"]
    # Cada "frame" es una foto del estado de la partida (normalmente 1 por minuto).
    print(f"  Número de frames: {len(frames)}")

    # Dentro de cada frame, "participantFrames" tiene a los 10 jugadores (claves "1".."10").
    # Aquí están oro, experiencia, nivel, súbditos... = candidatas a variables del modelo.
    ejemplo = frames[10]["participantFrames"]["1"]  # jugador 1 en el frame ~minuto 10
    print(f"  Campos por jugador y frame: {list(ejemplo.keys())}")
    print(f"  Oro total del jugador 1 en el frame 10: {ejemplo['totalGold']}")

    # Los "events" son sucesos puntuales: kills, torres, dragones... Contamos de qué tipo hay.
    tipos = Counter(ev["type"] for fr in frames for ev in fr["events"])
    print("  Tipos de eventos más frecuentes:")
    for tipo, n in tipos.most_common(8):
        print(f"    {tipo}: {n}")

    print("\nListo. Revisa data/raw/ para ver los JSON originales.")


# Esto hace que main() solo se ejecute al lanzar "python explore_api.py",
# y NO si otro archivo hace "import explore_api".
if __name__ == "__main__":
    main()