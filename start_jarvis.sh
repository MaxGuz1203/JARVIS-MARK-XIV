#!/usr/bin/env bash
export HOME="${HOME:-/home/$(whoami)}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=${XDG_RUNTIME_DIR}/bus}"
export PULSE_SERVER="${PULSE_SERVER:-unix:${XDG_RUNTIME_DIR}/pulse/native}"
export DISPLAY="${DISPLAY:-:0}"

LOG="/tmp/jarvis_boot.log"
echo "=== J.A.R.V.I.S. Boot $(date '+%Y-%m-%d %H:%M:%S') ===" >> "$LOG"

# Evitar instancias duplicadas solo de J.A.R.V.I.S. (no afecta a J.U.L.I.E.T.A.)
pkill -f "jarvis_wake.py" 2>/dev/null || true
sleep 0.4

# Esperar hasta 25 s a que PipeWire/WirePlumber exponga el micrófono real
MIC_LISTO=0
for i in $(seq 1 50); do
    if pactl info >/dev/null 2>&1; then
        SRC=$(pactl get-default-source 2>/dev/null || true)
        if [ -n "$SRC" ] && [[ "$SRC" != *.monitor ]]; then
            MIC_LISTO=1
            echo "[OK] PipeWire listo en intento $i (source: $SRC)" >> "$LOG"
            break
        fi
    fi
    sleep 0.5
done

if [ "$MIC_LISTO" -eq 0 ]; then
    echo "[AVISO] PipeWire tardó más de 25 s; continuando con reintento interno en Python." >> "$LOG"
fi

# Asegurar micrófono y bocinas activos sin silencio
wpctl set-mute @DEFAULT_AUDIO_SOURCE@ 0 2>/dev/null || true
wpctl set-volume @DEFAULT_AUDIO_SOURCE@ 0.12 2>/dev/null || true
wpctl set-mute @DEFAULT_AUDIO_SINK@ 0 2>/dev/null || true

cd "$HOME/jarvis" || exit 1
exec "$HOME/jarvis/.venv/bin/python" -u "$HOME/jarvis/jarvis_wake.py" >> "$LOG" 2>&1
