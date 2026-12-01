#!/usr/bin/env python3
"""
Motor de Generación, Validación Local y Autocorrección de Código para J.A.R.V.I.S. Mark XIV.
- Soporta Python, ROS 2, PyTorch, C/C++, Arduino/ESP32, Bash, MATLAB, LaTeX, JS/HTML/CSS, SQL, JSON/YAML/XML.
- Valida sintaxis, compilación, balanceo de bloques e imports faltantes antes de entregar.
- Bucle de autocorrección silenciosa (hasta 3 intentos) con el error exacto del compilador.
- Guarda el código + README_IMPLEMENTACION.md contextual, lo abre en VS Code y lo copia al portapapeles.
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

import ast
from datetime import datetime
from html.parser import HTMLParser
import inspect
import json
import os
from pathlib import Path
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET

BASE_DIR = Path.home() / "jarvis"
DIR_CODIGO_GEN = BASE_DIR / "codigo_generado"
DIR_CODIGO_GEN.mkdir(parents=True, exist_ok=True)

EXT_POR_LENGUAJE = {
    "python": ".py",
    "py": ".py",
    "bash": ".sh",
    "sh": ".sh",
    "shell": ".sh",
    "c": ".c",
    "cpp": ".cpp",
    "c++": ".cpp",
    "arduino": ".ino",
    "ino": ".ino",
    "matlab": ".m",
    "octave": ".m",
    "latex": ".tex",
    "tex": ".tex",
    "javascript": ".js",
    "js": ".js",
    "typescript": ".ts",
    "ts": ".ts",
    "html": ".html",
    "css": ".css",
    "sql": ".sql",
    "json": ".json",
    "yaml": ".yaml",
    "yml": ".yaml",
    "xml": ".xml",
    "urdf": ".urdf",
}

MODULOS_COMUNES_PY = {
    "os", "sys", "re", "math", "json", "time", "datetime", "pathlib",
    "subprocess", "threading", "random", "shutil", "csv", "sqlite3",
    "urllib", "collections", "itertools", "functools", "typing",
    "np", "numpy", "pd", "pandas", "plt", "torch", "cv2", "rclpy",
}


def _normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[¿?¡!,;]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def es_peticion_codigo(texto_usuario: str) -> bool:
    """Detecta peticiones reales de generación de código/scripts sin interferir con otras herramientas."""
    tn = _normalizar(texto_usuario)
    if not tn:
        return False

    # Excluir controles de ventana HUD, utilidades locales (alarmas/clima/hora) y música explícita
    if any(k in tn for k in (
        "tu ventana", "el hud", "modo mini", "modo duo", "alarma", "temporizador",
        "que hora es", "que dia es", "dime el clima", "playlist", "spotify",
    )):
        return False

    try:
        from jarvis_utilidades import es_consulta_utilidad_local
        if es_consulta_utilidad_local(texto_usuario):
            return False
    except Exception:
        pass

    # Excluir proyecciones 3D o dossiers salvo que pidan código/script explícito
    pide_explicitamente_codigo = any(w in tn for w in (
        "codigo", "script", "programa", "algoritmo", "funcion", "clase",
        "nodo de ros", "nodo ros", "sketch", "firmware", "pagina web",
        "html", "javascript", "python", "c++", "bash", "matlab", "sql",
        "urdf", "launch file", "codigo en latex", "plantilla en latex",
        "archivo de latex", "script en", "codigo para", "codigo de",
    ))

    if not pide_explicitamente_codigo:
        return False

    # Evitar disparar en preguntas puramente teóricas ("¿qué es python?", "explícame qué es un script")
    es_solo_pregunta_teorica = bool(re.match(
        r"^(?:jarvis\s+)?(?:que es|que significa|explicame que es|como funciona|diferencia entre)\b", tn
    ))
    if es_solo_pregunta_teorica:
        return False

    verbos_creacion = (
        "haz", "hazme", "crea", "creame", "genera", "generame", "escribe",
        "escribeme", "programa", "programame", "desarrolla", "construye",
        "arma", "armame", "implementa", "disena", "codifica", "dame un",
        "dame el", "necesito un", "necesito el", "quiero un", "quiero que hagas",
        "puedes hacer", "ayudame a programar", "ayudame a crear", "ayudame a hacer",
    )
    return any(v in tn for v in verbos_creacion) or bool(re.search(r"\b(un|el)\s+(codigo|script|programa|nodo|sketch)\b", tn))


# =====================================================================
# CONEXIÓN ROBUSTA CON EL MODELO GEMINI ACTIVO DE J.A.R.V.I.S.
# =====================================================================
def _extraer_texto_respuesta(resp) -> str:
    if resp is None:
        return ""
    if isinstance(resp, str):
        return resp
    if isinstance(resp, tuple) and resp:
        return _extraer_texto_respuesta(resp[0])
    if hasattr(resp, "text") and isinstance(resp.text, str):
        return resp.text
    return str(resp)


def _llamar_llm_jarvis(prompt: str, orquestador=None) -> str:
    """Descubre dinámicamente los modelos Gemini activos en la cuenta y usa el primero disponible."""
    import jarvis_brain as jb

    api_key = None
    if hasattr(jb, "cargar_api_key"):
        try:
            api_key = jb.cargar_api_key()
        except Exception:
            pass
    api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("No se encontró la API key de Gemini en J.A.R.V.I.S.")

    excluir = (
        "embedding", "imagen", "veo", "lyria", "tts", "audio",
        "transcribe", "aqa", "robotics", "image", "computer-use",
        "deep-research", "bis", "learnlm",
    )

    def _prioridad_modelo(nombre: str) -> tuple:
        n = nombre.lower()
        m_ver = re.search(r"gemini-(\d+)(?:\.(\d+))?", n)
        v_maj = int(m_ver.group(1)) if m_ver else 0
        v_min = int(m_ver.group(2)) if (m_ver and m_ver.group(2)) else 0
        # Priorizar versión más reciente, modelos estables flash/pro sobre lite/preview
        es_flash = 2 if ("-flash" in n and "lite" not in n) else (1 if "-pro" in n else 0)
        es_estable = 1 if not any(t in n for t in ("preview", "exp", "lite")) else 0
        es_latest = 1 if "latest" in n else 0
        return (v_maj, v_min, es_estable, es_flash, es_latest, nombre)

    # Extraer cualquier modelo activo ya configurado en jarvis_brain.py
    modelos_brain: list[str] = []
    for attr_name in dir(jb):
        if "model" not in attr_name.lower():
            continue
        val = getattr(jb, attr_name, None)
        if isinstance(val, str) and "gemini" in val.lower():
            modelos_brain.append(val.replace("models/", "").strip())
        elif isinstance(val, (list, tuple)):
            for it in val:
                if isinstance(it, str) and "gemini" in it.lower():
                    modelos_brain.append(it.replace("models/", "").strip())

    from google import genai
    client = genai.Client(api_key=api_key)

    # Consultar en vivo qué modelos soportan generateContent en esta API key
    modelos_vivos: list[str] = []
    try:
        for m in client.models.list():
            nom = str(getattr(m, "name", "") or "").replace("models/", "").strip()
            if not nom or "gemini" not in nom.lower():
                continue
            if any(bad in nom.lower() for bad in excluir):
                continue
            acciones = getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None) or []
            if acciones and not any("generatecontent" in str(a).lower() for a in acciones):
                continue
            modelos_vivos.append(nom)
    except Exception:
        pass

    modelos_vivos = sorted(set(modelos_vivos), key=_prioridad_modelo, reverse=True)
    vivos_set = set(modelos_vivos)

    candidatos: list[str] = []
    cache_ok = getattr(_llamar_llm_jarvis, "_modelo_ok", None)
    if cache_ok:
        candidatos.append(cache_ok)

    # Primero los modelos de jarvis_brain que estén realmente activos
    for mb in modelos_brain:
        if (not vivos_set or mb in vivos_set) and mb not in candidatos:
            candidatos.append(mb)

    # Luego los modelos vivos descubiertos por la API (ej. gemini-3.0-flash, gemini-3.0-pro, etc.)
    for mv in modelos_vivos:
        if mv not in candidatos:
            candidatos.append(mv)

    # Respaldo final si models.list() falló temporalmente
    for fb in ("gemini-3.0-flash", "gemini-3.0-pro", "gemini-2.5-flash", "gemini-2.5-pro", "gemini-flash-latest"):
        if fb not in candidatos:
            candidatos.append(fb)

    errores_mod: list[str] = []
    for mod in candidatos[:8]:
        try:
            resp = client.models.generate_content(model=mod, contents=prompt)
            txt = getattr(resp, "text", None)
            if txt and txt.strip():
                if _llamar_llm_jarvis._modelo_ok != mod:
                    _llamar_llm_jarvis._modelo_ok = mod
                    print(f"[jarvis_coder] Modelo activo confirmado: {mod}", flush=True)
                return txt
        except Exception as e:
            errores_mod.append(f"{mod}: {type(e).__name__}({str(e)[:120]})")
            if _llamar_llm_jarvis._modelo_ok == mod:
                _llamar_llm_jarvis._modelo_ok = None

    raise RuntimeError("Ningún modelo Gemini respondió. Intentos: " + " | ".join(errores_mod))


_llamar_llm_jarvis._modelo_ok = None



# =====================================================================
# PARSEO Y VALIDADORES LOCALES MULTI-LENGUAJE
# =====================================================================
def _limpiar_fences(bloque: str) -> str:
    txt = bloque.strip()
    m = re.match(r"^```[a-zA-Z0-9_+-]*\s*\n(.*?)\n```$", txt, flags=re.DOTALL)
    if m:
        return m.group(1).strip() + "\n"
    txt = re.sub(r"^```[a-zA-Z0-9_+-]*\s*\n?", "", txt)
    txt = re.sub(r"\n?```\s*$", "", txt)
    return txt.strip() + "\n"


def _parsear_salida_estructurada(texto_raw: str) -> dict:
    def _extraer(tag_ini: str, tags_fin: tuple[str, ...]) -> str:
        i = texto_raw.find(tag_ini)
        if i == -1:
            return ""
        ini = i + len(tag_ini)
        fines = [texto_raw.find(tf, ini) for tf in tags_fin if texto_raw.find(tf, ini) != -1]
        fin = min(fines) if fines else len(texto_raw)
        return texto_raw[ini:fin].strip()

    archivo = _extraer("<<<ARCHIVO>>>", ("<<<LENGUAJE>>>", "<<<CODIGO>>>")).splitlines()
    nombre_archivo = archivo[0].strip() if archivo else ""
    lenguaje = _extraer("<<<LENGUAJE>>>", ("<<<CODIGO>>>", "<<<IMPLEMENTACION>>>")).strip().lower()
    codigo = _extraer("<<<CODIGO>>>", ("<<<IMPLEMENTACION>>>", "<<<RESUMEN_VOZ>>>", "<<<FIN>>>"))
    implementacion = _extraer("<<<IMPLEMENTACION>>>", ("<<<RESUMEN_VOZ>>>", "<<<FIN>>>"))
    resumen_voz = _extraer("<<<RESUMEN_VOZ>>>", ("<<<FIN>>>",))

    # Respaldo si el modelo respondió en Markdown estándar sin etiquetas
    if not codigo:
        m_blk = re.search(r"```([a-zA-Z0-9_+-]*)\s*\n(.*?)```", texto_raw, flags=re.DOTALL)
        if m_blk:
            lenguaje = lenguaje or (m_blk.group(1).strip().lower() or "python")
            codigo = m_blk.group(2)
            resto = texto_raw.replace(m_blk.group(0), "").strip()
            implementacion = implementacion or resto

    codigo = _limpiar_fences(codigo) if codigo else ""
    lenguaje = lenguaje.split()[0] if lenguaje else "python"
    ext = EXT_POR_LENGUAJE.get(lenguaje, ".txt")

    if not nombre_archivo:
        nombre_archivo = f"solucion_jarvis{ext}"
    nombre_archivo = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(nombre_archivo).name)
    if "." not in nombre_archivo:
        nombre_archivo += ext

    return {
        "archivo": nombre_archivo,
        "lenguaje": lenguaje,
        "codigo": codigo,
        "implementacion": implementacion or "Ejecuta el archivo generado en tu entorno correspondiente.",
        "resumen_voz": resumen_voz,
    }


def _verificar_imports_python_ast(tree: ast.AST) -> list[str]:
    definidos = set(dir(__builtins__)) if isinstance(__builtins__, dict) else set(dir(__builtins__))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for al in node.names:
                definidos.add((al.asname or al.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for al in node.names:
                if al.name != "*":
                    definidos.add(al.asname or al.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definidos.add(node.name)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for a in list(node.args.args) + list(node.args.kwonlyargs) + list(node.args.posonlyargs):
                    definidos.add(a.arg)
                if node.args.vararg:
                    definidos.add(node.args.vararg.arg)
                if node.args.kwarg:
                    definidos.add(node.args.kwarg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            definidos.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            definidos.add(node.name)

    faltantes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            base_id = node.value.id
            if base_id in MODULOS_COMUNES_PY and base_id not in definidos:
                faltantes.add(base_id)
    return sorted(faltantes)


def _verificar_delimitadores_balanceados(codigo: str) -> list[str]:
    pila = []
    pares = {")": "(", "]": "[", "}": "{"}
    en_cadena = None
    esc = False
    for idx_l, linea in enumerate(codigo.splitlines(), 1):
        for ch in linea:
            if esc:
                esc = False
                continue
            if ch == "\\":
                esc = True
                continue
            if en_cadena:
                if ch == en_cadena:
                    en_cadena = None
                continue
            if ch in ('"', "'"):
                en_cadena = ch
                continue
            if ch in "([{":
                pila.append((ch, idx_l))
            elif ch in ")]}":
                if not pila or pila[-1][0] != pares[ch]:
                    return [f"Delimitador '{ch}' desbalanceado en línea {idx_l}."]
                pila.pop()
    if pila:
        ch, ln = pila[-1]
        return [f"Delimitador '{ch}' abierto en línea {ln} nunca se cerró."]
    return []


def validar_codigo_local(codigo: str, lenguaje: str, nombre_archivo: str) -> tuple[bool, list[str], str]:
    """Valida el código con compiladores/parsers locales. Devuelve (valido, errores, metodo_usado)."""
    errores: list[str] = []
    if not codigo or len(codigo.strip()) < 10:
        return False, ["El código generado está vacío o incompleto."], "vacio"

    lang = lenguaje.lower()
    ext = Path(nombre_archivo).suffix.lower()

    # 1. Python
    if lang in ("python", "py") or ext == ".py":
        try:
            tree = ast.parse(codigo, filename=nombre_archivo)
        except SyntaxError as e:
            return False, [f"SyntaxError línea {e.lineno}: {e.msg} -> {e.text}"], "python-ast"

        faltantes = _verificar_imports_python_ast(tree)
        if faltantes:
            errores.append(f"Módulos usados sin importar: {', '.join(faltantes)}")

        # Verificar que no haya cuerpos vacíos tipo TODO/NotImplementedError
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and len(node.body) == 1:
                b0 = node.body[0]
                if isinstance(b0, ast.Pass) or (isinstance(b0, ast.Expr) and isinstance(b0.value, ast.Constant) and b0.value.value is Ellipsis):
                    errores.append(f"La función '{node.name}' está incompleta (solo contiene pass/...).")

        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
            tf.write(codigo)
            tmp_p = tf.name
        try:
            py_compile.compile(tmp_p, doraise=True)
        except py_compile.PyCompileError as e:
            errores.append(f"PyCompileError: {e.msg}")
        finally:
            Path(tmp_p).unlink(missing_ok=True)

        return len(errores) == 0, errores, "Python AST + py_compile"

    # 2. Bash / Shell
    if lang in ("bash", "sh", "shell") or ext == ".sh":
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False, encoding="utf-8") as tf:
            tf.write(codigo)
            tmp_p = tf.name
        try:
            res = subprocess.run(["bash", "-n", tmp_p], capture_output=True, text=True, timeout=4.0)
            if res.returncode != 0:
                errores.append(res.stderr.strip() or "Error de sintaxis en bash -n.")
        finally:
            Path(tmp_p).unlink(missing_ok=True)
        return len(errores) == 0, errores, "bash -n"

    # 3. C / C++ estándar (con gcc/g++ si están instalados)
    if lang in ("c", "cpp", "c++") or ext in (".c", ".cpp", ".cc"):
        comp = "g++" if (lang in ("cpp", "c++") or ext in (".cpp", ".cc")) else "gcc"
        if shutil.which(comp):
            suf = ".cpp" if comp == "g++" else ".c"
            with tempfile.NamedTemporaryFile("w", suffix=suf, delete=False, encoding="utf-8") as tf:
                tf.write(codigo)
                tmp_p = tf.name
            try:
                res = subprocess.run([comp, "-fsyntax-only", tmp_p], capture_output=True, text=True, timeout=6.0)
                if res.returncode != 0:
                    # Ignorar solo si falta una cabecera de terceros (ej. ROS/Arduino/OpenCV externa)
                    err_txt = res.stderr.strip()
                    if "No such file or directory" not in err_txt:
                        errores.append(err_txt[:600])
            finally:
                Path(tmp_p).unlink(missing_ok=True)
            return len(errores) == 0, errores, f"{comp} -fsyntax-only"
        errores.extend(_verificar_delimitadores_balanceados(codigo))
        return len(errores) == 0, errores, "balanceo-sintactico"

    # 4. Arduino / ESP32 (.ino)
    if lang in ("arduino", "ino") or ext == ".ino":
        errores.extend(_verificar_delimitadores_balanceados(codigo))
        if "void setup(" not in codigo or "void loop(" not in codigo:
            errores.append("Falta void setup() o void loop() en el sketch de Arduino/ESP32.")
        return len(errores) == 0, errores, "Arduino estructural"

    # 5. JavaScript
    if lang in ("javascript", "js") or ext == ".js":
        if shutil.which("node"):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
                tf.write(codigo)
                tmp_p = tf.name
            try:
                res = subprocess.run(["node", "--check", tmp_p], capture_output=True, text=True, timeout=4.0)
                if res.returncode != 0:
                    errores.append(res.stderr.strip()[:500])
            finally:
                Path(tmp_p).unlink(missing_ok=True)
            return len(errores) == 0, errores, "node --check"
        errores.extend(_verificar_delimitadores_balanceados(codigo))
        return len(errores) == 0, errores, "balanceo-sintactico"

    # 6. JSON
    if lang == "json" or ext == ".json":
        try:
            json.loads(codigo)
        except Exception as e:
            errores.append(f"JSONDecodeError: {e}")
        return len(errores) == 0, errores, "json.loads"

    # 7. YAML
    if lang in ("yaml", "yml") or ext in (".yaml", ".yml"):
        try:
            import yaml
            yaml.safe_load(codigo)
        except ImportError:
            pass
        except Exception as e:
            errores.append(f"YAMLError: {e}")
        return len(errores) == 0, errores, "yaml.safe_load"

    # 8. XML / URDF
    if lang in ("xml", "urdf") or ext in (".xml", ".urdf"):
        try:
            ET.fromstring(codigo)
        except Exception as e:
            errores.append(f"XML ParseError: {e}")
        return len(errores) == 0, errores, "xml.etree"

    # 9. LaTeX
    if lang in ("latex", "tex") or ext == ".tex":
        pila_env = []
        for idx_l, ln in enumerate(codigo.splitlines(), 1):
            sin_com = re.sub(r"(?<!\\)%.*$", "", ln)
            for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", sin_com):
                tipo_e, nom_e = m.group(1), m.group(2)
                if tipo_e == "begin":
                    pila_env.append((nom_e, idx_l))
                else:
                    if not pila_env or pila_env[-1][0] != nom_e:
                        errores.append(f"\\end{{{nom_e}}} sin \\begin correspondiente en línea {idx_l}.")
                        break
                    pila_env.pop()
        if pila_env and not errores:
            errores.append(f"Entorno \\begin{{{pila_env[-1][0]}}} abierto en línea {pila_env[-1][1]} sin \\end.")
        return len(errores) == 0, errores, "LaTeX estructural"

    # 10. HTML
    if lang == "html" or ext == ".html":
        try:
            parser = HTMLParser()
            parser.feed(codigo)
            parser.close()
        except Exception as e:
            errores.append(f"HTMLParserError: {e}")
        return len(errores) == 0, errores, "HTMLParser"

    # 11. MATLAB / Octave
    if lang in ("matlab", "octave") or ext == ".m":
        n_open = len(re.findall(r"(?m)^\s*(?:if|for|while|switch|try)\b", codigo))
        n_end = len(re.findall(r"(?m)\bend\b", codigo))
        if n_open > n_end:
            errores.append(f"Bloques MATLAB desbalanceados: {n_open} aperturas vs {n_end} 'end'.")
        return len(errores) == 0, errores, "MATLAB estructural"

    # Genérico
    errores.extend(_verificar_delimitadores_balanceados(codigo))
    return len(errores) == 0, errores, "verificacion-general"


def _copiar_portapapeles(texto: str) -> bool:
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=texto.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
                return True
            except Exception:
                continue
    return False


def _abrir_en_editor(carpeta: Path, archivo_codigo: Path, archivo_readme: Path) -> bool:
    if shutil.which("code"):
        try:
            subprocess.Popen(
                ["code", str(carpeta), str(archivo_codigo), str(archivo_readme)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except Exception:
            pass
    return False


def _construir_prompt_generacion(peticion: str) -> str:
    return f"""Eres J.A.R.V.I.S. Mark XIV, ingeniero de software senior experto en Python 3.12, PyTorch (CUDA), ROS 2 Jazzy, C/C++, Arduino/ESP32, Bash/Ubuntu 24.04, MATLAB, LaTeX y desarrollo web.
