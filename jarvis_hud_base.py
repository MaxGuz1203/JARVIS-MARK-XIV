#!/usr/bin/env python3
"""
Motor Universal de HUD Holográfico Multi-Agente (PySide6)
Compatible con J.A.R.V.I.S., J.U.L.I.E.T.A. y futuros agentes IA.
- Sin QThread (cero SIGABRT al cerrar).
- Botón '×' oculta la ventana dejando ícono activo en la barra superior de Ubuntu + reapertura por voz/IPC.
Controles universales: SILENCIAR | FULLSCREEN | DÚO | MINI | OCULTAR (×)
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time

import psutil
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

DIR_REGISTRY_AGENTS = Path("/tmp/jarvis_agents_hud")
ARCHIVO_DUO_GLOBAL = Path("/tmp/jarvis_agents_duo.json")


@dataclass
class AgentHUDConfig:
    agent_id: str = "jarvis"
    nombre: str = "J.A.R.V.I.S. MARK XIV"
    acronimo: str = "JUST A RATHER VERY INTELLIGENT SYSTEM"
    subtitulo_sistema: str = "UNIFIED NEURAL OS · FI-UNAM"
    estilo_nucleo: str = "reactor"  # "reactor" (Stark Arc) | "orbital" (Átomo/Julieta)
    ipc_estado_path: str = "/tmp/jarvis_hud_state.json"
    flag_silencio_path: str = str(Path.home() / "jarvis/.modo_silencio_activo")
    memoria_path: str = str(Path.home() / "jarvis/memoria_jarvis.json")
    color_primario: str = "#00F59B"
    color_secundario: str = "#00D4FF"
    color_acento: str = "#FFC845"
    color_fondo: str = "#07131E"
    color_alerta: str = "#FF3B5C"
    posicion_slot: int = 0
    extra_badges: list[str] = field(default_factory=list)


def leer_estado_duo_global() -> dict:
    try:
        if ARCHIVO_DUO_GLOBAL.exists():
            return json.loads(ARCHIVO_DUO_GLOBAL.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"activo": False, "iniciado_por": "", "ts": 0.0}


def establecer_estado_duo_global(activo: bool, iniciado_por: str = "") -> None:
    try:
        payload = {"activo": bool(activo), "iniciado_por": iniciado_por, "ts": time.time()}
        tmp = Path(f"{ARCHIVO_DUO_GLOBAL}.tmp_{os.getpid()}")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(ARCHIVO_DUO_GLOBAL)
    except Exception:
        pass


def _detectar_julieta_en_stark_bus() -> dict | None:
    """Detecta en tiempo real el estado de J.U.L.I.E.T.A. desde stark_bus y procesos locales."""
    try:
        out = subprocess.run(["pgrep", "-f", "julieta_hud.py"], capture_output=True, text=True).stdout.strip()
        if not out:
            return None
        pid = int(out.splitlines()[0])
        oculta = Path("/tmp/stark_bus/julieta_hud_hidden").exists()
        estado_txt = "OCULTA" if oculta else "ACTIVA"
        duo_j = False

        # Leer estado desde stark_core.stark_bus si está disponible en ~/
        try:
            import sys as _sys
            home_str = str(Path.home())
            if home_str not in _sys.path:
                _sys.path.insert(0, home_str)
            from stark_core.stark_bus import get_state as _sb_get_state
            st = _sb_get_state()
            if isinstance(st, dict):
                duo_j = bool(st.get("duo") or st.get("duo_mode") or st.get("modo_duo"))
                ag_map = st.get("agents") if isinstance(st.get("agents"), dict) else {}
                j_info = ag_map.get("julieta") if isinstance(ag_map.get("julieta"), dict) else {}
                est_sb = str(j_info.get("status") or j_info.get("estado") or "").strip().upper()
                if not oculta:
                    estado_txt = est_sb or ("DÚO" if duo_j else "ACTIVA")
        except Exception:
            pass

        return {
            "agent_id": "julieta",
            "nombre": "J.U.L.I.E.T.A.",
            "pid": pid,
            "slot": 1,
            "modo": "oculto" if oculta else "normal",
            "estado": estado_txt,
            "duo": duo_j,
            "color": "#C77DFF",
            "ts": time.time(),
        }
    except Exception:
        return None


def _notificar_stark_bus_jarvis(agent_id: str, estado: str) -> None:
    """Reporta el estado de J.A.R.V.I.S. al bus compartido stark_core.stark_bus sin romper firmas."""
    try:
        import inspect as _inspect
        import sys as _sys
        home_str = str(Path.home())
        if home_str not in _sys.path:
            _sys.path.insert(0, home_str)
        from stark_core.stark_bus import set_agent_status as _sb_set
        n_params = len(_inspect.signature(_sb_set).parameters)
        if n_params >= 2:
            _sb_set(agent_id, estado)
    except Exception:
        pass


def listar_agentes_activos() -> list[dict]:
    DIR_REGISTRY_AGENTS.mkdir(parents=True, exist_ok=True)
    ahora = time.time()
    activos = []
    for f in sorted(DIR_REGISTRY_AGENTS.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            pid = int(data.get("pid", 0))
            ts = float(data.get("ts", 0.0))
            if (ahora - ts) > 6.0 or (pid > 0 and not psutil.pid_exists(pid)):
                f.unlink(missing_ok=True)
                continue
            activos.append(data)
        except Exception:
            continue
    ids_actuales = {a.get("agent_id") for a in activos}
    if "julieta" not in ids_actuales:
        j_ag = _detectar_julieta_en_stark_bus()
        if j_ag is not None:
            activos.append(j_ag)
    activos.sort(key=lambda d: (int(d.get("slot", 9)), str(d.get("agent_id", ""))))
    return activos


def _crear_icono_bandeja(color_hex: str, color_acento_hex: str = "#FFB830") -> QIcon:
    pix = QPixmap(32, 32)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    c = QColor(color_hex)
    c_acc = QColor(color_acento_hex)
    p.setPen(QPen(c, 2.4))
    p.setBrush(QColor(5, 15, 30, 240))
    p.drawEllipse(3, 3, 26, 26)
    p.setPen(QPen(c_acc, 1.5))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(8, 8, 16, 16)
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    p.drawEllipse(12, 12, 8, 8)
    p.end()
    return QIcon(pix)



class UniversalHolographicHUD(QWidget):
    """Ventana holográfica translúcida compartida por todos los agentes IA."""

    def __init__(self, cfg: AgentHUDConfig, modo_inicial: str = "normal"):
        super().__init__()
        self.cfg = cfg
        self.modo_vista = modo_inicial  # "normal" | "mini" | "fullscreen"
        self.oculto = False
        self.silenciado = self._leer_flag_silencio()
        self.duo_activo = bool(leer_estado_duo_global().get("activo", False))

        self.estado_agente = "EN LÍNEA"
        self.subtexto_agente = "Núcleo Neuronal PyTorch Activo"
        self.ultimo_comando = "Esperando interacción..."

        self._tel_lock = threading.Lock()
        self._tel_activo = True
        self.telemetria = {
            "cpu": 5,
            "ram": 42,
            "bat": 100,
            "cargando": True,
            "gpu_temp": "--°C",
            "gpu_uso": "0%",
            "perfil": "TURBO",
            "ip": "127.0.0.1",
            "tareas": [],
            "notas": [],
        }

        self.angulo = 0.0
        self.pulso = 0.0
        self.fase_3d = 0.0
        self._init_geometria_orbe_3d()
        self.drag_pos: QPoint | None = None
        self.pos_antes_fullscreen: QPoint | None = None
        self.zonas_botones: dict[str, QRectF] = {}
        self.zona_nucleo: QRectF = QRectF()
        self.boton_hover: str = ""
        self.tray: QSystemTrayIcon | None = None

        self.setWindowTitle(f"{cfg.nombre} — HUD Holográfico")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        self._configurar_icono_bandeja()

        # Hilo daemon puro de Python (jamás genera SIGABRT al cerrar)
        self._hilo_tel = threading.Thread(target=self._loop_telemetria, daemon=True)
        self._hilo_tel.start()

        self.timer_anim = QTimer(self)
        self.timer_anim.timeout.connect(self._tick_animacion)
        self.timer_anim.start(33)

        self.timer_ipc = QTimer(self)
        self.timer_ipc.timeout.connect(self._sincronizar_ipc)
        self.timer_ipc.start(180)

        self._aplicar_geometria_modo(inicial=True)
        self._registrar_presencia()

    def _configurar_icono_bandeja(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(_crear_icono_bandeja(self.cfg.color_primario, self.cfg.color_acento), self)
        self.tray.setToolTip(f"{self.cfg.nombre} — Clic para mostrar / opciones")

        # Guardar referencias en self para evitar garbage collection del QMenu en PySide6/GNOME
        self._tray_menu = QMenu(self)
        self._tray_actions = []

        def _add_act(texto: str, slot):
            act = QAction(texto, self._tray_menu)
            act.triggered.connect(slot)
            self._tray_menu.addAction(act)
            self._tray_actions.append(act)
            return act

        _add_act(f"Mostrar {self.cfg.nombre}", lambda: self.mostrar_desde_oculto("normal"))
        _add_act("Centro de Comando (Fullscreen)", lambda: self.mostrar_desde_oculto("fullscreen"))
        _add_act("Modo Mini", lambda: self.mostrar_desde_oculto("mini"))
        _add_act("Alternar Modo Dúo", self.alternar_duo)
        _add_act("Silenciar / Activar", self.alternar_silencio)

        self._tray_menu.addSeparator()
        _add_act("Mostrar / Recuperar J.U.L.I.E.T.A.", self._recuperar_julieta_desde_bandeja)
        _add_act("Mostrar TODOS en Modo Dúo", self._mostrar_todos_en_duo)

        self._tray_menu.addSeparator()
        _add_act("Ocultar ventana", self.ocultar_ventana_hud)
        _add_act("Salir del HUD completamente", self.salir_definitivamente)

        self.tray.setContextMenu(self._tray_menu)
        self.tray.activated.connect(self._clic_bandeja)
        self.tray.show()


    def _recuperar_julieta_desde_bandeja(self) -> None:
        try:
            subprocess.Popen(
                [str(Path.home() / "jarvis/.venv/bin/python"), str(Path.home() / "jarvis/hud_control.py"), "julieta", "show"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass

    def _mostrar_todos_en_duo(self) -> None:
        self.duo_activo = True
        establecer_estado_duo_global(True, iniciado_por=self.cfg.agent_id)
        self.mostrar_desde_oculto("normal")
        self._alinear_en_duo()
        self._recuperar_julieta_desde_bandeja()

    def _clic_bandeja(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.oculto or self.isHidden():
                self.mostrar_desde_oculto("normal")
            else:
                self.ocultar_ventana_hud()

    def _loop_telemetria(self) -> None:
        memoria_path = Path(self.cfg.memoria_path)
        psutil.cpu_percent(interval=None)
        while self._tel_activo:
            try:
                cpu = int(round(psutil.cpu_percent(interval=None)))
                ram = int(round(psutil.virtual_memory().percent))
                bat_obj = psutil.sensors_battery()
                bat = int(round(bat_obj.percent)) if bat_obj else 100
                cargando = bool(bat_obj.power_plugged) if bat_obj else True

                gpu_temp, gpu_uso = "--°C", "0%"
                if shutil.which("nvidia-smi"):
                    try:
                        out = subprocess.check_output(
                            ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu", "--format=csv,noheader,nounits"],
                            stderr=subprocess.DEVNULL,
                            timeout=1.2,
                        ).decode("utf-8").strip()
                        partes = [x.strip() for x in out.split(",")]
                        if len(partes) >= 2:
                            gpu_temp, gpu_uso = f"{partes[0]}°C", f"{partes[1]}%"
                    except Exception:
                        pass

                perfil = "TURBO"
                if shutil.which("powerprofilesctl"):
                    try:
                        pr = subprocess.check_output(["powerprofilesctl", "get"], stderr=subprocess.DEVNULL, timeout=0.8).decode().strip()
                        perfil = {"performance": "TURBO", "balanced": "BALANCEADO", "power-saver": "AHORRO"}.get(pr, pr.upper())
                    except Exception:
                        pass

                ip_local = "127.0.0.1"
                try:
                    out_ip = subprocess.check_output(["hostname", "-I"], stderr=subprocess.DEVNULL, timeout=0.6).decode().strip()
                    if out_ip:
                        ip_local = out_ip.split()[0]
                except Exception:
                    pass

                tareas, notas = [], []
                try:
                    if memoria_path.exists():
                        data = json.loads(memoria_path.read_text(encoding="utf-8"))
                        for t in data.get("classroom_asignaciones", [])[:6]:
                            if not t.get("completado"):
                                tareas.append({
                                    "titulo": str(t.get("titulo", "Tarea"))[:46],
                                    "entrega": str(t.get("entrega_humana") or t.get("entrega") or "Pendiente")[:24],
                                })
                        for n in data.get("notas_importantes", [])[-4:]:
                            notas.append(str(n)[:54])
                except Exception:
                    pass

                with self._tel_lock:
                    self.telemetria.update({
                        "cpu": cpu,
                        "ram": ram,
                        "bat": bat,
                        "cargando": cargando,
                        "gpu_temp": gpu_temp,
                        "gpu_uso": gpu_uso,
                        "perfil": perfil,
                        "ip": ip_local,
                        "tareas": tareas,
                        "notas": notas,
                    })
            except Exception:
                pass
            time.sleep(1.5)

    def _leer_telemetria_segura(self) -> dict:
        with self._tel_lock:
            return dict(self.telemetria)

    def _leer_flag_silencio(self) -> bool:
        try:
            return Path(self.cfg.flag_silencio_path).exists()
        except Exception:
            return False

    def _escribir_flag_silencio(self, silenciar: bool) -> None:
        try:
            p = Path(self.cfg.flag_silencio_path)
            if silenciar:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("1", encoding="utf-8")
            else:
                p.unlink(missing_ok=True)
        except Exception:
            pass

    def _registrar_presencia(self) -> None:
        try:
            DIR_REGISTRY_AGENTS.mkdir(parents=True, exist_ok=True)
            reg_file = DIR_REGISTRY_AGENTS / f"{self.cfg.agent_id}.json"
            payload = {
                "agent_id": self.cfg.agent_id,
                "nombre": self.cfg.nombre,
                "pid": os.getpid(),
                "slot": self.cfg.posicion_slot,
                "modo": "oculto" if self.oculto else self.modo_vista,
                "estado": "OCULTO" if self.oculto else ("SILENCIADO" if self.silenciado else self.estado_agente),
                "duo": self.duo_activo,
                "color": self.cfg.color_primario,
                "ts": time.time(),
            }
            tmp = DIR_REGISTRY_AGENTS / f".tmp_{self.cfg.agent_id}_{os.getpid()}.json"
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(reg_file)
            _notificar_stark_bus_jarvis(self.cfg.agent_id, payload["estado"])
        except Exception:
            pass

    def _eliminar_presencia(self) -> None:
        try:
            (DIR_REGISTRY_AGENTS / f"{self.cfg.agent_id}.json").unlink(missing_ok=True)
        except Exception:
            pass

    def _sincronizar_ipc(self) -> None:
        try:
            p_ipc = Path(self.cfg.ipc_estado_path)
            if p_ipc.exists():
                st = json.loads(p_ipc.read_text(encoding="utf-8"))
                self.estado_agente = str(st.get("estado", self.estado_agente)).upper()
                sub = str(st.get("subtexto", "")).strip()
                if sub:
                    self.subtexto_agente = sub
                    if self.estado_agente in ("ESCUCHANDO", "PROCESANDO", "HABLANDO"):
                        self.ultimo_comando = sub
                if "silenciado" in st:
                    self.silenciado = bool(st["silenciado"])

                m_req = st.get("forzar_modo")
                if m_req:
                    st.pop("forzar_modo", None)
                    p_ipc.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
                    if m_req == "ocultar":
                        self.ocultar_ventana_hud()
                    elif m_req in ("normal", "mini", "fullscreen"):
                        self.mostrar_desde_oculto(m_req)
        except Exception:
            pass

        self.silenciado = self._leer_flag_silencio()

        duo_glob = leer_estado_duo_global()
        nuevo_duo = bool(duo_glob.get("activo", False))
        if nuevo_duo != self.duo_activo:
            self.duo_activo = nuevo_duo
            if self.duo_activo and not self.oculto and self.modo_vista != "fullscreen":
                self._alinear_en_duo()

        self._registrar_presencia()

    def _tamano_de_modo(self, modo: str) -> tuple[int, int]:
        if modo == "mini":
            return 238, 66
        return 346, 140

    def _posicion_segura(self, w: int, h: int, ref_pos: QPoint | None = None, mantener_borde_der: bool = False) -> tuple[int, int]:
        screen = QApplication.primaryScreen().availableGeometry()
        if ref_pos is None or (ref_pos.x() <= screen.left() + 4 and ref_pos.y() <= screen.top() + 4 and self.width() > 600):
            x = screen.right() - w - 18
            y = screen.top() + 18 + self.cfg.posicion_slot * 152
        else:
            if mantener_borde_der and self.width() <= 600:
                borde_der = self.x() + self.width()
                x = borde_der - w
                y = self.y()
            else:
                x = ref_pos.x()
                y = ref_pos.y()
        x = min(max(screen.left() + 8, x), screen.right() - w - 8)
        y = min(max(screen.top() + 8, y), screen.bottom() - h - 8)
        return int(x), int(y)

    def _alinear_en_duo(self) -> None:
        if self.modo_vista == "fullscreen" or self.oculto:
            return
        screen = QApplication.primaryScreen().availableGeometry()
        agentes = [a for a in listar_agentes_activos() if a.get("modo") != "oculto"]
        idx = next((i for i, a in enumerate(agentes) if a.get("agent_id") == self.cfg.agent_id), self.cfg.posicion_slot)
        w, h = self._tamano_de_modo(self.modo_vista)
        x = screen.right() - w - 18
        y = screen.top() + 18 + idx * 152
        if y + h > screen.bottom() - 12:
            y = max(screen.top() + 18, screen.bottom() - h - 18)
        self.setFixedSize(w, h)
        self.move(int(x), int(y))

    def _aplicar_geometria_modo(self, inicial: bool = False) -> None:
        full_geom = QApplication.primaryScreen().geometry()
        estaba_grande = (not inicial) and (self.isFullScreen() or self.isMaximized() or self.width() > 600 or self.height() > 300)

        if self.modo_vista == "fullscreen":
            if (not inicial) and (not estaba_grande):
                self.pos_antes_fullscreen = self.pos()
            # Liberar candado de tamaño antes de expandir
            self.setMinimumSize(0, 0)
            self.setMaximumSize(16777215, 16777215)
            self.setGeometry(full_geom)
            self.showFullScreen()
            self.raise_()
            self.activateWindow()
            self.update()
            return

        w, h = self._tamano_de_modo(self.modo_vista)
        if inicial:
            x, y = self._posicion_segura(w, h, ref_pos=None)
        elif estaba_grande:
            x, y = self._posicion_segura(w, h, ref_pos=self.pos_antes_fullscreen)
            self.pos_antes_fullscreen = None
        else:
            x, y = self._posicion_segura(w, h, ref_pos=self.pos(), mantener_borde_der=True)

        # Forzar a GNOME Mutter a soltar por completo el estado fullscreen/maximizado
        if estaba_grande:
            self.hide()
            self.setWindowState(Qt.WindowNoState)
            self.showNormal()

        self.setWindowState(Qt.WindowNoState)
        self.setMinimumSize(w, h)
        self.setMaximumSize(w, h)
        self.setFixedSize(w, h)
        self.resize(w, h)
        self.move(x, y)

        if estaba_grande and not self.oculto:
            self.show()
            self.raise_()
            self.activateWindow()
            QTimer.singleShot(50, lambda: self._reafirmar_ventana_compacta(w, h, x, y))

        if self.duo_activo and not self.oculto:
            self._alinear_en_duo()
        self.update()

    def _reafirmar_ventana_compacta(self, w: int, h: int, x: int, y: int) -> None:
        if self.modo_vista == "fullscreen" or self.oculto:
            return
        self.setWindowState(Qt.WindowNoState)
        self.setFixedSize(w, h)
        self.resize(w, h)
        self.move(x, y)
        self.update()

    def cambiar_modo_vista(self, nuevo_modo: str) -> None:
        if nuevo_modo == self.modo_vista and nuevo_modo in ("fullscreen", "mini"):
            nuevo_modo = "normal"
        self.modo_vista = nuevo_modo
        self._aplicar_geometria_modo(inicial=False)
        self._registrar_presencia()

    def mostrar_desde_oculto(self, modo: str = "normal") -> None:
        self.oculto = False
        self.modo_vista = modo
        self._aplicar_geometria_modo(inicial=False)
        if modo != "fullscreen":
            self.show()
            self.raise_()
            self.activateWindow()
            QTimer.singleShot(80, lambda: (self.show(), self.raise_(), self.activateWindow()))
        self._registrar_presencia()


    def ocultar_ventana_hud(self) -> None:
        """Oculta la ventana con '×' dejando vivo el ícono en la barra superior, Ctrl+Alt+J y escucha por voz."""
        self.oculto = True
        if self.isFullScreen():
            self.setWindowState(Qt.WindowNoState)
            self.showNormal()
        self.hide()
        self._registrar_presencia()
        if shutil.which("notify-send"):
            try:
                subprocess.Popen(
                    [
                        "notify-send", "-u", "low", "-t", "3500",
                        f"{self.cfg.nombre} en segundo plano",
                        "Recupéralo en el ícono azul superior, con Ctrl+Alt+J o diciendo 'Jarvis, muestra tu ventana'.",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass


    def salir_definitivamente(self) -> None:
        self._tel_activo = False
        self._eliminar_presencia()
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def alternar_silencio(self) -> None:
        self.silenciado = not self.silenciado
        self._escribir_flag_silencio(self.silenciado)
        self._registrar_presencia()
        self.update()

    def alternar_duo(self) -> None:
        self.duo_activo = not self.duo_activo
        establecer_estado_duo_global(self.duo_activo, iniciado_por=self.cfg.agent_id)
        if self.duo_activo:
            if self.oculto or self.isHidden():
                self.mostrar_desde_oculto("normal")
            elif self.modo_vista == "fullscreen":
                self.modo_vista = "normal"
                self._aplicar_geometria_modo(inicial=False)
            self._alinear_en_duo()
            self._recuperar_julieta_desde_bandeja()
        self._registrar_presencia()
        self.update()

    def closeEvent(self, event) -> None:
        # Si el sistema cierra la ventana (Alt+F4), ocultar en vez de matar el servicio
        event.ignore()
        self.ocultar_ventana_hud()

    def _tick_animacion(self) -> None:
        if self.oculto or self.isHidden():
            return
        vel = 2.2
        if self.silenciado:
            vel = 0.5
        elif self.estado_agente in ("ESCUCHANDO", "PROCESANDO", "HABLANDO"):
            vel = 5.4
        self.angulo = (self.angulo + vel) % 360.0
        self.pulso = (self.pulso + 0.08) % (2.0 * math.pi)
        self.fase_3d += vel * 0.015
        self.update()

    def _paleta_activa(self) -> tuple[QColor, QColor, QColor]:
        c_pri = QColor(self.cfg.color_primario)
        c_sec = QColor(self.cfg.color_secundario)
        c_acc = QColor(self.cfg.color_acento)
        if self.silenciado:
            return QColor(self.cfg.color_alerta), QColor("#8B2635"), c_acc
        if self.estado_agente == "ALERTA":
            return QColor("#FF3B5C"), QColor("#FF8C42"), c_acc
        if self.estado_agente == "ESCUCHANDO":
            return QColor("#33EEFF"), QColor("#80F4FF"), QColor("#FFD15C")
        if self.estado_agente == "PROCESANDO":
            return QColor("#FFC845"), QColor("#00D4FF"), c_pri
        if self.estado_agente == "HABLANDO":
            return QColor("#00E5FF"), QColor("#FFD15C"), c_acc
        return c_pri, c_sec, c_acc


    def _init_geometria_orbe_3d(self) -> None:
        """Precalcula la esfera neuronal 3D (Fibonacci + sinapsis + filamentos + anillos) para 30 FPS fluidos."""
        import random as _rnd

        rng = _rnd.Random(2008)  # Semilla determinista (Iron Man 2008)
        nodos = []
        n_pts = 76
        phi_oro = math.pi * (3.0 - math.sqrt(5.0))
        for i in range(n_pts):
            y = 1.0 - (i / float(n_pts - 1)) * 2.0
            r_xy = math.sqrt(max(0.0, 1.0 - y * y))
            theta = phi_oro * i
            # Ligera variación radial para volumen orgánico tipo matriz neuronal de Avengers
            r_jit = 0.88 + 0.14 * rng.random()
            x = math.cos(theta) * r_xy * r_jit
            z = math.sin(theta) * r_xy * r_jit
            y_j = y * r_jit
            es_dorado = (i % 5 == 0) or (rng.random() < 0.20)
            tam = 1.35 if es_dorado else (0.9 + 0.45 * rng.random())
            nodos.append((x, y_j, z, es_dorado, tam))

        aristas = []
        grado = [0] * n_pts
        for i in range(n_pts):
            xi, yi, zi, gi, _ = nodos[i]
            vecinos = []
            for j in range(i + 1, n_pts):
                xj, yj, zj, gj, _ = nodos[j]
                d = math.sqrt((xi - xj) ** 2 + (yi - yj) ** 2 + (zi - zj) ** 2)
                if 0.20 <= d <= 0.56:
                    vecinos.append((d, j, gi or gj))
            vecinos.sort(key=lambda t: t[0])
            for _, j, es_gold in vecinos[:3]:
                if grado[i] < 4 and grado[j] < 4:
                    aristas.append((i, j, es_gold))
                    grado[i] += 1
                    grado[j] += 1

        # Filamentos radiales exteriores tipo circuito holográfico (estética Avengers)
        rayos = []
        for idx_r in range(0, n_pts, 3):
            x, y, z, es_g, _ = nodos[idx_r]
            norm = math.sqrt(x * x + y * y + z * z) + 1e-6
            ux, uy, uz = x / norm, y / norm, z / norm
            r_out = 1.08 + 0.10 * rng.random()
            rayos.append((ux * 0.90, uy * 0.90, uz * 0.90, ux * r_out, uy * r_out, uz * r_out, es_g))

        # 3 anillos giroscópicos 3D con inclinaciones independientes
        anillos_3d = [
            # (radio_rel, tilt_x, tilt_z, vel_mult, es_dorado, n_seg)
            (0.96, 0.52, 0.35, 1.00, False, 32),
            (0.82, -0.78, 0.62, -1.35, True, 28),
            (0.66, 1.12, -0.48, 1.75, False, 24),
        ]

        self._orbe_nodos = nodos
        self._orbe_aristas = aristas
        self._orbe_rayos = rayos
        self._orbe_anillos_3d = anillos_3d

    @staticmethod
    def _rgba(col: QColor, alpha: int) -> QColor:
        return QColor(col.red(), col.green(), col.blue(), max(0, min(255, int(alpha))))

    def _rotar_proyectar_3d(
        self,
        x: float,
        y: float,
        z: float,
        cy_a: float,
        sy_a: float,
        cx_a: float,
        sx_a: float,
        cz_a: float,
        sz_a: float,
        cx: float,
        cy: float,
        r_esfera: float,
    ) -> tuple[float, float, float, float]:
        # Rotación 3D Y -> X -> Z
        x1 = x * cy_a + z * sy_a
        z1 = -x * sy_a + z * cy_a
        y2 = y * cx_a - z1 * sx_a
        z2 = y * sx_a + z1 * cx_a
        x3 = x1 * cz_a - y2 * sz_a
        y3 = x1 * sz_a + y2 * cz_a
        cam_d = 3.15
        persp = cam_d / (cam_d - z2)
        return cx + x3 * r_esfera * persp, cy + y3 * r_esfera * persp, z2, persp

    def _dibujar_orbe_3d(self, p: QPainter, cx: float, cy: float, radio: float) -> None:
        """Renderiza el Orbe Holográfico 3D de J.A.R.V.I.S. (Azul Stark + Dorado + Profundidad 3D)."""
        if not hasattr(self, "_orbe_nodos"):
            self._init_geometria_orbe_3d()

        c_pri, c_sec, c_acc = self._paleta_activa()
        c_deep = QColor("#0058B8") if not self.silenciado else QColor("#7A1628")
        c_ice = QColor("#E6FCFF") if not self.silenciado else QColor("#FFD6DE")
        pulso_n = 0.5 + 0.5 * math.sin(self.pulso)
        fase = float(getattr(self, "fase_3d", self.angulo * 0.02))

        es_full = radio >= 65.0
        es_mini = radio < 26.0
        r_esfera = radio * (0.72 if es_full else 0.74)

        # ---- CAPA 0: HALO VOLUMÉTRICO AZUL PROFUNDO ----
        grad_halo = QRadialGradient(cx, cy, radio * 1.18)
        grad_halo.setColorAt(0.0, self._rgba(c_pri, int(95 + 45 * pulso_n)))
        grad_halo.setColorAt(0.45, self._rgba(c_deep, int(60 + 25 * pulso_n)))
        grad_halo.setColorAt(0.80, self._rgba(c_pri, 22))
        grad_halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(grad_halo))
        p.drawEllipse(QPointF(cx, cy), radio * 1.18, radio * 1.18)

        # ---- CAPA 1: BISEL EXTERIOR DE PRECISIÓN (ESTILO IRON MAN) ----
        r_ext = radio * 0.96
        rect_ext = QRectF(cx - r_ext, cy - r_ext, r_ext * 2.0, r_ext * 2.0)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self._rgba(c_pri, 215), max(1.6, radio * 0.042), Qt.SolidLine, Qt.FlatCap))
        for k in range(3):
            ini_a = int((self.angulo * 0.55 + k * 120 + 8) * 16)
            p.drawArc(rect_ext, ini_a, 86 * 16)

        # Anillo técnico interior con arco telemétrico dorado en el flanco
        r_mid = radio * 0.87
        rect_mid = QRectF(cx - r_mid, cy - r_mid, r_mid * 2.0, r_mid * 2.0)
        p.setPen(QPen(self._rgba(c_sec, 130), max(1.0, radio * 0.020), Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect_mid, int((-self.angulo * 0.75 + 25) * 16), 210 * 16)
        p.setPen(QPen(self._rgba(c_acc, 235), max(1.6, radio * 0.036), Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect_mid, int((self.angulo * 0.45 + 145) * 16), 72 * 16)

        # Marcas de graduación radiales (ticks finos Iron Man)
        if not es_mini:
            n_ticks = 60 if es_full else 32
            r_t1 = radio * 0.89
            r_t2 = radio * 0.945
            ang_base = math.radians(self.angulo * 0.35)
            for t_i in range(n_ticks):
                th = ang_base + (2.0 * math.pi * t_i) / float(n_ticks)
                es_mayor = (t_i % 5 == 0)
                col_t = self._rgba(c_acc, 215) if (es_mayor and (t_i % 15 == 0)) else self._rgba(c_sec, 145 if es_mayor else 70)
                p.setPen(QPen(col_t, 1.2 if es_mayor else 0.7))
                r_in_t = r_t1 - (radio * 0.025 if es_mayor else 0.0)
                p.drawLine(
                    QPointF(cx + math.cos(th) * r_in_t, cy + math.sin(th) * r_in_t),
                    QPointF(cx + math.cos(th) * r_t2, cy + math.sin(th) * r_t2),
                )

        # ---- PREPARAR PROYECCIÓN 3D DE NODOS ----
        ay = fase
        ax = 0.42 + 0.22 * math.sin(fase * 0.55)
        az = 0.18 * math.cos(fase * 0.38)
        cy_a, sy_a = math.cos(ay), math.sin(ay)
        cx_a, sx_a = math.cos(ax), math.sin(ax)
        cz_a, sz_a = math.cos(az), math.sin(az)

        proy = []
        paso_n = 2 if es_mini else 1
        for i, (x, y, z, es_g, tam) in enumerate(self._orbe_nodos):
            px, py, z2, persp = self._rotar_proyectar_3d(x, y, z, cy_a, sy_a, cx_a, sx_a, cz_a, sz_a, cx, cy, r_esfera)
            proy.append((px, py, z2, persp, es_g, tam))

        # Precalcular segmentos de los 3 anillos giroscópicos 3D ordenados por hemisferio (atrás / adelante)
        seg_anillos_back = []
        seg_anillos_front = []
        for r_rel, tx, tz, v_m, es_dor, n_seg in self._orbe_anillos_3d:
            n_s = max(16, n_seg // 2) if es_mini else n_seg
            a_spin = fase * v_m
            ct_x, st_x = math.cos(tx + 0.25 * math.sin(fase * 0.4)), math.sin(tx + 0.25 * math.sin(fase * 0.4))
            ct_z, st_z = math.cos(tz + a_spin * 0.35), math.sin(tz + a_spin * 0.35)
            pts_ring = []
            for s_i in range(n_s + 1):
                ang = a_spin + (2.0 * math.pi * s_i) / float(n_s)
                rx0, ry0, rz0 = math.cos(ang) * r_rel, math.sin(ang) * r_rel, 0.0
                # Inclinar anillo en X y Z
                ry1 = ry0 * ct_x - rz0 * st_x
                rz1 = ry0 * st_x + rz0 * ct_x
                rx2 = rx0 * ct_z - ry1 * st_z
                ry2 = rx0 * st_z + ry1 * ct_z
                px, py, z2, persp = self._rotar_proyectar_3d(rx2, ry2, rz1, cy_a, sy_a, cx_a, sx_a, cz_a, sz_a, cx, cy, r_esfera)
                pts_ring.append((px, py, z2, persp))

            for s_i in range(n_s):
                # Huecos estilizados cada 7 segmentos para aspecto holográfico flotante
                if s_i % 7 == 0:
                    continue
                p0, p1 = pts_ring[s_i], pts_ring[s_i + 1]
                z_mid = 0.5 * (p0[2] + p1[2])
                item = (z_mid, p0[0], p0[1], p1[0], p1[1], es_dor, 0.5 * (p0[3] + p1[3]))
                if z_mid < 0.0:
                    seg_anillos_back.append(item)
                else:
                    seg_anillos_front.append(item)

        # ---- CAPA 2: HEMISFERIO TRASERO (z < 0 -> PROFUNDIDAD TRANSLÚCIDA) ----
        if not es_mini:
            for i, j, es_gold in self._orbe_aristas:
                p0, p1 = proy[i], proy[j]
                z_mid = 0.5 * (p0[2] + p1[2])
                if z_mid < 0.0:
                    prof = max(0.0, min(1.0, (z_mid + 1.1) / 1.1))
                    col_e = self._rgba(c_acc if es_gold else c_deep, int(24 + 52 * prof))
                    p.setPen(QPen(col_e, 0.85 if es_full else 0.65))
                    p.drawLine(QPointF(p0[0], p0[1]), QPointF(p1[0], p1[1]))

        seg_anillos_back.sort(key=lambda t: t[0])
        for z_m, x0, y0, x1, y1, es_dor, persp in seg_anillos_back:
            prof = max(0.0, min(1.0, (z_m + 1.1) / 1.1))
            col_r = self._rgba(c_acc if es_dor else c_deep, int(38 + 65 * prof))
            p.setPen(QPen(col_r, max(0.9, radio * 0.022 * persp), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

        p.setPen(Qt.NoPen)
        for idx_n in range(0, len(proy), paso_n):
            px, py, z2, persp, es_g, tam = proy[idx_n]
            if z2 < 0.0:
                prof = max(0.0, min(1.0, (z2 + 1.1) / 1.1))
                rn = max(0.8, (radio * 0.018) * tam * persp)
                p.setBrush(self._rgba(c_acc if es_g else c_pri, int(35 + 60 * prof)))
                p.drawEllipse(QPointF(px, py), rn, rn)

        # ---- CAPA 3: NÚCLEO VOLUMÉTRICO CENTRAL (PLASMA DORADO + CIAN) ----
        r_cor = radio * (0.34 + 0.045 * pulso_n)
        grad_core = QRadialGradient(cx, cy, r_cor)
        grad_core.setColorAt(0.0, c_ice)
        grad_core.setColorAt(0.26, self._rgba(c_acc, 240))
        grad_core.setColorAt(0.58, self._rgba(c_pri, 175))
        grad_core.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(grad_core))
        p.drawEllipse(QPointF(cx, cy), r_cor, r_cor)

        # Mini-anillo central vivo
        r_c_ring = radio * (0.20 + 0.02 * pulso_n)
        rect_cr = QRectF(cx - r_c_ring, cy - r_c_ring, r_c_ring * 2.0, r_c_ring * 2.0)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self._rgba(c_acc, 230), max(1.1, radio * 0.024), Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect_cr, int((-self.angulo * 2.3) * 16), 140 * 16)
        p.drawArc(rect_cr, int((-self.angulo * 2.3 + 180) * 16), 110 * 16)

        # ---- CAPA 4: HEMISFERIO DELANTERO (z >= 0 -> VOLUMEN 3D BRILLANTE) ----
        if not es_mini:
            aristas_front = []
            for i, j, es_gold in self._orbe_aristas:
                p0, p1 = proy[i], proy[j]
                z_mid = 0.5 * (p0[2] + p1[2])
                if z_mid >= 0.0:
                    aristas_front.append((z_mid, p0[0], p0[1], p1[0], p1[1], es_gold))
            aristas_front.sort(key=lambda t: t[0])
            for z_m, x0, y0, x1, y1, es_gold in aristas_front:
                prof = max(0.0, min(1.0, z_m / 1.05))
                col_e = self._rgba(c_acc if es_gold else c_sec, int(90 + 145 * prof))
                p.setPen(QPen(col_e, (1.0 + 0.7 * prof) if es_full else (0.75 + 0.45 * prof)))
                p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

            # Filamentos radiales holográficos sobresaliendo de la esfera 3D
            for x0, y0, z0, x1, y1, z1, es_g in self._orbe_rayos:
                px0, py0, z_a, _ = self._rotar_proyectar_3d(x0, y0, z0, cy_a, sy_a, cx_a, sx_a, cz_a, sz_a, cx, cy, r_esfera)
                px1, py1, z_b, persp_b = self._rotar_proyectar_3d(x1, y1, z1, cy_a, sy_a, cx_a, sx_a, cz_a, sz_a, cx, cy, r_esfera)
                if z_b >= -0.15:
                    prof = max(0.0, min(1.0, (z_b + 0.15) / 1.25))
                    col_f = self._rgba(c_acc if es_g else c_pri, int(95 + 150 * prof))
                    p.setPen(QPen(col_f, 1.3 if es_full else 0.9, Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(QPointF(px0, py0), QPointF(px1, py1))
                    if es_full:
                        p.setPen(Qt.NoPen)
                        p.setBrush(self._rgba(c_ice if not es_g else c_acc, int(140 + 115 * prof)))
                        rt = max(1.2, 2.0 * persp_b)
                        p.drawEllipse(QPointF(px1, py1), rt, rt)

        seg_anillos_front.sort(key=lambda t: t[0])
        for z_m, x0, y0, x1, y1, es_dor, persp in seg_anillos_front:
            prof = max(0.0, min(1.0, z_m / 1.05))
            base_c = c_acc if es_dor else c_pri
            # Halo de brillo del arco 3D
            if es_full:
                p.setPen(QPen(self._rgba(base_c, int(55 + 65 * prof)), max(2.8, radio * 0.048 * persp), Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
            p.setPen(QPen(self._rgba(base_c, int(150 + 105 * prof)), max(1.3, radio * 0.026 * persp), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

        # Nodos frontales ordenados por Z (con destello)
        nodos_front = [proy[i] for i in range(0, len(proy), paso_n) if proy[i][2] >= 0.0]
        nodos_front.sort(key=lambda t: t[2])
        p.setPen(Qt.NoPen)
        for px, py, z2, persp, es_g, tam in nodos_front:
            prof = max(0.0, min(1.0, z2 / 1.05))
            rn = max(1.1, (radio * (0.020 if es_full else 0.025)) * tam * persp)
            col_n = c_acc if es_g else c_sec
            if es_full or es_g:
                p.setBrush(self._rgba(col_n, int(55 + 75 * prof)))
                p.drawEllipse(QPointF(px, py), rn * 2.1, rn * 2.1)
            p.setBrush(self._rgba(c_acc if es_g else c_ice, int(155 + 100 * prof)))
            p.drawEllipse(QPointF(px, py), rn, rn)

    def _dibujar_nucleo(self, p: QPainter, cx: float, cy: float, radio: float) -> None:
        if self.cfg.estilo_nucleo == "orbe_3d":
            self._dibujar_orbe_3d(p, cx, cy, radio)
            return

        c_pri, c_sec, c_acc = self._paleta_activa()
        pulso_norm = 0.5 + 0.5 * math.sin(self.pulso)

        grad = QRadialGradient(cx, cy, radio * 1.15)
        c_glow = QColor(c_pri)
        c_glow.setAlpha(int(55 + 45 * pulso_norm))
        grad.setColorAt(0.0, c_glow)
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(grad))
        p.drawEllipse(QPointF(cx, cy), radio * 1.15, radio * 1.15)

        if self.cfg.estilo_nucleo == "orbital":
            for idx, (rx_f, ry_f, tilt) in enumerate([(0.95, 0.42, 28.0), (0.95, 0.42, -28.0), (0.72, 0.72, 0.0)]):
                p.save()
                p.translate(cx, cy)
                p.rotate(tilt + (self.angulo * (1 if idx % 2 == 0 else -1) * 0.6))
                pen = QPen(c_pri if idx != 1 else c_sec, 1.8)
                if idx == 1:
                    pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(0, 0), radio * rx_f, radio * ry_f)
                p.restore()
            p.setPen(Qt.NoPen)
            p.setBrush(c_sec)
            p.drawEllipse(QPointF(cx, cy), radio * 0.24, radio * 0.24)
            return

        r1 = radio * 0.94
        rect1 = QRectF(cx - r1, cy - r1, r1 * 2, r1 * 2)
        p.setPen(QPen(c_pri, max(2.2, radio * 0.075), Qt.SolidLine, Qt.RoundCap))
        for k in range(4):
            p.drawArc(rect1, int((self.angulo + k * 90 + 10) * 16), 68 * 16)

        r2 = radio * 0.72
        rect2 = QRectF(cx - r2, cy - r2, r2 * 2, r2 * 2)
        p.setPen(QPen(c_acc, max(1.8, radio * 0.055), Qt.SolidLine, Qt.RoundCap))
        for k in range(3):
            p.drawArc(rect2, int((-self.angulo * 1.35 + k * 120 + 14) * 16), 88 * 16)

        r3 = radio * 0.50
        rect3 = QRectF(cx - r3, cy - r3, r3 * 2, r3 * 2)
        p.setPen(QPen(c_sec, max(1.5, radio * 0.045), Qt.SolidLine, Qt.RoundCap))
        for k in range(2):
            p.drawArc(rect3, int((self.angulo * 1.8 + k * 180 + 20) * 16), 130 * 16)

        r_core = radio * (0.24 + 0.04 * pulso_norm)
        p.setPen(QPen(QColor("#FFFFFF"), 1.4))
        p.setBrush(c_pri)
        p.drawEllipse(QPointF(cx, cy), r_core, r_core)


    def _dibujar_boton_barra(self, p: QPainter, key: str, texto: str, rect: QRectF, activo: bool = False, peligro: bool = False) -> None:
        self.zonas_botones[key] = rect
        c_pri, c_sec, c_acc = self._paleta_activa()

        if peligro:
            borde = QColor("#FF4D6D")
            relleno = QColor(120, 20, 40, 175 if self.boton_hover == key else 115)
            txt_col = QColor("#FFD6DE")
        elif activo:
            borde = c_acc
            relleno = QColor(c_acc.red(), c_acc.green(), c_acc.blue(), 85 if self.boton_hover == key else 55)
            txt_col = c_acc
        else:
            borde = c_sec if self.boton_hover == key else c_pri
            relleno = QColor(12, 38, 56, 205 if self.boton_hover == key else 145)
            txt_col = QColor("#EAF8FF")

        p.setPen(QPen(borde, 1.3))
        p.setBrush(relleno)
        p.drawRoundedRect(rect, 7.0, 7.0)

        p.setPen(txt_col)
        p.setFont(QFont("Sans Serif", 7, QFont.Bold))
        p.drawText(rect, Qt.AlignCenter, texto)

    def _pintar_mini(self, p: QPainter, tel: dict) -> None:
        self.zonas_botones.clear()
        w, h = float(self.width()), float(self.height())
        c_pri, _, _ = self._paleta_activa()

        rect = QRectF(1.5, 1.5, w - 3.0, h - 3.0)
        p.setPen(QPen(c_pri, 1.8))
        p.setBrush(QColor(5, 16, 32, 234))
        p.drawRoundedRect(rect, 14.0, 14.0)

        self.zona_nucleo = QRectF(8, 9, 48, 48)
        self._dibujar_nucleo(p, 32.0, 33.0, 20.0)

        p.setPen(c_pri)
        p.setFont(QFont("Sans Serif", 8, QFont.Bold))
        p.drawText(QRectF(62, 11, 108, 20), Qt.AlignLeft | Qt.AlignVCenter, self.cfg.nombre.split()[0])

        p.setPen(QColor("#B7D5E8"))
        p.setFont(QFont("Monospace", 7, QFont.Bold))
        if self.silenciado:
            est_txt = "SILENCIO"
        elif self.duo_activo:
            est_txt = "DÚO"
        else:
            base_est = self.estado_agente.split("(")[0].strip()
            mapa_corto = {"SUSPENDIDO": "PAUSA", "PROCESANDO": "PROCESO", "ESCUCHANDO": "ESCUCHA", "HABLANDO": "HABLA"}
            est_txt = mapa_corto.get(base_est, base_est[:8] or "ACTIVO")
        p.drawText(QRectF(62, 33, 108, 18), Qt.AlignLeft | Qt.AlignVCenter, f"{est_txt} · {tel['cpu']}%")

        self._dibujar_boton_barra(p, "normal", "MAX", QRectF(w - 64, 10, 36, 20), activo=True)
        self._dibujar_boton_barra(p, "cerrar", "×", QRectF(w - 25, 10, 18, 20), peligro=True)
        self._dibujar_boton_barra(p, "silenciar", "MUTE" if not self.silenciado else "ON", QRectF(w - 64, 35, 57, 20), activo=self.silenciado, peligro=self.silenciado)

    def _pintar_normal(self, p: QPainter, tel: dict) -> None:
        self.zonas_botones.clear()
        w, h = float(self.width()), float(self.height())
        c_pri, c_sec, c_acc = self._paleta_activa()

        rect = QRectF(1.5, 1.5, w - 3.0, h - 3.0)
        grad_bg = QLinearGradient(0, 0, w, h)
        grad_bg.setColorAt(0.0, QColor(6, 18, 36, 234))
        grad_bg.setColorAt(1.0, QColor(4, 11, 24, 240))
        p.setPen(QPen(c_pri, 1.8))
        p.setBrush(grad_bg)
        p.drawRoundedRect(rect, 12.0, 12.0)

        p.setPen(QPen(c_acc, 2.0))
        L = 11.0
        p.drawLine(QPointF(2, 2 + L), QPointF(2, 2))
        p.drawLine(QPointF(2, 2), QPointF(2 + L, 2))
        p.drawLine(QPointF(w - 2 - L, 2), QPointF(w - 2, 2))
        p.drawLine(QPointF(w - 2, 2), QPointF(w - 2, 2 + L))
        p.drawLine(QPointF(2, h - 2 - L), QPointF(2, h - 2))
        p.drawLine(QPointF(2, h - 2), QPointF(2 + L, h - 2))
        p.drawLine(QPointF(w - 2 - L, h - 2), QPointF(w - 2, h - 2))
        p.drawLine(QPointF(w - 2, h - 2 - L), QPointF(w - 2, h - 2))

        y_btn, h_btn = 9.0, 23.0
        self._dibujar_boton_barra(p, "silenciar", "SILENCIADO" if self.silenciado else "SILENCIAR", QRectF(10, y_btn, 76, h_btn), activo=self.silenciado, peligro=self.silenciado)
        self._dibujar_boton_barra(p, "fullscreen", "FULLSCREEN", QRectF(91, y_btn, 84, h_btn))
        self._dibujar_boton_barra(p, "duo", "DÚO", QRectF(180, y_btn, 48, h_btn), activo=self.duo_activo)
        self._dibujar_boton_barra(p, "mini", "MINI", QRectF(233, y_btn, 48, h_btn))
        self._dibujar_boton_barra(p, "cerrar", "×", QRectF(286, y_btn, 50, h_btn), peligro=True)

        self.zona_nucleo = QRectF(14, 40, 86, 86)
        self._dibujar_nucleo(p, 57.0, 83.0, 36.0)

        p.setPen(c_pri)
        p.setFont(QFont("Sans Serif", 11, QFont.Bold))
        p.drawText(QRectF(110, 41, w - 120, 22), Qt.AlignLeft | Qt.AlignVCenter, self.cfg.nombre)

        p.setPen(c_sec)
        p.setFont(QFont("Sans Serif", 6, QFont.Bold))
        p.drawText(QRectF(110, 62, w - 120, 15), Qt.AlignLeft | Qt.AlignVCenter, self.cfg.acronimo)

        duo_tag = " · DÚO" if self.duo_activo else ""
        tel_txt = f"CPU:{tel['cpu']}% BAT:{tel['bat']}% ({tel['perfil']}){duo_tag}"
        p.setPen(QColor("#D8EEF8"))
        p.setFont(QFont("Monospace", 8, QFont.Bold))
        p.drawText(QRectF(110, 81, w - 120, 20), Qt.AlignLeft | Qt.AlignVCenter, tel_txt)

        p.setPen(c_acc)
        p.setFont(QFont("Monospace", 7))
        p.drawText(QRectF(110, 104, w - 120, 20), Qt.AlignLeft | Qt.AlignVCenter, f"1 Clic {'Orbe 3D' if self.cfg.estilo_nucleo == 'orbe_3d' else 'Reactor'}: Fullscreen · GPU {tel['gpu_temp']}")

    def _dibujar_tarjeta_panel(self, p: QPainter, rect: QRectF, titulo: str) -> None:
        c_pri, c_sec, c_acc = self._paleta_activa()
        p.setPen(QPen(QColor(c_pri.red(), c_pri.green(), c_pri.blue(), 150), 1.4))
        p.setBrush(QColor(8, 22, 36, 205))
        p.drawRoundedRect(rect, 10.0, 10.0)

        p.setPen(c_acc)
        p.setFont(QFont("Monospace", 9, QFont.Bold))
        p.drawText(QRectF(rect.x() + 12, rect.y() + 8, rect.width() - 24, 22), Qt.AlignLeft | Qt.AlignVCenter, f"// {titulo}")

        p.setPen(QPen(QColor(c_sec.red(), c_sec.green(), c_sec.blue(), 90), 1.0))
        p.drawLine(QPointF(rect.x() + 12, rect.y() + 33), QPointF(rect.right() - 12, rect.y() + 33))

    def _dibujar_barra_metrica(self, p: QPainter, x: float, y: float, w: float, etiqueta: str, valor_txt: str, pct: float, color_bar: QColor) -> None:
        p.setPen(QColor("#CBE6F5"))
        p.setFont(QFont("Monospace", 8, QFont.Bold))
        p.drawText(QRectF(x, y, w * 0.65, 18), Qt.AlignLeft | Qt.AlignVCenter, etiqueta)
        p.setPen(color_bar)
        p.drawText(QRectF(x + w * 0.55, y, w * 0.45, 18), Qt.AlignRight | Qt.AlignVCenter, valor_txt)

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(20, 46, 68, 190))
        p.drawRoundedRect(QRectF(x, y + 20, w, 8), 4.0, 4.0)

        fill_w = max(4.0, w * max(0.0, min(100.0, pct)) / 100.0)
        p.setBrush(color_bar)
        p.drawRoundedRect(QRectF(x, y + 20, fill_w, 8), 4.0, 4.0)

    def _pintar_fullscreen(self, p: QPainter, tel: dict) -> None:
        self.zonas_botones.clear()
        w, h = float(self.width()), float(self.height())
        c_pri, c_sec, c_acc = self._paleta_activa()

        p.fillRect(0, 0, int(w), int(h), QColor(4, 12, 20, 244))
        p.setPen(QPen(QColor(0, 212, 255, 16), 1.0))
        for gx in range(0, int(w), 48):
            p.drawLine(gx, 0, gx, int(h))
        for gy in range(0, int(h), 48):
            p.drawLine(0, gy, int(w), gy)

        p.setPen(QPen(c_pri, 2.0))
        p.drawRect(QRectF(10, 10, w - 20, h - 20))
        p.setPen(QPen(c_acc, 1.0))
        p.drawRect(QRectF(16, 16, w - 32, h - 32))

        p.setPen(c_pri)
        p.setFont(QFont("Sans Serif", 17, QFont.Bold))
        p.drawText(QRectF(32, 24, w * 0.58, 28), Qt.AlignLeft | Qt.AlignVCenter, f"{self.cfg.nombre}  //  {self.cfg.subtitulo_sistema}")

        p.setPen(c_acc)
        p.setFont(QFont("Monospace", 9, QFont.Bold))
        p.drawText(QRectF(32, 53, w * 0.62, 20), Qt.AlignLeft | Qt.AlignVCenter, f"ACRÓNIMO: {self.cfg.acronimo}")

        bx = w - 455
        self._dibujar_boton_barra(p, "silenciar", "SILENCIADO" if self.silenciado else "SILENCIAR", QRectF(bx, 30, 88, 28), activo=self.silenciado, peligro=self.silenciado)
        self._dibujar_boton_barra(p, "duo", "DÚO ON" if self.duo_activo else "DÚO", QRectF(bx + 94, 30, 74, 28), activo=self.duo_activo)
        self._dibujar_boton_barra(p, "mini", "MINI", QRectF(bx + 174, 30, 68, 28))
        self._dibujar_boton_barra(p, "normal", "VENTANA", QRectF(bx + 248, 30, 86, 28), activo=True)
        self._dibujar_boton_barra(p, "cerrar", "× OCULTAR", QRectF(bx + 340, 30, 86, 28), peligro=True)

        top_y, bot_y = 86.0, h - 54.0
        col_h = bot_y - top_y
        margen, gap = 28.0, 18.0
        col_w = (w - 2 * margen - 2 * gap) / 3.0
        c1_x, c2_x, c3_x = margen, margen + col_w + gap, margen + 2 * (col_w + gap)

        # Columna 1: Hardware y Osciloscopio
        card_hw = QRectF(c1_x, top_y, col_w, col_h * 0.62)
        self._dibujar_tarjeta_panel(p, card_hw, "TELEMETRÍA DE HARDWARE (ASUS TUF)")
        bx_in, bw_in, by_in = c1_x + 16, col_w - 32, top_y + 44
        self._dibujar_barra_metrica(p, bx_in, by_in, bw_in, "CARGA CPU", f"{tel['cpu']}%", tel["cpu"], c_pri)
        self._dibujar_barra_metrica(p, bx_in, by_in + 42, bw_in, "MEMORIA RAM", f"{tel['ram']}%", tel["ram"], c_sec)
        gpu_str = str(tel["gpu_uso"]).replace("%", "").strip()
        gpu_pct = float(gpu_str) if gpu_str.isdigit() else 12.0
        self._dibujar_barra_metrica(p, bx_in, by_in + 84, bw_in, f"NVIDIA RTX 4050 ({tel['gpu_temp']})", str(tel["gpu_uso"]), gpu_pct, c_acc)
        self._dibujar_barra_metrica(p, bx_in, by_in + 126, bw_in, f"BATERÍA ({'AC' if tel['cargando'] else 'BAT'})", f"{tel['bat']}%", tel["bat"], c_pri)

        p.setPen(QColor("#9AC4DC"))
        p.setFont(QFont("Monospace", 8))
        p.drawText(QRectF(bx_in, by_in + 172, bw_in, 20), Qt.AlignLeft | Qt.AlignVCenter, f"PERFIL TÉRMICO : {tel['perfil']}")
        p.drawText(QRectF(bx_in, by_in + 192, bw_in, 20), Qt.AlignLeft | Qt.AlignVCenter, f"RED LOCAL IP   : {tel['ip']}")

        card_wav = QRectF(c1_x, top_y + col_h * 0.62 + 12, col_w, col_h * 0.38 - 12)
        self._dibujar_tarjeta_panel(p, card_wav, "ESPECTRO DE VOZ Y PIPELINE TURBO")
        cy_w = card_wav.center().y() + 12
        amp = 26.0 if self.estado_agente in ("ESCUCHANDO", "HABLANDO") else (14.0 if self.estado_agente == "PROCESANDO" else 5.0)
        path_w = QPainterPath()
        for i in range(61):
            frac = i / 60.0
            px = card_wav.x() + 16 + frac * (card_wav.width() - 32)
            py = cy_w + math.sin(frac * math.pi) * amp * math.sin(frac * 18.0 + self.pulso * 2.5)
            path_w.moveTo(px, py) if i == 0 else path_w.lineTo(px, py)
        p.setPen(QPen(c_sec, 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path_w)

        # Columna 2: Reactor Arc y Redes PyTorch
        card_core = QRectF(c2_x, top_y, col_w, col_h)
        self._dibujar_tarjeta_panel(p, card_core, "ORBE HOLOGRÁFICO 3D & REDES PYTORCH (CUDA)" if self.cfg.estilo_nucleo == "orbe_3d" else "NÚCLEO REACTOR & REDES PYTORCH (CUDA)")
        rcx, rcy = card_core.center().x(), top_y + col_h * 0.32
        rad = min(col_w * 0.34, col_h * 0.245) if self.cfg.estilo_nucleo == "orbe_3d" else min(col_w * 0.30, col_h * 0.22)
        self.zona_nucleo = QRectF(rcx - rad, rcy - rad, rad * 2, rad * 2)
        self._dibujar_nucleo(p, rcx, rcy, rad)

        p.setPen(c_pri)
        p.setFont(QFont("Sans Serif", 13, QFont.Bold))
        p.drawText(QRectF(c2_x + 14, rcy + rad + 12, col_w - 28, 26), Qt.AlignCenter, "MODO SILENCIO (CLASE)" if self.silenciado else self.estado_agente)
        p.setPen(QColor("#D8EEF8"))
        p.setFont(QFont("Sans Serif", 8))
        p.drawText(QRectF(c2_x + 16, rcy + rad + 38, col_w - 32, 34), Qt.AlignCenter | Qt.TextWordWrap, self.subtexto_agente[:110])

        ny = rcy + rad + 82
        modulos_nn = [
            ("FASE 1 · JarvisAudioCNN", "Log-Mel 2ch · ~1.4 ms · ACTIVA", c_pri),
            ("FASE 2 · JarvisIntentNet v3", "MiniLM TL + OOD · ~5.0 ms · ACTIVA", c_sec),
            ("FASE 3 · JarvisVoiceEmbedder", "ResTDNN 128D · EER 0.0% · ACTIVA", c_acc),
            ("SEGURIDAD · Biometría Híbrida", "78% PyTorch + 22% MFCC v4", c_pri),
        ]
        for idx_m, (tit_m, desc_m, col_m) in enumerate(modulos_nn):
            box_m = QRectF(c2_x + 16, ny + idx_m * 44, col_w - 32, 38)
            if box_m.bottom() > card_core.bottom() - 10:
                break
            p.setPen(QPen(QColor(col_m.red(), col_m.green(), col_m.blue(), 130), 1.0))
            p.setBrush(QColor(12, 32, 48, 175))
            p.drawRoundedRect(box_m, 6.0, 6.0)
            p.setPen(col_m)
            p.setFont(QFont("Monospace", 8, QFont.Bold))
            p.drawText(QRectF(box_m.x() + 10, box_m.y() + 3, box_m.width() - 20, 16), Qt.AlignLeft | Qt.AlignVCenter, tit_m)
            p.setPen(QColor("#B7D5E8"))
            p.setFont(QFont("Monospace", 7))
            p.drawText(QRectF(box_m.x() + 10, box_m.y() + 19, box_m.width() - 20, 16), Qt.AlignLeft | Qt.AlignVCenter, desc_m)

        # Columna 3: Classroom y Ecosistema Multi-Agente
        card_edu = QRectF(c3_x, top_y, col_w, col_h * 0.58)
        self._dibujar_tarjeta_panel(p, card_edu, "CLASSROOM & AGENDA ACADÉMICA (FI-UNAM)")
        tareas = tel.get("tareas", [])
        ty = top_y + 44
        if not tareas:
            p.setPen(QColor("#8FB8D0"))
            p.setFont(QFont("Sans Serif", 9))
            p.drawText(QRectF(c3_x + 16, ty, col_w - 32, 40), Qt.AlignLeft | Qt.AlignVCenter, "Sin tareas vencidas. Memoria Mark XVII depurada.")
        else:
            for t in tareas[:5]:
                p.setPen(c_acc)
                p.setFont(QFont("Monospace", 8, QFont.Bold))
                p.drawText(QRectF(c3_x + 16, ty, col_w - 32, 18), Qt.AlignLeft | Qt.AlignVCenter, f"▸ {t['titulo']}")
                p.setPen(QColor("#9AC4DC"))
                p.setFont(QFont("Monospace", 7))
                p.drawText(QRectF(c3_x + 26, ty + 17, col_w - 42, 16), Qt.AlignLeft | Qt.AlignVCenter, f"Entrega: {t['entrega']}")
                ty += 38

        card_duo = QRectF(c3_x, top_y + col_h * 0.58 + 12, col_w, col_h * 0.42 - 12)
        self._dibujar_tarjeta_panel(p, card_duo, "ECOSISTEMA MULTI-AGENTE (ENLACE DÚO)")
        agentes = listar_agentes_activos()
        ay = card_duo.y() + 42
        p.setPen(c_pri if self.duo_activo else QColor("#8FB8D0"))
        p.setFont(QFont("Monospace", 8, QFont.Bold))
        p.drawText(QRectF(c3_x + 16, ay, col_w - 32, 18), Qt.AlignLeft | Qt.AlignVCenter, f"MODO DÚO: {'SINCRONIZADO' if self.duo_activo else 'INDEPENDIENTE'} ({len(agentes)} activos)")
        ay += 24
        for ag in agentes[:4]:
            p.setPen(QColor(ag.get("color", "#00D4FF")))
            p.setFont(QFont("Monospace", 8, QFont.Bold))
            p.drawText(QRectF(c3_x + 16, ay, col_w - 32, 18), Qt.AlignLeft | Qt.AlignVCenter, f"● {ag.get('nombre')} [{ag.get('estado')}]")
            ay += 21

        p.setPen(c_sec)
        p.setFont(QFont("Monospace", 8))
        p.drawText(QRectF(32, h - 42, w - 64, 22), Qt.AlignLeft | Qt.AlignVCenter, f"ÚLTIMA ACTIVIDAD: {self.ultimo_comando[:95]}   |   1 Clic Orbe 3D o ESC: Volver a Ventana")

    def paintEvent(self, event) -> None:
        tel = self._leer_telemetria_segura()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        if self.modo_vista == "fullscreen":
            self._pintar_fullscreen(p, tel)
        elif self.modo_vista == "mini":
            self._pintar_mini(p, tel)
        else:
            self._pintar_normal(p, tel)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        hover_nuevo = ""
        for k, r in self.zonas_botones.items():
            if r.contains(pos):
                hover_nuevo = k
                break
        if hover_nuevo != self.boton_hover:
            self.boton_hover = hover_nuevo
            self.setCursor(Qt.PointingHandCursor if (hover_nuevo or self.zona_nucleo.contains(pos)) else Qt.ArrowCursor)
            self.update()
        elif self.zona_nucleo.contains(pos):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

        if self.drag_pos is not None and self.modo_vista != "fullscreen":
            self.move(event.globalPosition().toPoint() - self.drag_pos)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            return
        pos = event.position()
        for k, r in self.zonas_botones.items():
            if r.contains(pos):
                if k == "silenciar":
                    self.alternar_silencio()
                elif k == "fullscreen":
                    self.cambiar_modo_vista("fullscreen")
                elif k == "duo":
                    self.alternar_duo()
                elif k == "mini":
                    self.cambiar_modo_vista("mini")
                elif k == "normal":
                    self.cambiar_modo_vista("normal")
                elif k == "cerrar":
                    self.ocultar_ventana_hud()
                return

        if self.zona_nucleo.contains(pos):
            self.cambiar_modo_vista("normal" if self.modo_vista == "fullscreen" else "fullscreen")
            return

        if self.modo_vista != "fullscreen":
            self.drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseReleaseEvent(self, event) -> None:
        self.drag_pos = None

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.modo_vista == "fullscreen":
            self.cambiar_modo_vista("normal")


def lanzar_hud_universal(cfg: AgentHUDConfig, modo_inicial: str = "normal") -> None:
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    hud = UniversalHolographicHUD(cfg, modo_inicial=modo_inicial)
    hud.show()
    app.exec()
