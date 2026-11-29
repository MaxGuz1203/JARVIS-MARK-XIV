#!/usr/bin/env python3
"""
J.A.R.V.I.S. MARK XIV — HUD Holográfico Oficial + Helpers IPC
- Expone escribir_estado_hud / leer_estado_hud sin cargar PySide6 en jarvis_wake/jarvis_brain/jarvis_3d.
- Al ejecutarse directamente lanza el motor universal jarvis_hud_base.py.
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

import json
import os
import sys
import time
from pathlib import Path

DIRECTORIO_BASE = Path.home() / "jarvis"
if str(DIRECTORIO_BASE) not in sys.path:
    sys.path.insert(0, str(DIRECTORIO_BASE))

ARCHIVO_ESTADO_HUD = Path("/tmp/jarvis_hud_state.json")
RUTA_ESTADO_HUD = ARCHIVO_ESTADO_HUD


def leer_estado_hud() -> dict:
    try:
        if ARCHIVO_ESTADO_HUD.exists():
            return json.loads(ARCHIVO_ESTADO_HUD.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"estado": "EN LÍNEA", "subtexto": "", "visible": True}


def leer_estado_hud_actual(*_args, **_kwargs) -> dict:
    return leer_estado_hud()


def escribir_estado_hud(
    estado: str = "EN LÍNEA",
    subtexto: str = "",
    visible: bool = True,
    **extra,
) -> None:
    """Actualiza el estado IPC del HUD de forma atómica preservando comandos pendientes."""
    try:
        actual = leer_estado_hud()
        payload = {
            "estado": str(estado or "EN LÍNEA"),
            "subtexto": str(subtexto or ""),
            "visible": bool(visible),
            "ts": time.time(),
        }
        # Preservar forzar_modo si estaba pendiente de ser leído por el proceso gráfico
        if "forzar_modo" in actual and "forzar_modo" not in extra:
            payload["forzar_modo"] = actual["forzar_modo"]
        payload.update(extra)

        tmp = Path(f"{ARCHIVO_ESTADO_HUD}.tmp_{os.getpid()}")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(ARCHIVO_ESTADO_HUD)
    except Exception:
        pass


def limpiar_estado_hud() -> None:
    try:
        ARCHIVO_ESTADO_HUD.unlink(missing_ok=True)
    except Exception:
        pass


def obtener_config_jarvis():
    from jarvis_hud_base import AgentHUDConfig

    return AgentHUDConfig(
        agent_id="jarvis",
        nombre="J.A.R.V.I.S. MARK XIV",
        acronimo="JUST A RATHER VERY INTELLIGENT SYSTEM",
        subtitulo_sistema="STARK NEURAL OS · FI-UNAM",
        estilo_nucleo="orbe_3d",
        ipc_estado_path=str(ARCHIVO_ESTADO_HUD),
        flag_silencio_path=str(DIRECTORIO_BASE / ".modo_silencio_activo"),
        memoria_path=str(DIRECTORIO_BASE / "memoria_jarvis.json"),
        color_primario="#00C8FF",      # Azul cian holográfico Stark
        color_secundario="#5CE1FF",    # Azul hielo luminoso
        color_acento="#FFB830",        # Dorado Stark
        color_fondo="#050F1E",         # Azul noche translúcido
        color_alerta="#FF3B5C",        # Rojo alerta / silenciado
        posicion_slot=0,
    )



if __name__ == "__main__":
    from jarvis_hud_base import lanzar_hud_universal

    modo = "normal"
    if "--fullscreen" in sys.argv:
        modo = "fullscreen"
    elif "--mini" in sys.argv:
        modo = "mini"
    lanzar_hud_universal(obtener_config_jarvis(), modo_inicial=modo)
