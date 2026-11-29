#!/usr/bin/env python3
"""
J.A.R.V.I.S. MARK XIV — HUD Holográfico Oficial
Basado en el motor universal jarvis_hud_base.py.
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

import sys
from pathlib import Path

DIRECTORIO_BASE = Path.home() / "jarvis"
if str(DIRECTORIO_BASE) not in sys.path:
    sys.path.insert(0, str(DIRECTORIO_BASE))

from jarvis_hud_base import AgentHUDConfig, lanzar_hud_universal


def obtener_config_jarvis() -> AgentHUDConfig:
    return AgentHUDConfig(
        agent_id="jarvis",
        nombre="J.A.R.V.I.S. MARK XIV",
        acronimo="JUST A RATHER VERY INTELLIGENT SYSTEM",
        subtitulo_sistema="UNIFIED NEURAL OS · FI-UNAM",
        estilo_nucleo="reactor",
        ipc_estado_path="/tmp/jarvis_hud_state.json",
        flag_silencio_path=str(DIRECTORIO_BASE / ".modo_silencio_activo"),
        memoria_path=str(DIRECTORIO_BASE / "memoria_jarvis.json"),
        color_primario="#00F59B",
        color_secundario="#00D4FF",
        color_acento="#FFC845",
        color_fondo="#07131E",
        color_alerta="#FF3B5C",
        posicion_slot=0,
    )


if __name__ == "__main__":
    modo = "normal"
    if "--fullscreen" in sys.argv:
        modo = "fullscreen"
    elif "--mini" in sys.argv:
        modo = "mini"
    lanzar_hud_universal(obtener_config_jarvis(), modo_inicial=modo)
