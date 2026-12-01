#!/usr/bin/env python3
"""
J.A.R.V.I.S. - Fase 2 (v3): JarvisIntentNet con Transfer Learning en PyTorch
- Codificador semántico multilingüe congelado: paraphrase-multilingual-MiniLM-L12-v2 (384 dims, FP16 en CUDA).
- Cabeza neuronal entrenada por Max en PyTorch (Residual MLP con LayerNorm + Cosine Prototype OOD).
- Fusión de control musical en 1 intención semántica limpia (12 clases).
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

import re
import time
import unicodedata
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F

DIRECTORIO_BASE = Path.home() / "jarvis"
DIR_MODELOS_NN = DIRECTORIO_BASE / "modelos_nn"
RUTA_MODELO_INTENT = DIR_MODELOS_NN / "jarvis_intent_net.pt"

MODELO_HF_DEFECTO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

INTENCIONES_JARVIS = [
    "conversacion_general",   # 0: Preguntas abiertas, ingeniería, plática casual -> Gemini directo
    "musica_spotify",         # 1: Reproducir, pausar, siguiente, anterior, playlists, Spotify
    "vision_pantalla",        # 2: Ver pantalla, analizar código/error visible, leer ventana
    "modelo_3d",              # 3: Proyectar holograma o modelo 3D interactivo
    "dossier_investigacion",  # 4: Investigar a fondo, dossier técnico con ecuaciones y citas IEEE
    "classroom_memoria",      # 5: Tareas Classroom, Gmail, recordar algo, marcar entregado
    "abrir_apps_ventanas",    # 6: Abrir apps (Onshape, VS Code, Canva, LaTeX), mosaico, cerrar todo
    "grabacion_clips",        # 7: Clipear últimos 15 s, grabar pantalla, caja negra
    "hardware_energia",       # 8: Ahorro de batería, modo turbo, estado CPU/GPU/temp, brillo/teclado
    "modo_silencio",          # 9: Silencio para clases / no molestar / despertar del modo silencio
    "seguridad_red",          # 10: Vigilar laptop, intrusos, escanear red Wi-Fi, modo sigilo
    "apagar_sistema",         # 11: Apagar la laptop de forma segura (umbral estricto)
]


def normalizar_texto_intent(texto: str) -> str:
    t = str(texto or "").lower().strip()
    t = "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def limpiar_muletillas_wake(texto: str) -> str:
    """Conserva acentos y semántica real para el Transformer, quitando solo el vocativo 'jarvis'."""
    t = str(texto or "").strip()
    t = re.sub(r"\b(oye\s+|hey\s+)?(jarvis|yarvis|charvis|harvis|yarbis)\b[,:\s]*", " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+", " ", t).strip()
    return t if t else str(texto or "").strip()


class CodificadorSematicoEspanol:
    """Envuelve el Transformer multilingüe con Mean Pooling + normalización L2."""

    def __init__(self, nombre_modelo: str = MODELO_HF_DEFECTO, dispositivo: torch.device | None = None):
        from transformers import AutoModel, AutoTokenizer

        self.nombre_modelo = nombre_modelo
        self.dispositivo = dispositivo or torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(nombre_modelo)
        self.encoder = AutoModel.from_pretrained(nombre_modelo).to(self.dispositivo)
        self.encoder.eval()
        for p in self.encoder.parameters():
            p.requires_grad = False

    @torch.no_grad()
    def codificar(self, textos: list[str], batch_size: int = 32) -> torch.Tensor:
        salidas = []
        usa_amp = self.dispositivo.type == "cuda"
        for i in range(0, len(textos), batch_size):
            lote = [limpiar_muletillas_wake(x) for x in textos[i : i + batch_size]]
            toks = self.tokenizer(
                lote,
                padding=True,
                truncation=True,
                max_length=64,
                return_tensors="pt",
            ).to(self.dispositivo)
            with torch.amp.autocast("cuda", enabled=usa_amp):
                out = self.encoder(**toks)
                mask = toks["attention_mask"].unsqueeze(-1).float()
                sumado = (out.last_hidden_state.float() * mask).sum(dim=1)
                emb = sumado / mask.sum(dim=1).clamp(min=1e-6)
                emb = F.normalize(emb, p=2, dim=-1)
            salidas.append(emb.float())
        return torch.cat(salidas, dim=0)


class JarvisSemanticHead(nn.Module):
    """Cabeza clasificadora PyTorch sobre los embeddings L2 de 384 dimensiones."""

    def __init__(self, embed_dim: int = 384, hidden_dim: int = 128, num_clases: int = len(INTENCIONES_JARVIS)):
        super().__init__()
        self.entrada = nn.Sequential(
            nn.LayerNorm(embed_dim),
            nn.Dropout(0.25),
            nn.Linear(embed_dim, hidden_dim),
            nn.GELU(),
        )
        self.residual = nn.Sequential(
            nn.LayerNorm(hidden_dim),
            nn.Dropout(0.25),
            nn.Linear(hidden_dim, hidden_dim),
            nn.GELU(),
            nn.Linear(hidden_dim, hidden_dim),
        )
        self.salida = nn.Sequential(
            nn.LayerNorm(hidden_dim),
            nn.Linear(hidden_dim, num_clases),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.entrada(x)
        h = h + 0.5 * self.residual(h)
        return self.salida(h)


class _MotorInferenciaIntent:
    def __init__(self):
        self.codificador: CodificadorSematicoEspanol | None = None
        self.cabeza: JarvisSemanticHead | None = None
        self.prototipos: torch.Tensor | None = None
        self.train_embs: torch.Tensor | None = None
        self.train_labels: torch.Tensor | None = None
        self.clases = list(INTENCIONES_JARVIS)
        self.modelo_hf = MODELO_HF_DEFECTO
        self.dispositivo = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.mtime_cargado = 0.0
        self.val_acc = 0.0
        self._calentado = False

    def _cargar_si_necesario(self) -> bool:
        if not RUTA_MODELO_INTENT.exists():
            return False
        mtime = RUTA_MODELO_INTENT.stat().st_mtime
        if self.cabeza is not None and self.codificador is not None and mtime == self.mtime_cargado:
            return True
        try:
            ckpt = torch.load(RUTA_MODELO_INTENT, map_location=self.dispositivo, weights_only=True)
            if ckpt.get("arquitectura") != "JarvisIntentNet_v3_MiniLM_TL":
                return False
            nombre_hf = str(ckpt.get("modelo_hf", MODELO_HF_DEFECTO))
            if self.codificador is None or self.codificador.nombre_modelo != nombre_hf:
                self.codificador = CodificadorSematicoEspanol(nombre_hf, self.dispositivo)

            clases = list(ckpt.get("clases", INTENCIONES_JARVIS))
            cabeza = JarvisSemanticHead(
                embed_dim=int(ckpt.get("embed_dim", 384)),
                hidden_dim=int(ckpt.get("hidden_dim", 128)),
                num_clases=len(clases),
            ).to(self.dispositivo)
            cabeza.load_state_dict(ckpt["state_dict"])
            cabeza.eval()

            self.cabeza = cabeza
            self.prototipos = ckpt["prototipos"].to(self.dispositivo).float()
            self.train_embs = ckpt["train_embs"].to(self.dispositivo).float() if "train_embs" in ckpt else None
            self.train_labels = ckpt["train_labels"].to(self.dispositivo).long() if "train_labels" in ckpt else None
            self.clases = clases
            self.modelo_hf = nombre_hf
            self.mtime_cargado = mtime
            self.val_acc = float(ckpt.get("val_acc", 0.0))
            self._calentado = False
            return True
        except Exception as e:
            print(f"[Aviso IntentNet v3]: {e}")
            self.cabeza = None
            return False

    def calentar(self) -> None:
        if self._cargar_si_necesario() and not self._calentado:
            _ = self.predecir("hola jarvis")
            self._calentado = True

    def predecir(self, texto: str) -> dict | None:
        if not self._cargar_si_necesario():
            return None
        t0 = time.perf_counter()
        emb = self.codificador.codificar([texto])  # (1, 384)
        with torch.no_grad():
            logits = self.cabeza(emb)
            sims = torch.matmul(emb, self.prototipos.T)[0]  # similitud coseno con cada clase
            probs = torch.softmax(logits, dim=-1)[0].detach().cpu().tolist()

        orden = sorted(enumerate(probs), key=lambda kv: kv[1], reverse=True)
        top1_i, top1_p = orden[0]
        top2_p = orden[1][1] if len(orden) > 1 else 0.0
        clase_pred = self.clases[top1_i]
        sim_clase = float(sims[top1_i].item())
        sim_conv = float(sims[0].item())

        # Usar similitud promedio con los 3 ejemplos reales más cercanos (evita sesgo del centroide)
        if self.train_embs is not None and self.train_labels is not None:
            all_sims = torch.matmul(emb, self.train_embs.T)[0]
            mask_c = (self.train_labels == top1_i)
            mask_0 = (self.train_labels == 0)
            if mask_c.any():
                k_c = min(3, int(mask_c.sum().item()))
                sim_clase = float(all_sims[mask_c].topk(k=k_c).values.mean().item())
            if mask_0.any():
                k_0 = min(3, int(mask_0.sum().item()))
                sim_conv = float(all_sims[mask_0].topk(k=k_0).values.mean().item())

        # Salvaguarda semántica OOD: si la frase no se parece de verdad a ejemplos de la herramienta (<0.54)
        # o está más cerca de conversación general que de la herramienta, pasa directo a Gemini.
        ood_activado = False
        if clase_pred != "conversacion_general":
            if sim_clase < 0.54 or (sim_conv > sim_clase + 0.03 and top1_p < 0.96):
                clase_pred = "conversacion_general"
                top1_p = 0.90
                top2_p = 0.08
                ood_activado = True

        lat_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "intencion": clase_pred,
            "confianza": float(top1_p),
            "margen": float(top1_p - top2_p),
            "sim_coseno": round(sim_clase, 3),
            "ood_activado": ood_activado,
            "top3": [(self.clases[i], round(float(p), 4)) for i, p in orden[:3]],
            "dispositivo": str(self.dispositivo),
            "latencia_ms": round(lat_ms, 2),
        }


_MOTOR_INTENT = _MotorInferenciaIntent()


def calentar_gpu_intent() -> None:
    _MOTOR_INTENT.calentar()


def predecir_intencion_texto(texto: str) -> dict | None:
    return _MOTOR_INTENT.predecir(texto)


def info_intent_net() -> str:
    dev = "GPU CUDA (" + torch.cuda.get_device_name(0) + ")" if torch.cuda.is_available() else "CPU"
    if _MOTOR_INTENT._cargar_si_necesario():
        n_head = sum(p.numel() for p in _MOTOR_INTENT.cabeza.parameters())
        return f"PyTorch IntentNet v3 (MiniLM TL) ACTIVA en {dev} (Cabeza: {n_head:,} params | ValAcc: {_MOTOR_INTENT.val_acc*100:.1f}%)"
    return f"PyTorch IntentNet v3 lista en {dev} (ejecuta entrenar_intent_nn.py --entrenar)"


# === VETO ANTI-SECUESTRO SPOTIFY PARA UTILIDADES LOCALES ===
def _instalar_veto_spotify_utilidades() -> None:
    try:
        from jarvis_utilidades import es_consulta_utilidad_local
        from jarvis_coder import es_peticion_codigo
    except Exception:
        return

    def _aplicar_veto_resultado(texto: str, res):
        if not texto or not (es_consulta_utilidad_local(texto) or es_peticion_codigo(texto)):
            return res
        if isinstance(res, dict):
            cls_val = str(res.get("intencion") or res.get("clase") or "").lower()
            if cls_val == "musica_spotify":
                if "intencion" in res:
                    res["intencion"] = "conversacion_general"
                if "clase" in res:
                    res["clase"] = "conversacion_general"
                res["ood"] = True
                res["confianza"] = 0.92
            return res
        if isinstance(res, tuple) and len(res) >= 2 and str(res[0]).lower() == "musica_spotify":
            return ("conversacion_general", *res[1:])
        return res

    g = globals()
    for nombre, obj in list(g.items()):
        if isinstance(obj, type):
            for meth in ("predecir", "clasificar", "inferir"):
                fn = getattr(obj, meth, None)
                if callable(fn) and not getattr(fn, "_veto_util_wrapped", False):
                    def _mk_m(f_orig):
                        def _wrap(self, texto, *a, **kw):
                            return _aplicar_veto_resultado(str(texto), f_orig(self, texto, *a, **kw))
                        _wrap._veto_util_wrapped = True
                        return _wrap
                    setattr(obj, meth, _mk_m(fn))
        elif callable(obj) and any(k in nombre for k in ("predecir", "clasificar")) and "intencion" in nombre:
            if not getattr(obj, "_veto_util_wrapped", False):
                def _mk_f(f_orig):
                    def _wrap(texto, *a, **kw):
                        return _aplicar_veto_resultado(str(texto), f_orig(texto, *a, **kw))
                    _wrap._veto_util_wrapped = True
                    return _wrap
                g[nombre] = _mk_f(obj)


_instalar_veto_spotify_utilidades()
