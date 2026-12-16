# TFM: Predicción de la victoria en League of Legends durante la partida

**Estado:** borrador v1, pendiente de la revisión del profesor.

## 1. Pregunta de investigación

¿Con qué precisión se puede predecir el equipo ganador de una partida de League of Legends a medida que avanza, y cómo evoluciona esa capacidad de predicción según el minuto de la partida?

## 2. Datos

- **Fuente:** API oficial de Riot Games (Match-V5 y League-V4), con una Personal API key.
- **Alcance:** partidas de clasificatoria en solitario (cola 420) de jugadores de élite (Challenger y, si hace falta ampliar, Grandmaster) del servidor EUW.
- **Contenido por partida:** el resumen final (resultado) y el timeline minuto a minuto.
- **Filtros:** se excluyen las remakes y las partidas de menos de 15 minutos, para evitar abandonos tempranos y garantizar que existen todos los puntos de corte analizados.
- **Metadatos:** se registra el parche de cada partida.
- **Verificación inicial:** una partida de prueba confirmó que el timeline está disponible (un frame por minuto) con oro, experiencia, nivel, súbditos y posición por jugador, además de los eventos de la partida (kills, torretas, objetivos).

## 3. Unidad de observación

Una fila equivale a una partida en un minuto *t*. Puntos de corte iniciales: minutos 5, 10, 15, 20 y 25. Las partidas que terminan antes de un minuto dado no aportan fila en ese corte.

## 4. Variable objetivo

Victoria del equipo azul (1) o del equipo rojo (0).

## 5. Variables de entrada (calculadas hasta el minuto *t*)

- Diferencia de oro y de experiencia entre equipos.
- Diferencia de nivel medio y de súbditos eliminados.
- Kills, muertes y asistencias acumuladas por equipo.
- Torretas, dragones, heraldos y barones conseguidos hasta ese momento.

## 6. Exclusiones

- Cualquier dato posterior al minuto *t* (duración total, objetivos posteriores) para evitar fuga de datos.
- Nombres de invocadores y cualquier dato identificativo. Solo se usa el `puuid` como identificador, y se puede anonimizar.

## 7. Evaluación

- **Métricas:** *accuracy*, AUC y calibración de las probabilidades.
- **Presentación:** resultados desglosados por minuto, para mostrar cómo mejora la predicción a medida que avanza la partida.
- **Partición entrenamiento/prueba:** por partida completa, nunca por filas, para que ningún minuto de una partida de prueba esté en el entrenamiento.
- **Línea base:** regresión logística con la diferencia de oro como única variable.

## 8. Tamaño de muestra

Objetivo inicial de unas 1.000 partidas para el desarrollo, ampliable según el tiempo disponible y el espacio en disco. Con el ritmo permitido por la API, cada partida requiere 2 peticiones (resumen y timeline).

## 9. Limitaciones asumidas

- Solo servidor EUW y solo nivel de élite: las conclusiones no se generalizarían a otros rangos.
- Rango de parches acotado, ya que el equilibrio del juego cambia entre versiones.
- Límites de peticiones de la API, que condicionan el volumen de datos descargable.