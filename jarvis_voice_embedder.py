#!/usr/bin/env python3
"""
J.A.R.V.I.S. - Fase 3: JarvisVoiceEmbedder (Red Neuronal Métrica de Biometría Vocal en PyTorch)
- Arquitectura: Log-Mel CMVN (64 bandas) -> ResTDNN 1D con Squeeze-and-Excitation -> Attentive Statistics Pooling -> Embedding L2 (128 dims).
- Inferencia por ventanas deslizantes de 1.5 s en un solo batch sobre GPU NVIDIA (CUDA ~2 ms) o CPU.
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

import io
import time
import wave
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

DIRECTORIO_BASE = Path.home() / "jarvis"
DIR_MODELOS_NN = DIRECTORIO_BASE / "modelos_nn"
RUTA_MODELO_VOICE_NN = DIR_MODELOS_NN / "jarvis_voice_embedder.pt"

SAMPLE_RATE_VOICE = 16000
VENTANA_VOICE_MUESTRAS = 24000  # 1.5 segundos exactos


def _banco_mel_voice(sr: int = SAMPLE_RATE_VOICE, n_fft: int = 512, n_mels: int = 64, f_min: float = 80.0, f_max: float = 7600.0) -> np.ndarray:
    def hz_to_mel(hz):
        return 2595.0 * np.log10(1.0 + hz / 700.0)

    def mel_to_hz(mel):
        return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)

    mels = np.linspace(hz_to_mel(f_min), hz_to_mel(f_max), n_mels + 2)
    hz = mel_to_hz(mels)
    bins = np.floor((n_fft + 1) * hz / sr).astype(int)
    n_bins = n_fft // 2 + 1
    fb = np.zeros((n_mels, n_bins), dtype=np.float32)

    for m in range(1, n_mels + 1):
        b_izq, b_cen, b_der = bins[m - 1], bins[m], bins[m + 1]
        if b_cen > b_izq:
            for k in range(b_izq, min(b_cen, n_bins)):
                fb[m - 1, k] = (k - b_izq) / float(b_cen - b_izq)
        if b_der > b_cen:
            for k in range(b_cen, min(b_der, n_bins)):
                fb[m - 1, k] = (b_der - k) / float(b_der - b_cen)
    return fb


class LogMelCMVNExtractor(nn.Module):
    """Extrae espectrogramas Log-Mel (B, 64, T) con normalización CMVN por frecuencia."""

    def __init__(self, sr: int = SAMPLE_RATE_VOICE, n_fft: int = 512, hop_length: int = 160, win_length: int = 400, n_mels: int = 64):
        super().__init__()
        self.n_fft = n_fft
        self.hop_length = hop_length
        self.win_length = win_length
        self.register_buffer("hann_win", torch.hann_window(win_length, dtype=torch.float32))
        self.register_buffer("mel_fb", torch.from_numpy(_banco_mel_voice(sr, n_fft, n_mels)))

    def forward(self, wav: torch.Tensor) -> torch.Tensor:
        if wav.dim() == 1:
            wav = wav.unsqueeze(0)
        stft = torch.stft(
            wav,
            n_fft=self.n_fft,
            hop_length=self.hop_length,
            win_length=self.win_length,
            window=self.hann_win,
            center=True,
            return_complex=True,
        )
        power = stft.real.pow(2) + stft.imag.pow(2)
        mel = torch.matmul(self.mel_fb, power).clamp(min=1e-7)
        log_mel = torch.log(mel)
        # CMVN por banda de frecuencia (invariante a volumen y ecualización global)
        media = log_mel.mean(dim=-1, keepdim=True)
        std = log_mel.std(dim=-1, keepdim=True).clamp(min=1e-5)
        return (log_mel - media) / std


class SEBlock1d(nn.Module):
    """Atención de canales (Squeeze-and-Excitation 1D) para resaltar bandas vocales."""

    def __init__(self, channels: int, reduction: int = 4):
        super().__init__()
        mid = max(16, channels // reduction)
        self.fc = nn.Sequential(
            nn.Linear(channels, mid),
            nn.GELU(),
            nn.Linear(mid, channels),
            nn.Sigmoid(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self.fc(x.mean(dim=-1)).unsqueeze(-1)
        return x * w


class ResTDNNBlock(nn.Module):
    """Bloque Convolucional Dilatado Residual estilo ECAPA-TDNN compacto."""

    def __init__(self, in_ch: int, out_ch: int, kernel_size: int = 3, dilation: int = 1):
        super().__init__()
        pad = (kernel_size - 1) * dilation // 2
        self.conv1 = nn.Conv1d(in_ch, out_ch, kernel_size=kernel_size, padding=pad, dilation=dilation, bias=False)
        self.bn1 = nn.BatchNorm1d(out_ch)
        self.conv2 = nn.Conv1d(out_ch, out_ch, kernel_size=3, padding=1, bias=False)
        self.bn2 = nn.BatchNorm1d(out_ch)
        self.se = SEBlock1d(out_ch)
        self.skip = nn.Conv1d(in_ch, out_ch, kernel_size=1, bias=False) if in_ch != out_ch else nn.Identity()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = F.gelu(self.bn1(self.conv1(x)))
        h = self.se(self.bn2(self.conv2(h)))
        return F.gelu(h + self.skip(x))


class AttentiveStatsPooling(nn.Module):
    """Agrega tramas temporales mediante atención aprendida -> [media_ponderada, std_ponderada]."""

    def __init__(self, in_dim: int, bottleneck: int = 64):
        super().__init__()
        self.att = nn.Sequential(
            nn.Conv1d(in_dim, bottleneck, kernel_size=1),
            nn.Tanh(),
            nn.Conv1d(bottleneck, in_dim, kernel_size=1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        alpha = torch.softmax(self.att(x), dim=-1)
        media = torch.sum(x * alpha, dim=-1)
        var = torch.sum(((x - media.unsqueeze(-1)) ** 2) * alpha, dim=-1).clamp(min=1e-6)
        std = torch.sqrt(var)
        return torch.cat([media, std], dim=-1)


class JarvisVoiceEmbedder(nn.Module):
    """Red Neuronal Profunda de Embeddings Vocales L2 (128 dims)."""

    def __init__(self, embed_dim: int = 128):
        super().__init__()
        self.extractor = LogMelCMVNExtractor()
        self.stem = nn.Sequential(
            nn.Conv1d(64, 96, kernel_size=5, padding=2, bias=False),
            nn.BatchNorm1d(96),
            nn.GELU(),
        )
        self.tdnn1 = ResTDNNBlock(96, 128, kernel_size=3, dilation=2)
        self.tdnn2 = ResTDNNBlock(128, 128, kernel_size=3, dilation=3)
        self.tdnn3 = ResTDNNBlock(128, 192, kernel_size=3, dilation=1)
        self.pool = AttentiveStatsPooling(192, bottleneck=64)
        self.proj = nn.Sequential(
            nn.Linear(384, embed_dim, bias=False),
            nn.BatchNorm1d(embed_dim),
        )

    def _spec_augment(self, x: torch.Tensor) -> torch.Tensor:
        b, f_dim, t_dim = x.shape
        x = x.clone()
        for i in range(b):
            if torch.rand(1).item() < 0.60:
                fw = int(torch.randint(4, 10, (1,)).item())
                f0 = int(torch.randint(0, max(1, f_dim - fw), (1,)).item())
                x[i, f0 : f0 + fw, :] = 0.0
            if torch.rand(1).item() < 0.60:
                tw = int(torch.randint(8, 22, (1,)).item())
                t0 = int(torch.randint(0, max(1, t_dim - tw), (1,)).item())
                x[i, :, t0 : t0 + tw] = 0.0
        return x

    def forward(self, wav: torch.Tensor, aplicar_spec_augment: bool = False) -> torch.Tensor:
        spec = self.extractor(wav)
        if self.training and aplicar_spec_augment:
            spec = self._spec_augment(spec)
        h = self.stem(spec)
        h = self.tdnn1(h)
        h = self.tdnn2(h)
        h = self.tdnn3(h)
        pooled = self.pool(h)
        emb = self.proj(pooled)
        return F.normalize(emb, p=2, dim=-1)


def recortar_silencio_activo(sig: np.ndarray, sr: int = SAMPLE_RATE_VOICE) -> np.ndarray:
    """Conserva los segmentos con energía vocal real para evitar evaluar silencio vacío."""
    blk = int(sr * 0.025)
    n_b = len(sig) // blk
    if n_b < 8:
        return sig
    rms = np.sqrt(np.mean(sig[: n_b * blk].reshape(n_b, blk) ** 2, axis=1))
    umb = max(0.010, float(np.percentile(rms, 90)) * 0.22)
    activos = np.where(rms >= umb)[0]
    if len(activos) < 6:
        return sig
    i0 = max(0, int(activos[0]) - 3) * blk
    i1 = min(len(sig), (int(activos[-1]) + 4) * blk)
    rec = sig[i0:i1]
    return rec if len(rec) >= int(sr * 0.45) else sig


def wav_bytes_a_float16k(wav_bytes: bytes) -> np.ndarray | None:
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            sr = wf.getframerate()
            n_ch = wf.getnchannels()
            raw = wf.readframes(wf.getnframes())
    except Exception:
        return None
    sig = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_ch > 1:
        sig = sig.reshape(-1, n_ch).mean(axis=1)
    if len(sig) < 1600:
        return None
    if sr != SAMPLE_RATE_VOICE:
        n_new = int(round(len(sig) * SAMPLE_RATE_VOICE / float(sr)))
        sig = np.interp(np.linspace(0, len(sig) - 1, n_new), np.arange(len(sig)), sig).astype(np.float32)
    return sig - float(np.mean(sig))


class _MotorVoiceEmbedder:
    def __init__(self):
        self.modelo: JarvisVoiceEmbedder | None = None
        self.centroides: torch.Tensor | None = None
        self.muestras_max: torch.Tensor | None = None
        self.umbral_limpio = 0.62
        self.umbral_ruido = 0.54
        self.eer = 0.0
        self.dispositivo = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.mtime_cargado = 0.0
        self._calentado = False

    def _cargar_si_necesario(self) -> bool:
        if not RUTA_MODELO_VOICE_NN.exists():
            return False
        mtime = RUTA_MODELO_VOICE_NN.stat().st_mtime
        if self.modelo is not None and mtime == self.mtime_cargado:
            return True
        try:
            ckpt = torch.load(RUTA_MODELO_VOICE_NN, map_location=self.dispositivo, weights_only=True)
            modelo = JarvisVoiceEmbedder(embed_dim=int(ckpt.get("embed_dim", 128))).to(self.dispositivo)
            modelo.load_state_dict(ckpt["state_dict"])
            modelo.eval()
            self.modelo = modelo
            self.centroides = ckpt["centroides"].to(self.dispositivo).float()
            self.muestras_max = ckpt["muestras_max"].to(self.dispositivo).float()
            self.umbral_limpio = float(ckpt.get("umbral_limpio", 0.62))
            self.umbral_ruido = float(ckpt.get("umbral_ruido", 0.54))
            self.eer = float(ckpt.get("eer", 0.0))
            self.mtime_cargado = mtime
            self._calentado = False
            return True
        except Exception as e:
            print(f"[Aviso VoiceEmbedder]: {e}")
            self.modelo = None
            return False

    def calentar(self) -> None:
        if self._cargar_si_necesario() and not self._calentado:
            with torch.no_grad():
                dummy = torch.zeros((1, VENTANA_VOICE_MUESTRAS), dtype=torch.float32, device=self.dispositivo)
                _ = self.modelo(dummy, aplicar_spec_augment=False)
            self._calentado = True

    def verificar_wav(self, wav_bytes: bytes, musica_activa: bool = False) -> dict | None:
        if not self._cargar_si_necesario():
            return None
        t0 = time.perf_counter()
        sig = wav_bytes_a_float16k(wav_bytes)
        if sig is None:
            return None
        sig = recortar_silencio_activo(sig)
        if len(sig) < int(SAMPLE_RATE_VOICE * 0.45):
            return None

        # Extraer ventanas solapadas de 1.5 s (paso 0.5 s) para aislar la voz de Max en ruido o multi-voz
        ventanas = []
        if len(sig) <= VENTANA_VOICE_MUESTRAS:
            rep = int(np.ceil(VENTANA_VOICE_MUESTRAS / float(len(sig))))
            ventanas.append(np.tile(sig, rep)[:VENTANA_VOICE_MUESTRAS])
        else:
            hop = int(SAMPLE_RATE_VOICE * 0.50)
            for ini in range(0, len(sig) - VENTANA_VOICE_MUESTRAS + 1, hop):
                ventanas.append(sig[ini : ini + VENTANA_VOICE_MUESTRAS])
                if len(ventanas) >= 8:
                    break
            if (len(sig) - VENTANA_VOICE_MUESTRAS) % hop != 0 and len(ventanas) < 9:
                ventanas.append(sig[-VENTANA_VOICE_MUESTRAS:])

        batch_t = torch.from_numpy(np.stack(ventanas, axis=0)).to(self.dispositivo)
        with torch.no_grad():
            embs = self.modelo(batch_t, aplicar_spec_augment=False)  # (W, 128)
            sim_cent = torch.matmul(embs, self.centroides.T).max(dim=-1).values
            sim_muestras = torch.matmul(embs, self.muestras_max.T).topk(k=min(3, self.muestras_max.shape[0]), dim=-1).values.mean(dim=-1)
            scores_w = (0.55 * sim_cent + 0.45 * sim_muestras).detach().cpu().numpy()

        scores_ord = np.sort(scores_w)[::-1]
        k_top = max(1, min(3, int(np.ceil(len(scores_ord) * 0.40))))
        top_win = float(np.mean(scores_ord[:k_top]))
        global_mean = float(np.mean(scores_w))
        # Mapear similitud coseno [-1, 1] -> score limpio [0, 1] manteniendo escala natural positiva
        score_cos = max(global_mean, 0.78 * top_win + 0.22 * global_mean)
        umbral_ef = self.umbral_ruido if musica_activa else self.umbral_limpio
        lat_ms = (time.perf_counter() - t0) * 1000.0

        return {
            "es_max": bool(score_cos >= umbral_ef),
            "score": float(np.clip(score_cos, 0.0, 1.0)),
            "score_cos_raw": float(score_cos),
            "umbral": float(umbral_ef),
            "top_win": float(top_win),
            "ventanas": len(ventanas),
            "dispositivo": str(self.dispositivo),
            "latencia_ms": round(lat_ms, 2),
        }


_MOTOR_VOICE_NN = _MotorVoiceEmbedder()


def calentar_gpu_voice() -> None:
    _MOTOR_VOICE_NN.calentar()


def verificar_hablante_neuronal(wav_bytes: bytes, musica_activa: bool = False) -> dict | None:
    return _MOTOR_VOICE_NN.verificar_wav(wav_bytes, musica_activa=musica_activa)


def info_voice_embedder() -> str:
    dev = "GPU CUDA (" + torch.cuda.get_device_name(0) + ")" if torch.cuda.is_available() else "CPU"
    if _MOTOR_VOICE_NN._cargar_si_necesario():
        n_params = sum(p.numel() for p in _MOTOR_VOICE_NN.modelo.parameters())
        return f"PyTorch VoiceEmbedder ACTIVO en {dev} ({n_params:,} params | EER: {_MOTOR_VOICE_NN.eer*100:.1f}%)"
    return f"PyTorch VoiceEmbedder listo en {dev} (ejecuta entrenar_voice_embedder.py --grabar)"
