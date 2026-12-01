#!/usr/bin/env python3
"""
Controlador Universal de Ventanas Holográficas (J.A.R.V.I.S. + J.U.L.I.E.T.A. + Futuros Agentes)
Uso:
  python hud_control.py jarvis [normal|mini|fullscreen|ocultar]
  python hud_control.py julieta [show|hide]
  python hud_control.py duo [on|off]
  python hud_control.py todos
"""

import json
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
JARVIS_PY = HOME / "jarvis/.venv/bin/python"
JARVIS_HUD = HOME / "jarvis/jarvis_hud.py"
JARVIS_IPC = Path("/tmp/jarvis_hud_state.json")

JULIETA_PY = HOME / "julieta/.venv/bin/python"
JULIETA_HUD = HOME / "julieta/julieta_hud.py"
STARK_BUS_DIR = Path("/tmp/stark_bus")
JULIETA_HIDE = STARK_BUS_DIR / "julieta_hud_hidden"
JULIETA_CMD = STARK_BUS_DIR / "julieta_hud_cmd.txt"


def _proceso_activo(patron: str) -> bool:
    res = subprocess.run(["pgrep", "-f", patron], capture_output=True, text=True)
    return bool(res.stdout.strip())


def controlar_jarvis(modo: str = "normal") -> None:
    data = {}
    try:
        if JARVIS_IPC.exists():
            data = json.loads(JARVIS_IPC.read_text(encoding="utf-8"))
    except Exception:
        pass
    data["forzar_modo"] = modo
    JARVIS_IPC.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    if modo != "ocultar" and not _proceso_activo("jarvis_hud.py"):
        py_bin = str(JARVIS_PY if JARVIS_PY.exists() else Path(sys.executable))
        subprocess.Popen(
            [py_bin, str(JARVIS_HUD), f"--{modo}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def controlar_julieta(accion: str = "show") -> None:
    STARK_BUS_DIR.mkdir(parents=True, exist_ok=True)
    if accion == "hide":
        JULIETA_HIDE.write_text("1", encoding="utf-8")
        JULIETA_CMD.write_text("hide", encoding="utf-8")
        return

    JULIETA_HIDE.unlink(missing_ok=True)
    JULIETA_CMD.write_text("show", encoding="utf-8")

    if not _proceso_activo("julieta_hud.py") and JULIETA_HUD.exists():
        py_bin = str(JULIETA_PY if JULIETA_PY.exists() else JARVIS_PY)
        subprocess.Popen(
            [py_bin, str(JULIETA_HUD)],
            cwd=str(JULIETA_HUD.parent),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def alternar_jarvis() -> None:
    """Si el HUD está oculto o cerrado lo muestra; si está visible lo oculta."""
    reg = Path("/tmp/jarvis_agents_hud/jarvis.json")
    visible = False
    if _proceso_activo("jarvis_hud.py") and reg.exists():
        try:
            st = json.loads(reg.read_text(encoding="utf-8"))
            visible = st.get("modo") != "oculto"
        except Exception:
            visible = True
    controlar_jarvis("ocultar" if visible else "normal")


def activar_duo_todos(activar: bool = True) -> None:
    sys.path.insert(0, str(HOME / "jarvis"))
    from jarvis_hud_base import establecer_estado_duo_global

    establecer_estado_duo_global(activar, iniciado_por="hud_control")
    if activar:
        controlar_jarvis("normal")
        controlar_julieta("show")


if __name__ == "__main__":
    objetivo = sys.argv[1].lower() if len(sys.argv) > 1 else "todos"
    arg2 = sys.argv[2].lower() if len(sys.argv) > 2 else ""

    if objetivo == "toggle":
        alternar_jarvis()
    elif objetivo == "jarvis":
        controlar_jarvis(arg2 or "normal")
    elif objetivo == "julieta":
        controlar_julieta(arg2 or "show")
    elif objetivo == "duo":
        activar_duo_todos(arg2 != "off")
    else:
        controlar_jarvis("normal")
        controlar_julieta("show")
