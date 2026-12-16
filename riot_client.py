"""
riot_client.py
==============
Cliente reutilizable para la API de Riot Games.

Reúne lo que ya vimos en explore_api.py (configuración desde .env, control del
ritmo, reintentos y manejo de errores) para que cualquier script del proyecto
lo pueda importar:

    import riot_client as riot
    datos = riot.riot_get(url)

Novedad respecto a explore_api.py: en la primera respuesta lee la cabecera
X-App-Rate-Limit con los límites REALES de tu clave y ajusta el ritmo solo.
"""

import json
import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

# ----------------------------------------------------------------------
# CONFIGURACIÓN (se ejecuta una vez, al importar el módulo)
# ----------------------------------------------------------------------
load_dotenv()  # carga las variables del archivo .env

API_KEY = os.getenv("RIOT_API_KEY")
REGION = os.getenv("RIOT_REGION", "europe")      # cuentas y partidas
PLATFORM = os.getenv("RIOT_PLATFORM", "euw1")    # ligas

if not API_KEY or "pon-aqui" in API_KEY:
    sys.exit("ERROR: falta RIOT_API_KEY. Copia .env.example a .env y pon tu clave.")

# Carpeta de los JSON originales (sin tocar).
RAW_DIR = Path("data/raw")
RAW_DIR.mkdir(parents=True, exist_ok=True)

# Segundos mínimos entre peticiones. Valor inicial prudente; se recalcula
# automáticamente con los límites reales de tu clave (ver _ajustar_ritmo).
_min_interval = 1.25
_limites_leidos = False
_last_request_time = 0.0

# Una Session reutiliza la conexión HTTP y fija la cabecera de autenticación.
session = requests.Session()
session.headers.update({"X-Riot-Token": API_KEY})


# ----------------------------------------------------------------------
# CONTROL DEL RITMO
# ----------------------------------------------------------------------
def _ajustar_ritmo(headers):
    """
    Lee X-App-Rate-Limit (p. ej. "20:1,100:120", que significa "20 peticiones
    cada 1 s Y 100 peticiones cada 120 s") y calcula cada cuánto podemos pedir.

    Para cada tramo "limite:ventana", el intervalo mínimo es ventana/limite:
        20:1    -> 1/20   = 0,05 s
        100:120 -> 120/100 = 1,20 s
    El más restrictivo manda (el mayor). Añadimos un 5 % de margen.
    Solo se ejecuta una vez, en la primera respuesta que traiga la cabecera.
    """
    global _min_interval, _limites_leidos
    if _limites_leidos:
        return
    cabecera = headers.get("X-App-Rate-Limit")
    if not cabecera:
        return
    _limites_leidos = True
    print(f"  Límites de tu clave (X-App-Rate-Limit): {cabecera}")
    try:
        intervalos = []
        for tramo in cabecera.split(","):
            limite, ventana = tramo.split(":")
            intervalos.append(int(ventana) / int(limite))
        _min_interval = max(intervalos) * 1.05
        print(f"  Ritmo ajustado: 1 petición cada {_min_interval:.2f} s")
    except ValueError:
        print("  No pude interpretar la cabecera; mantengo el ritmo por defecto.")


# ----------------------------------------------------------------------
# PETICIONES
# ----------------------------------------------------------------------
def riot_get(url, params=None, max_retries=5):
    """
    GET a la API de Riot. Devuelve el JSON (dict/list), o None si da 404.

    Gestiona: ritmo, 429 (espera lo que indique Retry-After), 401/403 (se
    detiene con aviso), 404 (devuelve None), 5xx y fallos de red (reintenta
    con espera creciente: 2, 4, 8... s).
    """
    global _last_request_time

    for intento in range(1, max_retries + 1):
        # Esperar lo necesario desde la última petición.
        espera = _min_interval - (time.monotonic() - _last_request_time)
        if espera > 0:
            time.sleep(espera)

        try:
            resp = session.get(url, params=params, timeout=15)
        except requests.exceptions.RequestException as e:
            print(f"  [red] {e} (intento {intento}/{max_retries})")
            time.sleep(2 ** intento)
            continue
        finally:
            _last_request_time = time.monotonic()

        codigo = resp.status_code

        if codigo == 200:
            _ajustar_ritmo(resp.headers)
            return resp.json()

        if codigo == 429:
            segundos = float(resp.headers.get("Retry-After", 5))
            print(f"  [429] Límite superado, esperando {segundos:.0f} s...")
            time.sleep(segundos)
            continue

        if codigo in (401, 403):
            sys.exit(
                f"ERROR {codigo}: clave inválida, caducada o sin permiso para este "
                "endpoint. Revisa RIOT_API_KEY en tu .env."
            )

        if codigo == 404:
            return None

        if codigo >= 500:
            print(f"  [{codigo}] Error del servidor de Riot (intento {intento}/{max_retries})")
            time.sleep(2 ** intento)
            continue

        resp.raise_for_status()  # cualquier otro código: error con detalle

    raise RuntimeError(f"Se agotaron los {max_retries} reintentos para {url}")


# ----------------------------------------------------------------------
# GUARDADO
# ----------------------------------------------------------------------
def guardar_json(datos, ruta):
    """
    Guarda 'datos' como JSON en 'ruta' de forma ATÓMICA: primero escribe en un
    archivo temporal y, cuando está completo, lo renombra al nombre definitivo.
    Así, si el script se corta a mitad de escritura, nunca queda un JSON
    a medias que parezca válido.
    """
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False)
    tmp.replace(ruta)  # reemplaza el destino si ya existía (también en Windows)