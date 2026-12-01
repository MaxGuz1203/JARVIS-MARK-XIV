#!/usr/bin/env python3
"""
Módulo Local de Utilidades Exactas para J.A.R.V.I.S. Mark XIV:
- Reloj y calendario exactos en America/Mexico_City (independiente del locale de Ubuntu).
- Clima en vivo (Coyoacán/CDMX por defecto o cualquier ciudad vía Open-Meteo).
- Alarmas y temporizadores persistentes con daemon libre de conflictos en PipeWire.
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import wave
from zoneinfo import ZoneInfo

import numpy as np

TZ_CDMX = ZoneInfo("America/Mexico_City")
BASE_DIR = Path.home() / "jarvis"
ARCHIVO_ALARMAS = BASE_DIR / "alarmas_jarvis.json"
PID_DAEMON_ALARMAS = Path("/tmp/jarvis_alarm_daemon.pid")
FLAG_STOP_ALARMA = Path("/tmp/jarvis_stop_alarm")
WAV_CHIME_ALARMA = Path("/tmp/jarvis_alarm_chime.wav")

LAT_DEF = 19.3467
LON_DEF = -99.1617
CIUDAD_DEF = "Coyoacán, Ciudad de México"

DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]

WMO_CLIMA_ES = {
    0: "cielo despejado",
    1: "cielo mayormente despejado",
    2: "cielo parcialmente nublado",
    3: "cielo nublado",
    45: "niebla",
    48: "niebla con escarcha",
    51: "llovizna ligera",
    53: "llovizna moderada",
    55: "llovizna intensa",
    61: "lluvia ligera",
    63: "lluvia moderada",
    65: "lluvia fuerte",
    71: "nieve ligera",
    80: "chubascos ligeros",
    81: "chubascos moderados",
    82: "chubascos fuertes",
    95: "tormenta eléctrica",
    96: "tormenta eléctrica con granizo",
    99: "tormenta eléctrica severa",
}

PALABRAS_MUSICA_EXPLICITA = (
    "spotify", "playlist", "lista de reproduccion", "cancion", "canciones",
    "rola", "rolas", "musica", "album", "disco", "artista", "reproduce",
    "siguiente cancion", "pausa la musica", "pon a ", "ponme a ",
)

PALABRAS_HARDWARE = (
    "gpu", "cpu", "procesador", "grafica", "rtx", "laptop", "equipo",
    "bateria", "ram", "disco", "sistema", "ventilador", "nucleo",
)

NUMEROS_ES = {
    "cero": 0, "un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4,
    "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
    "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
    "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19,
    "veinte": 20, "veintiun": 21, "veintiuno": 21, "veintidos": 22,
    "veintitres": 23, "veinticuatro": 24, "veinticinco": 25, "treinta": 30,
    "cuarenta": 40, "cuarenta y cinco": 45, "cincuenta": 50, "sesenta": 60,
}

_LOCK_ALARMAS = threading.Lock()
_DAEMON_INICIADO = False


def normalizar_texto(texto: str) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[¿?¡!,;]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def ahora_cdmx() -> datetime:
    return datetime.now(TZ_CDMX)


def formatear_hora_natural(dt: datetime) -> str:
    h24 = dt.hour
    m = dt.minute
    if h24 == 0:
        h12, periodo = 12, "de la madrugada"
    elif 1 <= h24 < 6:
        h12, periodo = h24, "de la madrugada"
    elif 6 <= h24 < 12:
        h12, periodo = h24, "de la mañana"
    elif h24 == 12:
        h12, periodo = 12, "del mediodía"
    elif 13 <= h24 < 20:
        h12, periodo = h24 - 12, "de la tarde"
    else:
        h12, periodo = h24 - 12, "de la noche"

    verbo = "la" if h12 == 1 else "las"
    if m == 0:
        return f"{verbo} {h12} en punto {periodo}"
    if m == 15:
        return f"{verbo} {h12} y cuarto {periodo}"
    if m == 30:
        return f"{verbo} {h12} y media {periodo}"
    return f"{verbo} {h12} con {m:02d} {periodo}"


def formatear_fecha_natural(dt: datetime) -> str:
    dia_sem = DIAS_SEMANA[dt.weekday()]
    mes = MESES_ES[dt.month]
    return f"{dia_sem} {dt.day} de {mes} de {dt.year}"


def obtener_contexto_temporal_prompt() -> str:
    dt = ahora_cdmx()
    return (
        f"[CONTEXTO TEMPORAL REAL CDMX: Hoy es {formatear_fecha_natural(dt)}. "
        f"Hora local exacta: {dt.strftime('%H:%M')} ({formatear_hora_natural(dt)}). "
        f"Usa SIEMPRE esta fecha y hora como verdad absoluta.]"
    )


def _contiene_musica_explicita(tn: str) -> bool:
    return any(p in tn for p in PALABRAS_MUSICA_EXPLICITA)


def _contiene_hardware(tn: str) -> bool:
    return any(re.search(rf"\b{re.escape(p)}\b", tn) for p in PALABRAS_HARDWARE)


# =====================================================================
# DETECCIÓN DE INTENCIÓN LOCAL (VETO ANTI-SECUESTRO DE SPOTIFY)
# =====================================================================
def es_consulta_alarma_o_temporizador(texto: str) -> bool:
    tn = normalizar_texto(texto)
    if _contiene_musica_explicita(tn) and not any(w in tn for w in ("alarma", "temporizador", "despertador")):
        return False
    claves = (
        "alarma", "alarmas", "despertador", "despiertame", "temporizador",
        "temporizadores", "timer", "cuenta regresiva", "avisame en ",
        "avisame a las ", "avisame a la ",
    )
    if any(k in tn for k in claves):
        # Evitar falsos positivos si pide explícitamente una canción llamada "alarma"
        if _contiene_musica_explicita(tn) and not re.search(r"\b(\d|en |a las |a la |cancela|apaga|quita|deten|para|tengo|mis)\b", tn):
            return False
        return True
    return False


def es_consulta_clima(texto: str) -> bool:
    tn = normalizar_texto(texto)
    if _contiene_musica_explicita(tn) or _contiene_hardware(tn):
        return False
    claves = (
        "clima", "pronostico", "va a llover", "llovera", "esta lloviendo",
        "como esta el tiempo", "que tiempo hace", "hace frio", "hace calor",
        "a cuantos grados", "cuantos grados estamos", "cuantos grados hace",
        "temperatura exterior", "temperatura actual", "temperatura de hoy",
        "temperatura en ", "dime la temperatura", "que temperatura hace",
    )
    return any(k in tn for k in claves)


def es_consulta_hora_o_fecha(texto: str) -> bool:
    tn = normalizar_texto(texto)
    if _contiene_musica_explicita(tn) or es_consulta_alarma_o_temporizador(tn):
        return False
    # No interferir con entregas de Classroom o tareas
    if any(w in tn for w in ("tarea", "tareas", "entrega", "examen", "clase", "classroom", "alarma")):
        return False
    claves = (
        "que hora es", "que horas son", "dime la hora", "me das la hora",
        "dame la hora", "hora actual", "hora exacta", "tienes la hora",
        "que dia es", "que fecha es", "a cuanto estamos", "en que dia estamos",
        "que dia de la semana", "en que mes estamos", "en que ano estamos",
        "que dia sera manana", "que dia es manana", "que dia fue ayer",
        "hoy es lunes", "hoy es martes", "hoy es miercoles", "hoy es jueves",
        "hoy es viernes", "hoy es sabado", "hoy es domingo",
    )
    return any(k in tn for k in claves)


def es_consulta_utilidad_local(texto: str) -> bool:
    return (
        es_consulta_alarma_o_temporizador(texto)
        or es_consulta_clima(texto)
        or es_consulta_hora_o_fecha(texto)
    )


# =====================================================================
# 1. MANEJADOR DETERMINISTA DE HORA Y FECHA (CDMX)
# =====================================================================
def responder_hora_y_fecha(texto: str) -> str:
    tn = normalizar_texto(texto)
    dt = ahora_cdmx()
    dia_hoy = DIAS_SEMANA[dt.weekday()]

    pide_hora = any(k in tn for k in ("hora", "horas"))
    pide_fecha = any(k in tn for k in ("dia", "fecha", "cuanto estamos", "mes", "ano", "lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"))

    if "manana" in tn and "dia" in tn:
        dt_m = dt + timedelta(days=1)
        return f"Mañana es {formatear_fecha_natural(dt_m)}, señor."
    if "ayer" in tn and "dia" in tn:
        dt_a = dt - timedelta(days=1)
        return f"Ayer fue {formatear_fecha_natural(dt_a)}, señor."

    # Verificación explícita: "¿hoy es domingo?" / "¿hoy es sábado?"
    for d_check in DIAS_SEMANA:
        d_norm = normalizar_texto(d_check)
        if f"hoy es {d_norm}" in tn:
            if d_norm == normalizar_texto(dia_hoy):
                return f"Afirmativo, señor. Hoy es {formatear_fecha_natural(dt)} y son {formatear_hora_natural(dt)}."
            return f"Negativo, señor. Hoy no es {d_check}; hoy es {formatear_fecha_natural(dt)}."

    if pide_hora and pide_fecha:
        return f"Hoy es {formatear_fecha_natural(dt)} y son {formatear_hora_natural(dt)}, señor."
    if pide_fecha:
        return f"Hoy es {formatear_fecha_natural(dt)}, señor."

    prefijo = "Es" if (dt.hour in (1, 13)) else "Son"
    return f"{prefijo} {formatear_hora_natural(dt)}, señor."


# =====================================================================
# 2. MANEJADOR DE CLIMA EN VIVO (OPEN-METEO)
# =====================================================================
def _extraer_ciudad_clima(texto_orig: str) -> str | None:
    tn = normalizar_texto(texto_orig)
    m = re.search(r"\b(?:en|de)\s+([a-zñáéíóúü\s]{2,36})$", tn)
    if not m:
        return None
    cand = m.group(1).strip()
    descartar = {
        "hoy", "manana", "ahora", "este momento", "la tarde", "la noche",
        "la manana", "el dia", "mexico", "la ciudad", "mi ciudad", "aqui",
        "cdmx", "ciudad de mexico", "coyoacan", "mi ubicacion",
    }
    if cand in descartar or any(cand.startswith(p) for p in ("la ", "el ", "hoy ", "manana ", "este ")):
        return None
    return cand.title()


def _geocodificar_ciudad(ciudad: str) -> tuple[float, float, str] | None:
    url = (
        "https://geocoding-api.open-meteo.com/v1/search?"
        + urllib.parse.urlencode({"name": ciudad, "count": 1, "language": "es", "format": "json"})
    )
    req = urllib.request.Request(url, headers={"User-Agent": "JARVIS-MarkXIV/1.0"})
    with urllib.request.urlopen(req, timeout=4.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    resultados = data.get("results") or []
    if not resultados:
        return None
    r0 = resultados[0]
    nombre = r0.get("name", ciudad)
    admin = r0.get("admin1") or r0.get("country") or ""
    etiqueta = f"{nombre}, {admin}" if admin and admin.lower() != nombre.lower() else nombre
    return float(r0["latitude"]), float(r0["longitude"]), etiqueta


def responder_clima(texto: str) -> str:
    tn = normalizar_texto(texto)
    pide_manana = "manana" in tn

    lat, lon, nombre_lugar = LAT_DEF, LON_DEF, CIUDAD_DEF
    ciudad_req = _extraer_ciudad_clima(texto)
    if ciudad_req:
        try:
            geo = _geocodificar_ciudad(ciudad_req)
            if geo:
                lat, lon, nombre_lugar = geo
        except Exception:
            pass

    params = urllib.parse.urlencode({
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "America/Mexico_City",
        "forecast_days": 2,
    })
    url = f"https://api.open-meteo.com/v1/forecast?{params}"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "JARVIS-MarkXIV/1.0"})
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        daily = data.get("daily") or {}
        if pide_manana and len(daily.get("temperature_2m_max", [])) >= 2:
            t_max = round(float(daily["temperature_2m_max"][1]))
            t_min = round(float(daily["temperature_2m_min"][1]))
            prob = int(round(float((daily.get("precipitation_probability_max") or [0, 0])[1] or 0)))
            code = int((daily.get("weather_code") or [0, 0])[1] or 0)
            desc = WMO_CLIMA_ES.get(code, "condiciones variables")
            return (
                f"Para mañana en {nombre_lugar} se pronostica {desc}, "
                f"con una máxima de {t_max} grados, mínima de {t_min} grados "
                f"y probabilidad de lluvia del {prob} por ciento, señor."
            )

        cur = data.get("current") or {}
        temp = round(float(cur.get("temperature_2m", 0)))
        sens = round(float(cur.get("apparent_temperature", temp)))
        hum = int(round(float(cur.get("relative_humidity_2m", 0))))
        code = int(cur.get("weather_code", 0) or 0)
        desc = WMO_CLIMA_ES.get(code, "condiciones variables")

        t_max = round(float((daily.get("temperature_2m_max") or [temp])[0]))
        t_min = round(float((daily.get("temperature_2m_min") or [temp])[0]))
        prob = int(round(float((daily.get("precipitation_probability_max") or [0])[0] or 0)))

        return (
            f"En {nombre_lugar} estamos a {temp} grados, con sensación térmica de {sens} grados, "
            f"{desc} y humedad del {hum} por ciento. "
            f"Hoy la máxima será de {t_max} grados, la mínima de {t_min} y la probabilidad de lluvia es del {prob} por ciento, señor."
        )
    except Exception:
        return "No logré consultar el servidor meteorológico en este momento, señor. Verifique su conexión a internet."


# =====================================================================
# 3. GESTOR DE ALARMAS Y TEMPORIZADORES PERSISTENTES + DAEMON PIPEWIRE
# =====================================================================
def _cargar_alarmas() -> list[dict]:
    try:
        if ARCHIVO_ALARMAS.exists():
            data = json.loads(ARCHIVO_ALARMAS.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def _guardar_alarmas(alarmas: list[dict]) -> None:
    ARCHIVO_ALARMAS.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(f"{ARCHIVO_ALARMAS}.tmp_{os.getpid()}")
    tmp.write_text(json.dumps(alarmas, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(ARCHIVO_ALARMAS)


def _palabras_a_numeros_basico(tn: str) -> str:
    # Reemplazar expresiones compuestas primero
    res = tn.replace("media hora", "30 minutos").replace("un cuarto de hora", "15 minutos")
    for pal, num in sorted(NUMEROS_ES.items(), key=lambda kv: -len(kv[0])):
        res = re.sub(rf"\b{re.escape(pal)}\b", str(num), res)
    return res


def _parsear_duracion_relativa(tn: str) -> timedelta | None:
    t = _palabras_a_numeros_basico(tn)
    # Solo aplicar si menciona "en X ..." o es temporizador/timer/cuenta regresiva
    es_rel = bool(re.search(r"\b(en|de|por|para)\s+\d+", t)) or any(w in t for w in ("temporizador", "timer", "cuenta regresiva"))
    if not es_rel:
        return None
    horas = 0.0
    minutos = 0.0
    segundos = 0.0
    for m in re.finditer(r"(\d+)\s*(hora|horas|hr|hrs|h)\b", t):
        horas += float(m.group(1))
    for m in re.finditer(r"(\d+)\s*(minuto|minutos|min|mins)\b", t):
        minutos += float(m.group(1))
    for m in re.finditer(r"(\d+)\s*(segundo|segundos|seg|segs)\b", t):
        segundos += float(m.group(1))
    if "y media" in t and horas > 0 and minutos == 0:
        minutos += 30.0
    if "y medio" in t and minutos > 0 and segundos == 0:
        segundos += 30.0

    total = horas * 3600.0 + minutos * 60.0 + segundos
    if total <= 0:
        return None
    return timedelta(seconds=int(round(total)))


def _parsear_hora_objetivo(tn: str, ahora: datetime) -> datetime | None:
    t = _palabras_a_numeros_basico(tn)
    if "mediodia" in t or "medio dia" in t:
        h, m = 12, 0
        explicito_24 = True
        periodo = None
    elif "medianoche" in t or "media noche" in t:
        h, m = 0, 0
        explicito_24 = True
        periodo = None
    else:
        # Buscar "a las HH:MM", "a las HH y media", "a las HH y cuarto", "a las HH menos cuarto", "a las HH MM" o "HH:MM"
        h, m = None, 0
        patrones = [
            r"(?:a las|a la|para las|para la)\s*(\d{1,2})\s*[:h]\s*(\d{1,2})",
            r"(?:a las|a la|para las|para la)\s*(\d{1,2})\s+y\s+media",
            r"(?:a las|a la|para las|para la)\s*(\d{1,2})\s+y\s+cuarto",
            r"(?:a las|a la|para las|para la)\s*(\d{1,2})\s+menos\s+cuarto",
            r"(?:a las|a la|para las|para la)\s*(\d{1,2})\s+con\s+(\d{1,2})",
            r"(?:a las|a la|para las|para la)\s*(\d{1,2})\s+(\d{2})\b",
            r"(?:a las|a la|para las|para la)\s*(\d{1,2})\b",
            r"\b(\d{1,2})\s*:\s*(\d{2})\b",
        ]
        for idx_p, pat in enumerate(patrones):
            mo = re.search(pat, t)
            if mo:
                h = int(mo.group(1))
                if idx_p in (0, 4, 5, 7):
                    m = int(mo.group(2))
                elif idx_p == 1:
                    m = 30
                elif idx_p == 2:
                    m = 15
                elif idx_p == 3:
                    h = (h - 1) % 24
                    m = 45
                else:
                    m = 0
                break

        if h is None or h > 23 or m > 59:
            return None

        explicito_24 = h >= 13 or h == 0
        periodo = None
        if re.search(r"\b(am|a\.m\.|de la manana|en la manana|madrugada)\b", t):
            periodo = "am"
        elif re.search(r"\b(pm|p\.m\.|de la tarde|en la tarde|de la noche|en la noche)\b", t):
            periodo = "pm"

    base_dia = ahora.date()
    pide_manana = bool(re.search(r"\bmanana\b", t)) and not bool(re.search(r"\b(de la manana|en la manana)\b", t))
    if pide_manana:
        base_dia = base_dia + timedelta(days=1)

    if explicito_24:
        cand = datetime(base_dia.year, base_dia.month, base_dia.day, h, m, 0, tzinfo=TZ_CDMX)
        if cand <= ahora and not pide_manana:
            cand += timedelta(days=1)
        return cand

    if periodo == "am":
        h24 = 0 if h == 12 else h
        cand = datetime(base_dia.year, base_dia.month, base_dia.day, h24, m, 0, tzinfo=TZ_CDMX)
        if cand <= ahora and not pide_manana:
            cand += timedelta(days=1)
        return cand

    if periodo == "pm":
        h24 = 12 if h == 12 else (h + 12)
        cand = datetime(base_dia.year, base_dia.month, base_dia.day, h24, m, 0, tzinfo=TZ_CDMX)
        if cand <= ahora and not pide_manana:
            cand += timedelta(days=1)
        return cand

    # Sin AM/PM explícito: elegir la ocurrencia futura más cercana
    h_am = 0 if h == 12 else h
    h_pm = 12 if h == 12 else (h + 12)
    candidatos = [
        datetime(base_dia.year, base_dia.month, base_dia.day, h_am, m, 0, tzinfo=TZ_CDMX),
        datetime(base_dia.year, base_dia.month, base_dia.day, h_pm, m, 0, tzinfo=TZ_CDMX),
        datetime(base_dia.year, base_dia.month, base_dia.day, h_am, m, 0, tzinfo=TZ_CDMX) + timedelta(days=1),
    ]
    futuros = sorted(c for c in candidatos if c > ahora)
    return futuros[0] if futuros else candidatos[-1]


def _extraer_etiqueta_alarma(texto_orig: str) -> str:
    m = re.search(r"\b(?:para|llamada|nombre|con etiqueta|de)\s+([a-zA-ZñÑáéíóúÁÉÍÓÚ0-9\s]{3,40})$", texto_orig.strip())
    if m:
        etq = m.group(1).strip()
        etq_n = normalizar_texto(etq)
        if not re.match(r"^(las |la |manana|hoy|\d+|la tarde|la noche|la manana)", etq_n):
            return etq
    return ""


def _asegurar_wav_chime() -> Path:
    if WAV_CHIME_ALARMA.exists() and WAV_CHIME_ALARMA.stat().st_size > 1000:
        return WAV_CHIME_ALARMA
    sr = 24000
    dur = 1.15
    t = np.linspace(0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    sig = np.zeros_like(t)
    # 3 pulsos armónicos estilo Stark (880 Hz + 1320 Hz)
    for ini, f1, f2 in ((0.00, 880.0, 1320.0), (0.28, 987.7, 1480.0), (0.56, 1174.6, 1760.0)):
        mask = (t >= ini) & (t < ini + 0.22)
        tl = t[mask] - ini
        env = np.sin(np.pi * tl / 0.22) ** 0.7
        sig[mask] = 0.42 * env * (0.65 * np.sin(2 * math.pi * f1 * tl) + 0.35 * np.sin(2 * math.pi * f2 * tl))
    pcm = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(WAV_CHIME_ALARMA), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return WAV_CHIME_ALARMA


def _sonar_alerta_alarma(alarma: dict) -> None:
    FLAG_STOP_ALARMA.unlink(missing_ok=True)
    tipo = alarma.get("tipo", "alarma").upper()
    etq = alarma.get("etiqueta") or alarma.get("hora_humana") or "Programada"
    msg_voz = (
        f"Atención señor, su {alarma.get('tipo', 'alarma')} ha finalizado: {etq}."
        if alarma.get("etiqueta")
        else f"Atención señor, es hora de su {alarma.get('tipo', 'alarma')} de {alarma.get('hora_humana', 'este momento')}."
    )

    try:
        from jarvis_hud import escribir_estado_hud
        escribir_estado_hud("ALERTA", f"{tipo}: {etq}")
    except Exception:
        pass

    if shutil.which("notify-send"):
        try:
            subprocess.Popen(
                ["notify-send", "-u", "critical", f"J.A.R.V.I.S. — {tipo}", msg_voz],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass

    wav_path = _asegurar_wav_chime()
    reproductor = (
        ["paplay", str(wav_path)]
        if shutil.which("paplay")
        else (["aplay", "-q", str(wav_path)] if shutil.which("aplay") else None)
    )

    for ciclo in range(3):
        if FLAG_STOP_ALARMA.exists():
            break
        if reproductor:
            try:
                subprocess.run(reproductor, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3.0)
            except Exception:
                pass
        if FLAG_STOP_ALARMA.exists():
            break
        if ciclo == 0:
            hablado = False
            try:
                import jarvis_tts_fast
                for fn_name in ("hablar_rapido", "hablar", "reproducir_voz"):
                    fn = getattr(jarvis_tts_fast, fn_name, None)
                    if callable(fn):
                        fn(msg_voz)
                        hablado = True
                        break
            except Exception:
                pass
            if not hablado and shutil.which("spd-say"):
                try:
                    subprocess.run(["spd-say", "-l", "es", msg_voz], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8.0)
                except Exception:
                    pass
        time.sleep(0.8)

    try:
        from jarvis_hud import escribir_estado_hud
        escribir_estado_hud("EN LÍNEA", "Núcleo Neuronal PyTorch Activo")
    except Exception:
        pass


def _loop_daemon_alarmas() -> None:
    mi_pid = str(os.getpid())
    while True:
        try:
            # Solo el dueño del lock PID dispara las alarmas (evita duplicados entre procesos)
            if PID_DAEMON_ALARMAS.exists() and PID_DAEMON_ALARMAS.read_text(encoding="utf-8").strip() != mi_pid:
                time.sleep(2.0)
                continue

            ahora_ts = ahora_cdmx().timestamp()
            disparadas = []
            with _LOCK_ALARMAS:
                alarmas = _cargar_alarmas()
                restantes = []
                cambio = False
                for al in alarmas:
                    if float(al.get("ts_objetivo", 0)) <= ahora_ts:
                        disparadas.append(al)
                        cambio = True
                    else:
                        restantes.append(al)
                if cambio:
                    _guardar_alarmas(restantes)

            for al in disparadas:
                threading.Thread(target=_sonar_alerta_alarma, args=(al,), daemon=True).start()
        except Exception:
            pass
        time.sleep(1.0)


def iniciar_daemon_alarmas(tomar_propiedad: bool = False) -> None:
    global _DAEMON_INICIADO
    if tomar_propiedad or not PID_DAEMON_ALARMAS.exists():
        try:
            PID_DAEMON_ALARMAS.write_text(str(os.getpid()), encoding="utf-8")
        except Exception:
            pass
    else:
        try:
            pid_prev = int(PID_DAEMON_ALARMAS.read_text(encoding="utf-8").strip())
            os.kill(pid_prev, 0)
        except Exception:
            try:
                PID_DAEMON_ALARMAS.write_text(str(os.getpid()), encoding="utf-8")
            except Exception:
                pass

    if not _DAEMON_INICIADO:
        _DAEMON_INICIADO = True
        threading.Thread(target=_loop_daemon_alarmas, daemon=True).start()


def responder_alarma_o_temporizador(texto: str) -> str:
    iniciar_daemon_alarmas(tomar_propiedad=False)
    tn = normalizar_texto(texto)
    ahora = ahora_cdmx()
    es_temp = any(w in tn for w in ("temporizador", "timer", "cuenta regresiva"))
    tipo_str = "temporizador" if es_temp else "alarma"

    # 1. Detener una alarma que está sonando
    if any(k in tn for k in ("deten la alarma", "apaga la alarma", "para la alarma", "silencia la alarma", "calla la alarma")):
        FLAG_STOP_ALARMA.write_text("1", encoding="utf-8")
        return "Alarma silenciada de inmediato, señor."

    # 2. Cancelar / eliminar alarmas o temporizadores
    if any(k in tn for k in ("cancela", "elimina", "borra", "quita")):
        with _LOCK_ALARMAS:
            alarmas = _cargar_alarmas()
            if not alarmas:
                return "No tiene alarmas ni temporizadores activos en este momento, señor."
            if any(w in tn for w in ("todas", "todos", "mis alarmas", "mis temporizadores")) or len(alarmas) == 1:
                n_borr = len(alarmas)
                _guardar_alarmas([])
                FLAG_STOP_ALARMA.write_text("1", encoding="utf-8")
                return f"Listo señor, he cancelado {n_borr} {'alerta activa' if n_borr == 1 else 'alertas activas'}."
            # Cancelar por tipo (temporizador vs alarma) o la más próxima
            restantes = [a for a in alarmas if a.get("tipo") != tipo_str]
            if len(restantes) == len(alarmas):
                alarmas.sort(key=lambda a: float(a.get("ts_objetivo", 0)))
                borrada = alarmas.pop(0)
                _guardar_alarmas(alarmas)
                return f"Cancelé la {borrada.get('tipo', 'alarma')} programada para {borrada.get('hora_humana', '')}, señor."
            _guardar_alarmas(restantes)
            return f"He cancelado sus {tipo_str}es activos, señor."

    # 3. Consultar alarmas/temporizadores pendientes
    if any(k in tn for k in ("que alarmas", "mis alarmas", "cuantas alarmas", "tengo alguna alarma", "cuanto falta", "cuanto queda", "temporizadores")):
        with _LOCK_ALARMAS:
            alarmas = sorted(
                [a for a in _cargar_alarmas() if float(a.get("ts_objetivo", 0)) > ahora.timestamp()],
                key=lambda a: float(a.get("ts_objetivo", 0)),
            )
        if not alarmas:
            return "No tiene ninguna alarma ni temporizador pendiente en este momento, señor."
        partes = []
        for a in alarmas[:4]:
            seg_rest = max(1, int(float(a["ts_objetivo"]) - ahora.timestamp()))
            if seg_rest < 60:
                rest_txt = f"en {seg_rest} segundos"
            elif seg_rest < 3600:
                rest_txt = f"en {seg_rest // 60} minutos"
            else:
                rest_txt = f"para {a.get('hora_humana', '')}"
            etq = f" ({a['etiqueta']})" if a.get("etiqueta") else ""
            partes.append(f"{a.get('tipo', 'alarma')}{etq} {rest_txt}")
        return "Tiene activo: " + "; ".join(partes) + ", señor."

    # 4. Crear nueva alarma o temporizador
    delta_rel = _parsear_duracion_relativa(tn)
    if delta_rel is not None:
        objetivo = ahora + delta_rel
    else:
        objetivo = _parsear_hora_objetivo(tn, ahora)

    if objetivo is None:
        return f"¿Para qué hora o en cuántos minutos desea configurar la {tipo_str}, señor?"

    etiqueta = _extraer_etiqueta_alarma(texto)
    hora_hum = formatear_hora_natural(objetivo)
    dia_txt = "hoy" if objetivo.date() == ahora.date() else ("mañana" if objetivo.date() == (ahora.date() + timedelta(days=1)) else formatear_fecha_natural(objetivo))

    nueva = {
        "id": int(time.time() * 1000),
        "tipo": tipo_str,
        "ts_objetivo": objetivo.timestamp(),
        "iso": objetivo.isoformat(),
        "hora_humana": hora_hum,
        "etiqueta": etiqueta,
    }
    with _LOCK_ALARMAS:
        alarmas = _cargar_alarmas()
        alarmas.append(nueva)
        _guardar_alarmas(alarmas)

    etq_msg = f" con etiqueta {etiqueta}" if etiqueta else ""
    if delta_rel is not None:
        seg = int(delta_rel.total_seconds())
        if seg < 60:
            dur_txt = f"{seg} segundos"
        elif seg < 3600:
            mins, s_r = divmod(seg, 60)
            dur_txt = f"{mins} minutos" + (f" con {s_r} segundos" if s_r else "")
        else:
            hrs, rem = divmod(seg, 3600)
            mins = rem // 60
            dur_txt = f"{hrs} {'hora' if hrs == 1 else 'horas'}" + (f" y {mins} minutos" if mins else "")
        return f"{tipo_str.capitalize()} configurado para dentro de {dur_txt}, sonará a {hora_hum}{etq_msg}, señor."

    return f"Alarma configurada para {dia_txt} {DIAS_SEMANA[objetivo.weekday()]} a {hora_hum}{etq_msg}, señor."


# =====================================================================
# ENRUTADOR PRINCIPAL LOCAL (PRIORIDAD MÁXIMA ANTES DE SPOTIFY/GEMINI)
# =====================================================================
def manejar_utilidades_locales(texto_usuario: str) -> str | None:
    if not texto_usuario or not str(texto_usuario).strip():
        return None
    if es_consulta_alarma_o_temporizador(texto_usuario):
        return responder_alarma_o_temporizador(texto_usuario)
    if es_consulta_clima(texto_usuario):
        return responder_clima(texto_usuario)
    if es_consulta_hora_o_fecha(texto_usuario):
        return responder_hora_y_fecha(texto_usuario)
    return None
