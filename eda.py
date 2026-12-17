"""
eda.py
======
Análisis exploratorio (EDA) de data/processed/dataset.csv.

Se puede usar de dos formas:
  1. Como script:           python eda.py
     (imprime estadísticas y guarda los gráficos en reports/figures/)
  2. Por celdas en VS Code: cada bloque "# %%" se puede ejecutar por separado
     con el botón "Run Cell" (necesita la extensión Jupyter). Los gráficos
     se muestran además en pantalla.

OBJETIVO: entender los datos ANTES de modelar. Buscamos:
  - problemas (nulos, duplicados, valores raros),
  - sesgos (equilibrio de victorias, qué partidas llegan a cada minuto),
  - qué variables parecen informativas y cuáles están muy correlacionadas.
"""

# %% 0. Configuración
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

DATA_FILE = Path("data/processed/dataset.csv")
FIG_DIR = Path("reports/figures")
FIG_DIR.mkdir(parents=True, exist_ok=True)

pd.set_option("display.width", 140)
pd.set_option("display.max_columns", 30)


def mostrar(nombre):
    """Guarda la figura actual en reports/figures/. En celdas interactivas la muestra;
    ejecutado como script, la cierra para no bloquear el programa."""
    plt.tight_layout()
    plt.savefig(FIG_DIR / nombre, dpi=150)
    try:
        get_ipython()  # solo existe en entornos interactivos (celdas de VS Code/Jupyter)
        plt.show()
    except NameError:
        plt.close()


# %% 1. Carga y vistazo general
df = pd.read_csv(DATA_FILE)
FEATURES = [c for c in df.columns if c.endswith("_diff")]   # todas las variables de entrada
MINUTOS = sorted(df["minute"].unique())

print(f"Filas: {len(df)} | Columnas: {df.shape[1]} | Partidas únicas: {df['match_id'].nunique()}")
print("\nTipos de dato:")
print(df.dtypes.to_string())
print("\nValores nulos por columna:")
print(df.isna().sum().to_string())

# Cada pareja (partida, minuto) debe aparecer una sola vez.
duplicadas = df.duplicated(["match_id", "minute"]).sum()
print(f"\nFilas duplicadas (match_id, minute): {duplicadas}  (debe ser 0)")

# Una partida solo puede tener un resultado: blue_win debe ser constante dentro de cada partida.
incoherentes = (df.groupby("match_id")["blue_win"].nunique() > 1).sum()
print(f"Partidas con resultado inconsistente: {incoherentes}  (debe ser 0)")

print("\nEstadísticos de las variables (todos los minutos juntos):")
print(df[FEATURES].describe().T.round(2).to_string())

# %% 2. Equilibrio de la variable objetivo
por_partida = df.drop_duplicates("match_id")
print(f"Victorias del equipo azul (por partida): {por_partida['blue_win'].mean():.3f}")

print("\nVictorias del azul por parche (nº de partidas y %):")
print(por_partida.groupby("patch")["blue_win"].agg(partidas="count", azul_gana="mean").round(3).to_string())

# %% 3. Cobertura por minuto (sesgo de supervivencia)
# Al minuto 25 solo llegan las partidas largas: la población de cada minuto es distinta.
# Esto importa para comparar el rendimiento del modelo entre minutos.
cobertura = df.groupby("minute").agg(partidas=("match_id", "nunique"),
                                      azul_gana=("blue_win", "mean")).round(3)
cobertura["% sobre el total"] = (100 * cobertura["partidas"] / df["match_id"].nunique()).round(1)
print("Partidas disponibles y % de victorias azules en cada minuto de corte:")
print(cobertura.to_string())

# %% 4. Variables dispersas: ¿cuántas filas tienen valor distinto de 0?
# Objetivos como barones o heraldos ocurren pocas veces, sobre todo en los primeros minutos.
no_cero = df.groupby("minute")[FEATURES].agg(lambda s: (s != 0).mean() * 100).round(1)
print("% de filas con valor distinto de 0, por variable y minuto:")
print(no_cero.T.to_string())

