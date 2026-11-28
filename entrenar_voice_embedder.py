#!/usr/bin/env python3
"""
J.A.R.V.I.S. - Fase 3: Dataset y Entrenamiento Métrico (Batch-Hard Triplet + Cosine Margin Loss)
Uso:
  python entrenar_voice_embedder.py --grabar      # Graba Max (silencio + música) + otras voces reales (~2 min)
  python entrenar_voice_embedder.py --entrenar    # Entrena en GPU RTX 4050 y calibra umbral por EER
  python entrenar_voice_embedder.py --probar      # Prueba en vivo Neural + Híbrido v4
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

import io
import random
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

DIRECTORIO_BASE = Path.home() / "jarvis"
if str(DIRECTORIO_BASE) not in sys.path:
    sys.path.insert(0, str(DIRECTORIO_BASE))

from jarvis_voice_embedder import (
    DIR_MODELOS_NN,
    JarvisVoiceEmbedder,
    RUTA_MODELO_VOICE_NN,
    SAMPLE_RATE_VOICE,
    VENTANA_VOICE_MUESTRAS,
    recortar_silencio_activo,
    verificar_hablante_neuronal,
)

DIR_VOICE_DS = DIRECTORIO_BASE / "dataset_nn" / "voice_metric"
DIR_RUIDO_F1 = DIRECTORIO_BASE / "dataset_nn" / "ruido_ambiente"


def _grabar_array(duracion_s: float = 3.0) -> np.ndarray:
    n_samples = int(SAMPLE_RATE_VOICE * duracion_s)
    audio = sd.rec(n_samples, samplerate=SAMPLE_RATE_VOICE, channels=1, dtype="float32")
    sd.wait()
    arr = audio.reshape(-1).astype(np.float32)
    return arr - float(np.mean(arr))


def _guardar_clip_voz(subcarpeta: str, arr: np.ndarray) -> Path:
    dest = DIR_VOICE_DS / subcarpeta
    dest.mkdir(parents=True, exist_ok=True)
    n = len(list(dest.glob("clip_*.npy"))) + 1
    ruta = dest / f"clip_{n:03d}_{int(time.time()*1000)%100000}.npy"
    np.save(ruta, arr.astype(np.float32))
    return ruta


def modo_grabar_voice_dataset() -> None:
    frases_silencio = [
        "Jarvis, dime qué se muestra en mi pantalla ahora mismo.",
        "Jarvis, proyecta un modelo tres D del motor de inducción.",
        "Jarvis, revisa mis pendientes de Classroom y Gmail.",
        "Jarvis, abre Onshape, Visual Studio Code y LaTeX.",
        "Jarvis, activa el modo ahorro de batería por favor.",
        "Jarvis, investiga a fondo sobre control vectorial.",
        "Jarvis, guarda una caja negra y clipea los últimos segundos.",
        "Jarvis, activa el modo silencio que voy a entrar a clase.",
        "Jarvis, escanea quién está conectado en mi red Wi-Fi.",
        "Hola Jarvis, ¿cómo ves la telemetría de mi laptop hoy?",
        "Oye Jarvis, pausa la música y dime qué hora es.",
        "Jarvis, cambia de canción y pon mi playlist Rework.",
    ]
    frases_musica = [
        "Jarvis, baja el volumen o cambia la canción.",
        "Jarvis, pausa Spotify un segundo por favor.",
        "Jarvis, dime qué pendientes tengo hoy en el laboratorio.",
        "Jarvis, analiza el código que tengo abierto en pantalla.",
        "Oye Jarvis, pon la siguiente pista ahora mismo.",
        "Jarvis, pon el modo turbo en los ventiladores.",
        "Jarvis, apaga la luz del teclado y dime la batería.",
        "Jarvis, abre el proyector tres D del rover.",
    ]

    print("\n============================================================")
    print("  DATASET FASE 3 — JarvisVoiceEmbedder (MÉTRICA PROFUNDA)")
    print("============================================================")
    print("Paso 1/3: 12 frases de TU VOZ en silencio (pausando Spotify)...\n")
    subprocess.run(["playerctl", "--player=spotify", "pause"], stderr=subprocess.DEVNULL, check=False)

    for i, frase in enumerate(frases_silencio, start=1):
        while True:
            input(f"[MAX SILENCIO {i:02d}/12] Presiona ENTER y di:\n  » \"{frase}\"")
            print("  Grabando 3.0 s...")
            arr = _grabar_array(3.0)
            pico = float(np.max(np.abs(arr)))
            if pico >= 0.04:
                _guardar_clip_voz("max_silencio", arr)
                print(f"  [OK] Guardado (pico={pico:.3f})\n")
                break
            print("  [!] Audio muy bajo, repite hablando normal.\n")

    print("\n------------------------------------------------------------")
    print("Paso 2/3: 8 frases de TU VOZ CON SPOTIFY A BUEN VOLUMEN (Efecto Lombard)")
    input("Pon música fuerte en Spotify y presiona ENTER para iniciar...")
    subprocess.run(["playerctl", "--player=spotify", "play"], stderr=subprocess.DEVNULL, check=False)
    time.sleep(0.8)

    for i, frase in enumerate(frases_musica, start=1):
        input(f"[MAX MÚSICA {i:02d}/08] Presiona ENTER y di:\n  » \"{frase}\"")
        print("  Grabando 3.0 s...")
        arr = _grabar_array(3.0)
        _guardar_clip_voz("max_musica", arr)
        print(f"  [OK] Guardado (pico={float(np.max(np.abs(arr))):.3f})\n")

    subprocess.run(["playerctl", "--player=spotify", "pause"], stderr=subprocess.DEVNULL, check=False)

    print("\n------------------------------------------------------------")
    print("Paso 3/3: 16 clips de OTRAS VOCES (Impostores reales a través del mismo micrófono)")
    print("TIP: Pon en tu celular videos/podcasts de 3 o 4 personas DISTINTAS (hombres y mujeres)")
    print("     hablando cerca de la laptop. Grabaremos 16 clips automáticos de 3.0 s (con pausa entre bloques).")

    for bloque, desc in enumerate(["Voz externa 1 (hombre)", "Voz externa 2 (otro hombre)", "Voz externa 3 (mujer)", "Voz externa 4 (otro video/persona)"], start=1):
        input(f"\n[OTRAS VOCES — Bloque {bloque}/4: {desc}] Pon el video hablando y presiona ENTER...")
        for j in range(1, 5):
            print(f"  Grabando clip {j}/4 (3.0 s)...")
            arr = _grabar_array(3.0)
            _guardar_clip_voz("otros_voces", arr)
            print(f"  [OK] Impostor guardado (pico={float(np.max(np.abs(arr))):.3f})")
            time.sleep(0.25)

    print("\n[OK] Dataset biométrico guardado en ~/jarvis/dataset_nn/voice_metric/")
    print("     Siguiente paso: python entrenar_voice_embedder.py --entrenar\n")


def _extraer_segmento_1_5s(arr: np.ndarray, aleatorio: bool = True) -> np.ndarray:
    activo = recortar_silencio_activo(arr)
    L = VENTANA_VOICE_MUESTRAS
    if len(activo) <= L:
        rep = int(np.ceil(L / float(max(1, len(activo)))))
        seg = np.tile(activo, rep)[:L]
    elif aleatorio:
        ini = random.randint(0, len(activo) - L)
        seg = activo[ini : ini + L]
    else:
        ini = (len(activo) - L) // 2
        seg = activo[ini : ini + L]
    return seg.astype(np.float32)


class DatasetVoiceMetric(Dataset):
    """Genera pares balanceados (Max=1, Impostor=0) con aumentación acústica de ruido/ganancia."""

    def __init__(self, positivos: list[np.ndarray], negativos: list[np.ndarray], ruidos: list[np.ndarray], entrenar: bool = True, muestras_por_epoca: int = 384):
        self.positivos = positivos
        self.negativos = negativos
        self.ruidos = ruidos
        self.entrenar = entrenar
        if entrenar:
            self.n_total = muestras_por_epoca
        else:
            self.eval_items = [(x, 1) for x in positivos] + [(x, 0) for x in negativos]
            self.n_total = len(self.eval_items)

    def __len__(self) -> int:
        return self.n_total

    def _aumentar(self, seg: np.ndarray) -> np.ndarray:
        x = seg.copy()
        # 1. Ganancia aleatoria (simula hablar cerca o lejos)
        x = x * random.uniform(0.55, 1.45)
        # 2. Desplazamiento circular sutil
        x = np.roll(x, random.randint(-1600, 1600))
        # 3. Mezcla con ruido real del cuarto (de Fase 1)
        if self.ruidos and random.random() < 0.55:
            r = random.choice(self.ruidos)
            rep = int(np.ceil(len(x) / float(len(r))))
            r_fit = np.tile(r, rep)[: len(x)]
            x = x + random.uniform(0.05, 0.30) * r_fit
        # 4. Ruido gaussiano suave
        if random.random() < 0.45:
            x = x + np.random.normal(0.0, random.uniform(0.0005, 0.005), size=x.shape).astype(np.float32)
        return np.clip(x, -1.0, 1.0)

    def __getitem__(self, idx: int):
        if self.entrenar:
            es_pos = (idx % 2 == 0)
            fuente = self.positivos if es_pos else self.negativos
            raw = random.choice(fuente)
            seg = self._aumentar(_extraer_segmento_1_5s(raw, aleatorio=True))
            return torch.from_numpy(seg), torch.tensor(1 if es_pos else 0, dtype=torch.long)
        raw, label = self.eval_items[idx]
        seg = _extraer_segmento_1_5s(raw, aleatorio=False)
        return torch.from_numpy(seg), torch.tensor(label, dtype=torch.long)


def batch_hard_triplet_cosine_loss(embs: torch.Tensor, labels: torch.Tensor, margin: float = 0.35) -> torch.Tensor:
    """Batch-Hard Triplet Loss usando distancia coseno d(u, v) = 1 - u·v."""
    sim = torch.matmul(embs, embs.T)
    dist = 1.0 - sim
    n = embs.size(0)
    eye = torch.eye(n, dtype=torch.bool, device=embs.device)

    pos_mask = (labels.unsqueeze(0) == labels.unsqueeze(1)) & (~eye)
    neg_mask = (labels.unsqueeze(0) != labels.unsqueeze(1))

    # Positivo más lejano y negativo más cercano para cada ancla de la clase Max (label == 1)
    anclas_max = (labels == 1)
    if int(anclas_max.sum().item()) < 2 or int((labels == 0).sum().item()) < 1:
        return torch.tensor(0.0, device=embs.device)

    dist_pos = dist.masked_fill(~pos_mask, -1.0)
    hardest_pos = dist_pos.max(dim=1).values

    dist_neg = dist.masked_fill(~neg_mask, 1e6)
    hardest_neg = dist_neg.min(dim=1).values

    triplets = F.relu(hardest_pos[anclas_max] - hardest_neg[anclas_max] + margin)
    return triplets.mean()


def calcular_eer_y_umbral(scores_pos: list[float], scores_neg: list[float]) -> tuple[float, float]:
    """Calcula el Equal Error Rate (EER) y el umbral óptimo de decisión."""
    umbrales = np.linspace(-0.2, 1.0, 241)
    mejor_diff = 999.0
    mejor_eer = 0.5
    mejor_umb = 0.60
    p_arr = np.asarray(scores_pos, dtype=np.float64)
    n_arr = np.asarray(scores_neg, dtype=np.float64)

    for u in umbrales:
        frr = float(np.mean(p_arr < u))   # Falsos rechazos a Max
        far = float(np.mean(n_arr >= u))  # Falsas aceptaciones a intrusos
        diff = abs(frr - far)
        if diff < mejor_diff:
            mejor_diff = diff
            mejor_eer = 0.5 * (frr + far)
            mejor_umb = float(u)

    # Si hubo separación perfecta (EER = 0%), colocar el umbral en el punto medio seguro con ligero sesgo pro-Max
    if mejor_eer < 0.001 and len(p_arr) > 0 and len(n_arr) > 0:
        min_p = float(np.min(p_arr))
        max_n = float(np.max(n_arr))
        if min_p > max_n:
            mejor_umb = round(max_n + 0.42 * (min_p - max_n), 3)

    return round(mejor_eer, 4), round(mejor_umb, 3)


def modo_entrenar_voice_embedder(epocas: int = 45) -> None:
    print("\n============================================================")
    print("  ENTRENAMIENTO FASE 3 — JarvisVoiceEmbedder (METRIC LEARNING)")
    print("============================================================")

    def _cargar(carpeta: Path) -> list[np.ndarray]:
        if not carpeta.exists():
            return []
        return [np.load(f).astype(np.float32).reshape(-1) for f in sorted(carpeta.glob("*.npy"))]

    max_sil = _cargar(DIR_VOICE_DS / "max_silencio")
    max_mus = _cargar(DIR_VOICE_DS / "max_musica")
    otros = _cargar(DIR_VOICE_DS / "otros_voces")
    ruidos = _cargar(DIR_RUIDO_F1)

    print(f"  Max (silencio) : {len(max_sil)} clips")
    print(f"  Max (música)   : {len(max_mus)} clips")
    print(f"  Otras voces    : {len(otros)} clips")
    print(f"  Ruido ambiente : {len(ruidos)} clips (reutilizados de Fase 1 para aumentación)")

    if len(max_sil) + len(max_mus) < 8 or len(otros) < 8:
        print("\n[!] Necesitas al menos 8 clips de tu voz y 8 de otras voces. Ejecuta primero: --grabar")
        return

    rng = random.Random(42)
    rng.shuffle(max_sil)
    rng.shuffle(max_mus)
    rng.shuffle(otros)

    n_val_sil = max(2, int(round(len(max_sil) * 0.25)))
    n_val_mus = max(1, int(round(len(max_mus) * 0.25))) if max_mus else 0
    n_val_otr = max(3, int(round(len(otros) * 0.25)))

    val_pos = max_sil[:n_val_sil] + max_mus[:n_val_mus]
    tr_pos_sil = max_sil[n_val_sil:]
    tr_pos_mus = max_mus[n_val_mus:]
    tr_pos = tr_pos_sil + tr_pos_mus

    val_neg = otros[:n_val_otr]
    tr_neg = otros[n_val_otr:]

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"\nDispositivo: {device}" + (f" ({torch.cuda.get_device_name(0)})" if device.type == "cuda" else ""))
    print(f"Split sin fuga -> Train: {len(tr_pos)} Max + {len(tr_neg)} Otros | Val: {len(val_pos)} Max + {len(val_neg)} Otros\n")

    ds_train = DatasetVoiceMetric(tr_pos, tr_neg, ruidos, entrenar=True, muestras_por_epoca=384)
    dl_train = DataLoader(ds_train, batch_size=16, shuffle=True, drop_last=True)

    modelo = JarvisVoiceEmbedder(embed_dim=128).to(device)
    # Prototipo entrenable de Max en la hiperesfera (Cosine Margin Loss)
    proto_max = nn.Parameter(F.normalize(torch.randn(1, 128, device=device), p=2, dim=-1))
    opt = torch.optim.AdamW(list(modelo.parameters()) + [proto_max], lr=1.8e-3, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epocas)

    mejor_eer, mejor_sep = 1.0, -999.0
    mejor_estado = None
    t0 = time.time()

    for ep in range(1, epocas + 1):
        modelo.train()
        loss_ep = 0.0
        pasos = 0
        for bx, by in dl_train:
            bx, by = bx.to(device), by.to(device)
            opt.zero_grad(set_to_none=True)
            embs = modelo(bx, aplicar_spec_augment=True)

            # 1. Batch-Hard Cosine Triplet Loss
            l_trip = batch_hard_triplet_cosine_loss(embs, by, margin=0.35)

            # 2. Cosine Prototype Margin Loss (atrae Max a >=0.85, empuja impostores a <=0.20)
            p_unit = F.normalize(proto_max, p=2, dim=-1)
            sim_p = torch.matmul(embs, p_unit.T).squeeze(-1)
            mask_m = (by == 1)
            mask_o = (by == 0)
            l_pos = F.relu(0.85 - sim_p[mask_m]).pow(2).mean() if mask_m.any() else 0.0
            l_neg = F.relu(sim_p[mask_o] - 0.20).pow(2).mean() if mask_o.any() else 0.0

            loss = l_trip + 1.4 * (l_pos + l_neg)
            loss.backward()
            opt.step()
            loss_ep += float(loss.item())
            pasos += 1
        sched.step()

        # Evaluación en clips de validación nunca vistos
        modelo.eval()
        with torch.no_grad():
            segs_tr_p = torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in tr_pos]).to(device)
            embs_tr_p = modelo(segs_tr_p, aplicar_spec_augment=False)
            c_ref = F.normalize(embs_tr_p.mean(dim=0, keepdim=True), p=2, dim=-1)

            segs_vp = torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in val_pos]).to(device)
            segs_vn = torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in val_neg]).to(device)
            s_vp = torch.matmul(modelo(segs_vp, False), c_ref.T).squeeze(-1).cpu().tolist()
            s_vn = torch.matmul(modelo(segs_vn, False), c_ref.T).squeeze(-1).cpu().tolist()

        eer, _ = calcular_eer_y_umbral(s_vp, s_vn)
        sep = float(np.mean(s_vp) - np.mean(s_vn))

        if eer < mejor_eer or (eer == mejor_eer and sep > mejor_sep):
            mejor_eer, mejor_sep = eer, sep
            mejor_estado = {k: v.detach().cpu().clone() for k, v in modelo.state_dict().items()}

        if ep == 1 or ep % 5 == 0 or ep == epocas:
            print(
                f"  Época {ep:02d}/{epocas} | Loss: {loss_ep/max(1,pasos):.4f} | "
                f"Val Max: {np.mean(s_vp):.3f} vs Otros: {np.mean(s_vn):.3f} (Brecha: {sep:+.3f}) | EER: {eer*100:4.1f}%"
            )

    # Cargar mejor modelo y construir centroides finales (Global + Silencio + Música) + calibrar umbrales
    modelo.load_state_dict(mejor_estado)
    modelo.eval()
    with torch.no_grad():
        todos_max = tr_pos + val_pos
        segs_all = torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in todos_max]).to(device)
        embs_all = modelo(segs_all, aplicar_spec_augment=False)
        c_global = F.normalize(embs_all.mean(dim=0, keepdim=True), p=2, dim=-1)

        lista_cent = [c_global]
        if tr_pos_sil:
            e_s = modelo(torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in tr_pos_sil]).to(device), False)
            lista_cent.append(F.normalize(e_s.mean(dim=0, keepdim=True), p=2, dim=-1))
        if tr_pos_mus:
            e_m = modelo(torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in tr_pos_mus]).to(device), False)
            lista_cent.append(F.normalize(e_m.mean(dim=0, keepdim=True), p=2, dim=-1))
        centroides_t = torch.cat(lista_cent, dim=0)

        # Recalcular scores de validación contra centroides + muestras de entrenamiento (sin fuga)
        embs_tr_ref = modelo(torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in tr_pos]).to(device), False)
        c_tr_only = F.normalize(embs_tr_ref.mean(dim=0, keepdim=True), p=2, dim=-1)
        e_vp = modelo(torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in val_pos]).to(device), False)
        e_vn = modelo(torch.stack([torch.from_numpy(_extraer_segmento_1_5s(x, False)) for x in val_neg]).to(device), False)

        sc_vp = (0.55 * torch.matmul(e_vp, c_tr_only.T).squeeze(-1) + 0.45 * torch.matmul(e_vp, embs_tr_ref.T).topk(k=min(3, len(tr_pos)), dim=-1).values.mean(dim=-1)).cpu().tolist()
        sc_vn = (0.55 * torch.matmul(e_vn, c_tr_only.T).squeeze(-1) + 0.45 * torch.matmul(e_vn, embs_tr_ref.T).topk(k=min(3, len(tr_pos)), dim=-1).values.mean(dim=-1)).cpu().tolist()

    eer_final, umbral_limpio = calcular_eer_y_umbral(sc_vp, sc_vn)
    umbral_limpio = round(max(0.45, min(0.78, umbral_limpio)), 3)
    umbral_ruido = round(max(0.38, umbral_limpio - 0.08), 3)

    DIR_MODELOS_NN.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": mejor_estado,
            "centroides": centroides_t.detach().cpu(),
            "muestras_max": embs_all.detach().cpu(),
            "embed_dim": 128,
            "eer": float(eer_final),
            "val_sep": float(mejor_sep),
            "umbral_limpio": float(umbral_limpio),
            "umbral_ruido": float(umbral_ruido),
            "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
            "arquitectura": "JarvisVoiceEmbedder_v1_ResTDNN_ASP",
        },
        RUTA_MODELO_VOICE_NN,
    )

    print("\n============================================================")
    print(f"[OK] JarvisVoiceEmbedder guardado en {RUTA_MODELO_VOICE_NN}")
    print(f"     Val Max (min/med): {min(sc_vp):.3f} / {np.mean(sc_vp):.3f} | Val Otros (med/max): {np.mean(sc_vn):.3f} / {max(sc_vn):.3f}")
    print(f"     EER en validación: {eer_final*100:.1f}% | Umbral silencio: {umbral_limpio} | Con música: {umbral_ruido}")
    print(f"     Tiempo total: {time.time() - t0:.1f}s")
    print("============================================================\n")


def modo_probar_voice_embedder() -> None:
    if not RUTA_MODELO_VOICE_NN.exists():
        print("[!] Primero graba (--grabar) y entrena (--entrenar) el modelo.")
        return
    from jarvis_voice_id import verificar_hablante, _spotify_jugando_ahora

    mus = _spotify_jugando_ahora()
    print(f"\nHabla tú (o reproduce una voz externa) durante 3.5 s (Spotify: {'SÍ' if mus else 'NO'})...")
    arr = _grabar_array(3.5)
    int16 = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE_VOICE)
        wf.writeframes(int16.tobytes())
    wav_b = buf.getvalue()

    res_nn = verificar_hablante_neuronal(wav_b, musica_activa=mus)
    es_max, sc_hib, det_hib = verificar_hablante(wav_b, musica_activa=mus)
    print(f"\n>>> [SOLO PYTORCH EMBEDDER]: {'MAX' if res_nn['es_max'] else 'INTRUSO'} | Cos={res_nn['score_cos_raw']:.3f} (Umb={res_nn['umbral']:.3f} | {res_nn['dispositivo'].upper()} {res_nn['latencia_ms']}ms)")
    print(f">>> [VEREDICTO FINAL HÍBRIDO]: {'AUTORIZADO (ES MAX)' if es_max else 'INVITADO NO AUTORIZADO'}")
    print(f">>> {det_hib}\n")


if __name__ == "__main__":
    if "--grabar" in sys.argv:
        modo_grabar_voice_dataset()
    elif "--entrenar" in sys.argv:
        modo_entrenar_voice_embedder()
    elif "--probar" in sys.argv:
        modo_probar_voice_embedder()
    else:
        print("Uso: python entrenar_voice_embedder.py [--grabar | --entrenar | --probar]")