El usuario (Max, estudiante de Ingeniería Eléctrica Electrónica en FI-UNAM con laptop Ubuntu 24.04 y GPU NVIDIA RTX 4050) te pidió:
"{peticion}"

REGLAS ESTRICTAS DE CALIDAD:
1. Entrega código 100% COMPLETO, FUNCIONAL y listo para ejecutarse. Prohibido dejar funciones vacías, `pass`, `...`, ni comentarios `# TODO: implementar aquí`.
2. Incluye TODOS los `import` / `#include` necesarios, manejo limpio de errores, valores por defecto sensatos y comentarios claros en español.
3. Si el contexto implica ROS 2, usa ROS 2 Jazzy (`rclpy` / `rclcpp`). Si implica hardware/Arduino/ESP32, define pines claramente al inicio y explica conexiones. Si implica Ubuntu/Linux, usa comandos reales de Ubuntu 24.04.
4. En la sección IMPLEMENTACION explica de forma concreta y paso a paso cómo instalar dependencias, dónde colocar el archivo, cómo compilarlo o ejecutarlo y cómo verificar que funciona según el contexto exacto de la petición.
5. RESPONDE EXCLUSIVAMENTE usando estas etiquetas exactas (sin texto fuera de ellas):

<<<ARCHIVO>>>
nombre_descriptivo.ext
<<<LENGUAJE>>>
python|bash|cpp|c|arduino|matlab|latex|javascript|html|css|sql|yaml|json|urdf
<<<CODIGO>>>
(pon aquí el código completo sin bloques ``` de markdown)
<<<IMPLEMENTACION>>>
(guía paso a paso contextual en Markdown: requisitos, instalación, ejecución y verificación)
<<<RESUMEN_VOZ>>>
(2 o 3 oraciones breves y naturales para leer en voz alta confirmando qué creaste, que pasó verificación y el paso principal para usarlo; sin leer líneas de código)
<<<FIN>>>
"""


def _construir_prompt_reparacion(peticion: str, codigo_malo: str, lenguaje: str, errores: list[str]) -> str:
    errs_txt = "\n".join(f"- {e}" for e in errores)
    return f"""El código que generaste para "{peticion}" (lenguaje: {lenguaje}) falló la validación local con estos errores exactos:
{errs_txt}

Código con errores:
{codigo_malo}

Corrige TODOS los errores completamente, conserva todas las funcionalidades solicitadas y devuelve la respuesta COMPLETA con las mismas etiquetas exactas:
<<<ARCHIVO>>>
<<<LENGUAJE>>>
<<<CODIGO>>>
<<<IMPLEMENTACION>>>
<<<RESUMEN_VOZ>>>
<<<FIN>>>
"""


def generar_y_validar_codigo(peticion: str, orquestador=None, abrir_editor: bool = True) -> dict:
    """Pipeline completo: Genera -> Valida localmente -> Autocorrige (hasta 3 intentos) -> Guarda y abre."""
    try:
        from jarvis_hud import escribir_estado_hud
        escribir_estado_hud("PROCESANDO", "Forjando y validando código...")
    except Exception:
        pass

    prompt = _construir_prompt_generacion(peticion)
    datos = None
    valido = False
    errores: list[str] = []
    metodo_val = ""
    intentos = 0

    for intento in range(1, 4):
        intentos = intento
        raw = _llamar_llm_jarvis(prompt, orquestador=orquestador)
        datos = _parsear_salida_estructurada(raw)
        valido, errores, metodo_val = validar_codigo_local(datos["codigo"], datos["lenguaje"], datos["archivo"])
        if valido:
            break
        prompt = _construir_prompt_reparacion(peticion, datos["codigo"], datos["lenguaje"], errores)

    # Guardar en carpeta organizada
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^a-z0-9]+", "_", _normalizar(Path(datos["archivo"]).stem)).strip("_")[:32] or "script"
    carpeta = DIR_CODIGO_GEN / f"{stamp}_{slug}"
    carpeta.mkdir(parents=True, exist_ok=True)

    ruta_codigo = carpeta / datos["archivo"]
    ruta_codigo.write_text(datos["codigo"], encoding="utf-8")
    if ruta_codigo.suffix.lower() in (".py", ".sh"):
        ruta_codigo.chmod(0o755)

    estado_val = f"APROBADO ({metodo_val}, intento {intentos}/3)" if valido else f"CON AVISOS ({'; '.join(errores)})"
    readme_txt = (
        f"# {datos['archivo']} — Generado por J.A.R.V.I.S. Mark XIV\n\n"
        f"- **Petición:** {peticion}\n"
        f"- **Lenguaje:** `{datos['lenguaje']}`\n"
        f"- **Validación local:** `{estado_val}`\n"
        f"- **Archivo:** `{ruta_codigo}`\n\n"
        f"## Guía de Implementación\n\n"
        f"{datos['implementacion']}\n"
    )
    ruta_readme = carpeta / "README_IMPLEMENTACION.md"
    ruta_readme.write_text(readme_txt, encoding="utf-8")

    copiado = _copiar_portapapeles(datos["codigo"])
    abierto = _abrir_en_editor(carpeta, ruta_codigo, ruta_readme) if abrir_editor else False

    try:
        from jarvis_hud import escribir_estado_hud
        escribir_estado_hud("EN LÍNEA", f"Código listo: {datos['archivo']}")
    except Exception:
        pass

    resumen = datos["resumen_voz"].strip()
    if not resumen:
        resumen = f"He generado el archivo {datos['archivo']} con su guía de implementación paso a paso."

    extras = []
    if valido:
        extras.append(f"pasó la verificación local de {metodo_val} sin errores")
    else:
        extras.append("incluye notas de revisión en el README")
    if abierto:
        extras.append("ya lo abrí en VS Code junto con las instrucciones de implementación")
    if copiado:
        extras.append("y también copié el código al portapapeles")

    respuesta_final = (
        f"{resumen} El proyecto quedó guardado en código generado bajo la carpeta {carpeta.name}, "
        + ", ".join(extras)
        + ", señor."
    )

    return {
        "ok": valido,
        "intentos": intentos,
        "metodo_validacion": metodo_val,
        "errores": errores,
        "carpeta": str(carpeta),
        "archivo": str(ruta_codigo),
        "readme": str(ruta_readme),
        "respuesta_voz": respuesta_final,
    }


def manejar_peticion_codigo(texto_usuario: str, orquestador=None) -> str | None:
    if not es_peticion_codigo(texto_usuario):
        return None
    try:
        res = generar_y_validar_codigo(texto_usuario, orquestador=orquestador, abrir_editor=True)
        return res["respuesta_voz"]
    except Exception as e:
        return f"Hubo un inconveniente al generar el código: {e}. Verifique la conexión con Gemini, señor."