# %% 5. Distribución de la diferencia de oro por minuto, según quién gana
fig, axes = plt.subplots(1, len(MINUTOS), figsize=(3.2 * len(MINUTOS), 4), sharey=False)
for ax, m in zip(axes, MINUTOS):
    g = df[df["minute"] == m]
    ax.boxplot([g.loc[g["blue_win"] == 0, "gold_diff"], g.loc[g["blue_win"] == 1, "gold_diff"]])
    ax.set_xticklabels(["Gana rojo", "Gana azul"])
    ax.axhline(0, color="gray", lw=0.8)
    ax.set_title(f"Minuto {m}")
axes[0].set_ylabel("gold_diff (azul - rojo)")
fig.suptitle("Diferencia de oro según el equipo ganador")
mostrar("01_gold_diff_boxplot.png")

# %% 6. Probabilidad de victoria del azul según la ventaja de oro
# Dividimos gold_diff en 10 tramos (deciles) y calculamos qué % de veces gana el azul en cada uno.
plt.figure(figsize=(7, 5))
for m in MINUTOS:
    g = df[df["minute"] == m].copy()
    g["decil"] = pd.qcut(g["gold_diff"], 10, duplicates="drop")
    res = g.groupby("decil", observed=True).agg(oro=("gold_diff", "mean"), p=("blue_win", "mean"))
    plt.plot(res["oro"], res["p"], marker="o", label=f"min {m}")
plt.axhline(0.5, color="gray", lw=0.8)
plt.axvline(0, color="gray", lw=0.8)
plt.xlabel("gold_diff medio del tramo (azul - rojo)")
plt.ylabel("P(gana el azul)")
plt.title("Ventaja de oro y probabilidad de victoria")
plt.legend()
mostrar("02_prob_victoria_vs_oro.png")

# %% 7. Qué variables se relacionan más con ganar, según el minuto
corr_obj = pd.DataFrame({
    m: df[df["minute"] == m][FEATURES].corrwith(df[df["minute"] == m]["blue_win"])
    for m in MINUTOS
}).round(2)
print("Correlación de cada variable con blue_win, por minuto:")
print(corr_obj.to_string())

fig, ax = plt.subplots(figsize=(6, 6))
im = ax.imshow(corr_obj.values, cmap="RdBu_r", vmin=-1, vmax=1, aspect="auto")
ax.set_xticks(range(len(MINUTOS)), [f"min {m}" for m in MINUTOS])
ax.set_yticks(range(len(FEATURES)), FEATURES)
for i in range(len(FEATURES)):
    for j in range(len(MINUTOS)):
        ax.text(j, i, f"{corr_obj.values[i, j]:.2f}", ha="center", va="center", fontsize=8)
fig.colorbar(im)
ax.set_title("Correlación con blue_win")
mostrar("03_correlacion_con_victoria.png")

# %% 8. Correlación entre las propias variables (multicolinealidad), minuto 15
# Variables muy correlacionadas entre sí aportan información repetida; importa sobre
# todo para interpretar una regresión logística.
m_ref = 15 if 15 in MINUTOS else MINUTOS[len(MINUTOS) // 2]
corr_vars = df[df["minute"] == m_ref][FEATURES].corr().round(2)
print(f"Correlación entre variables (minuto {m_ref}):")
print(corr_vars.to_string())

fig, ax = plt.subplots(figsize=(7, 6))
im = ax.imshow(corr_vars.values, cmap="RdBu_r", vmin=-1, vmax=1)
ax.set_xticks(range(len(FEATURES)), FEATURES, rotation=60, ha="right")
ax.set_yticks(range(len(FEATURES)), FEATURES)
fig.colorbar(im)
ax.set_title(f"Correlación entre variables (minuto {m_ref})")
mostrar("04_correlacion_entre_variables.png")

# %% 9. Valores extremos
# No son errores por defecto (una ventaja enorme es normal en partidas decididas),
# pero conviene verlos.
print("Mayores diferencias de oro absolutas:")
extremos = df.reindex(df["gold_diff"].abs().sort_values(ascending=False).index).head(8)
print(extremos[["match_id", "minute", "gold_diff", "kills_diff", "blue_win"]].to_string(index=False))

# %% 10. Anota aquí tus conclusiones
# (Rellénalas tú tras mirar los resultados: serán la base del apartado de análisis
#  exploratorio de la memoria.)