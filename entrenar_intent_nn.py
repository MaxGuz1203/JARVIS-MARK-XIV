#!/usr/bin/env python3
"""
J.A.R.V.I.S. - Fase 2 (v3): Entrenador de Transfer Learning en PyTorch (MiniLM + Cabeza Residual)
Uso:
  python entrenar_intent_nn.py --entrenar
  python entrenar_intent_nn.py --probar
  python entrenar_intent_nn.py --agregar <intencion> "<frase>"
Autor: Luis Maximiliano Guzmán Ortiz (Max)
"""

import json
import random
import sys
import time
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, TensorDataset

DIRECTORIO_BASE = Path.home() / "jarvis"
if str(DIRECTORIO_BASE) not in sys.path:
    sys.path.insert(0, str(DIRECTORIO_BASE))

from jarvis_intent_net import (
    CodificadorSematicoEspanol,
    DIR_MODELOS_NN,
    INTENCIONES_JARVIS,
    JarvisSemanticHead,
    MODELO_HF_DEFECTO,
    RUTA_MODELO_INTENT,
    normalizar_texto_intent,
    predecir_intencion_texto,
)

RUTA_DATASET_INTENT = DIRECTORIO_BASE / "dataset_nn" / "intenciones_jarvis.json"

DATASET_BASE_V3: dict[str, list[str]] = {
    "conversacion_general": [
        "hola jarvis como estas hoy",
        "buenos dias que tal va todo",
        "explicame que es la ley de faraday",
        "cual es la diferencia entre un motor sincrono y uno de induccion",
        "ayudame a entender como funciona un controlador pid",
        "que opinas de mi idea para el proyecto del rover",
        "cuentame un chiste de ingenieros",
        "como se calcula el deslizamiento de un motor trifasico",
        "dame un consejo para organizar mi tarde de estudio",
        "por que el cielo se ve azul",
        "que hora es ahorita",
        "como resolver una integral por partes",
        "que significa factor de potencia en circuitos de corriente alterna",
        "estoy cansado de programar hoy que recomiendas",
        "traduceme esta frase al ingles",
        "quien fue nikola tesla y que invento",
        "dime tres datos curiosos sobre marte",
        "resumeme el teorema de thevenin facil",
        "que es una red neuronal convolucional",
        "como puedo mejorar mi promedio en la facultad",
        "estamos probando si me entiendes bien",
        "que dia es hoy y que clima hace",
        "dame ideas para un nombre de proyecto de robotica",
        "gracias por tu ayuda de hace rato",
        "que es la energia cinetica y potencial en fisica",
        "cuanto cuesta una pantalla oled para laptop",
        "quien invento la musica rock en los cincuenta",
        "que tal estuvo tu dia hoy amigo",
        "tengo mucha hambre que me recomiendas cenar",
        "me duele la cabeza de tanto estudiar calculo",
        "como funciona un router wifi por dentro",
        "por que el rover perseverance usa energia nuclear",
        "cual es la velocidad de la luz en el vacio",
        "dime una frase motivadora para seguir trabajando",
        "que pelicula de ciencia ficcion me recomiendas ver",
        "en que año se fundo la unam en mexico",
        "como se dice buenas noches en japones",
        "cuanto es la raiz cuadrada de doscientos cincuenta y seis",
        "no manches que calor hace hoy en coyoacan",
        "estoy platicando nada mas contigo un rato",
        "explicalo con peras y manzanas por favor",
        "que diferencia hay entre corriente directa y alterna",
        "como funciona el efecto lombard en la voz humana",
        "cual es el mejor lenguaje para aprender robotica",
        "que opinas de la inteligencia artificial moderna",
        "cuantos planetas tiene el sistema solar",
        "dime un dato random de astronomia",
        "ayudame a redactar un mensaje bonito y corto",
        "pon una alarma a las siete de la manana",
        "ponme una alarma a las seis y media",
        "pon un temporizador de diez minutos",
        "dime el clima de hoy en ciudad de mexico",
        "como esta el clima afuera va a llover",
        "dime que hora es exactamente",
        "que dia de la semana es hoy",
        "que fecha es hoy domingo",
        "cancela la alarma que puse hace rato",
        "tirate un goya de la unam ahora mismo",
        "me cague de risa con lo que paso hoy",
        "me voy a morir de sueño en la clase",
        "no te pases de lanza estuvo buenisimo",
        "que onda carnal como andamos hoy",
        "echate una porra universitaria para animar",
        "me siento super estresado por el examen",
        "cuentame algo random para pasar el rato",
    ],
    "musica_spotify": [
        "pon musica en spotify",
        "reproduce algo bueno para trabajar",
        "pon mi playlist rework ahora",
        "quiero escuchar should i stay or should i go",
        "ponme whos lovin you de los jackson",
        "reanuda la musica por favor",
        "continua reproduciendo spotify",
        "dale play a la musica",
        "pon algo de rock para programar",
        "reproduce la cancion de back in black",
        "ponme musica de fondo para estudiar",
        "vuelve a poner la musica",
        "inicia mi lista de spotify",
        "pon la rola de iron man",
        "suena la playlist rework",
        "activa la musica otra vez",
        "reproduce musica aleatoria",
        "ponme algo chido en spotify",
        "sigue con la musica",
        "pausa la musica",
        "ponle pausa a spotify",
        "deten la musica un momento",
        "para la musica por favor",
        "quita la musica ya",
        "silencia spotify",
        "cambia la cancion",
        "cambia de cancion por otra",
        "pon la siguiente cancion",
        "saltate esta cancion",
        "salta esta rola no me gusta",
        "adelanta a la siguiente pista",
        "pon otra rola diferente",
        "regresa a la cancion anterior",
        "pon la cancion pasada otra vez",
        "vuelve a la pista de atras",
        "cierra spotify completamente",
        "calla la musica tantito",
        "pasale a la que sigue",
        "quita esa rola y pon otra",
        "siguiente pista en spotify",
    ],
    "vision_pantalla": [
        "dime que se muestra en mi pantalla",
        "que ves en mi pantalla ahora mismo",
        "analiza este codigo que tengo abierto",
        "echale un ojo a este error que me salio",
        "mira mi pantalla y dime que falla",
        "revisa lo que estoy programando aqui",
        "lee lo que dice esta ventana",
        "puedes ver que programa tengo abierto",
        "observa mi escritorio y ayudame con esto",
        "fijate en esta ecuacion que esta en pantalla",
        "que error marca la terminal ahorita",
        "ayudame a depurar lo que aparece aqui",
        "describe lo que ves en el monitor",
        "checa mi pantalla por favor",
        "mira este circuito que estoy diseñando",
        "ves algun bug en este codigo",
        "examina la grafica que esta abierta",
        "que dice el texto de mi pantalla",
        "analiza la imagen que tengo enfrente",
        "observa el error que sale en la consola",
        "checa este codigo en mi monitor y dime que esta mal",
        "lee mi pantalla y explicame el fallo",
        "mira lo que esta pasando en mi pantalla",
        "puedes leer el error de codigo que tengo aqui",
        "revisa el diagrama que se ve en pantalla",
        "que hay actualmente en mi monitor",
        "analiza lo que aparece en la terminal",
        "mira la pantalla y revisa si hay un error",
    ],
    "modelo_3d": [
        "proyecta un modelo 3d del motor de induccion",
        "muestrame en 3d un motor jaula de ardilla",
        "abre el holograma de un transformador trifasico",
        "quiero ver un rover en tres dimensiones",
        "genera un modelo tridimensional de un solenoide",
        "muestrame por dentro en 3d como es un generador electrico",
        "proyecta un holograma del brazo robotico",
        "arma una visualizacion 3d de un reactor",
        "crea un modelo 3d de un engrane planetario",
        "enseñame en 3d un circuito magnetico",
        "despliega la maqueta 3d del satelite",
        "quiero rotar y explotar las piezas 3d de un motor",
        "proyecta una figura tridimensional de un dron",
        "abre el proyector holografico con un alternador",
        "muestra un modelo en 3d de una turbina",
        "visualiza en tercera dimension un rotor",
        "hazme un holograma de un transformador",
        "pon el modelo 3d del rover lunar",
        "quiero inspeccionar en 3d un estator",
        "dibuja en 3d un electroiman",
        "lanza el proyector 3d de un motor electrico",
        "holograma interactivo de un piston",
        "proyecta en 3d una bobina de tesla",
        "quiero ver la vista explosiva 3d de un motor",
        "abre un modelo 3d del brazo mecanico",
        "muestra el holograma tridimensional de un cohete",
        "modela en 3d un condensador cilindrico",
        "proyector 3d de un motor sincrono",
    ],
    "dossier_investigacion": [
        "investiga a fondo sobre motores brushless",
        "armame un reporte tecnico completo sobre transformadores",
        "hazme un dossier cientifico de electronica de potencia",
        "genera unos apuntes formales con ecuaciones sobre maxwell",
        "investiga a profundidad mapas de costos en ros 2",
        "prepara un documento tecnico con referencias ieee sobre inversores",
        "compila un dossier de investigacion de control vectorial foc",
        "necesito un estudio completo con formulas de filtros kalman",
        "haz una investigacion detallada sobre celdas de combustible",
        "crea un reporte universitario sobre maquinas electricas rotatorias",
        "busca articulos cientificos y hazme un dossier de lidar",
        "desarrolla un documento de estudio con ejercicios de circuitos rlc",
        "investiga bien el tema de modulacion pwm sinusoidal",
        "arma un informe cientifico sobre navegacion autonoma de rovers",
        "quiero un dossier con bibliografia real sobre semiconductores sic",
        "haz un apunte tecnico con ecuaciones de analisis de fourier",
        "genera una guia tecnica profunda de microcontroladores fpga",
        "prepara un dossier academico sobre sistemas trifasicos",
        "investiga a fondo la teoria de control clasico",
        "creame un documento formal sobre rectificadores controlados",
        "compila un reporte de investigacion con citas sobre baterias lipo",
        "investiga a detalle el funcionamiento de sensores ultrasonicos",
        "genera un dossier completo con formulas de electromagnetismo",
        "armame un informe tecnico con bibliografia ieee de pid",
        "haz una investigacion formal de convertidores buck boost",
        "documento cientifico a fondo sobre cinematica inversa",
        "prepara apuntes universitarios con ecuaciones de maquinas sincronas",
        "investiga a profundidad redes neuronales convolucionales",
    ],
    "classroom_memoria": [
        "revisa mis pendientes de classroom",
        "que tareas tengo por entregar esta semana",
        "sincroniza mi classroom ahora mismo",
        "actualiza mis asignaciones de classroom",
        "revisa mis correos importantes de gmail",
        "tengo algun correo nuevo de mis profesores",
        "ya entregue la practica de maquinas electricas",
        "marca como completada la tarea de electricidad y magnetismo",
        "ya termine el pendiente de etiquetar en labelme",
        "recuerda que el viernes tengo examen parcial",
        "guarda en tu memoria que mi reunion es a las cuatro",
        "que proyectos vigentes tengo en mi memoria",
        "dime mi agenda y tareas pendientes de classroom",
        "borra de mis pendientes la tarea que ya subi",
        "que me falta entregar en classroom",
        "checa si llego algun aviso en gmail",
        "anota en mi memoria este recordatorio importante",
        "que recuerdas sobre mis pendientes del laboratorio",
        "marca como hecho el reporte de servicio social",
        "dime que entregas de tareas se vencen pronto",
        "sincroniza mis correos de gmail y classroom",
        "ya subi mi tarea de maquinas quitala de pendientes",
        "acuerdate que mañana tengo junta de unam space",
        "revisa mi bandeja de gmail por favor",
        "cuales son mis tareas pendientes de la facultad",
        "guarda este pendiente en mi agenda",
        "ya complete la asignacion de laboratorio",
        "checa mis entregas pendientes en classroom",
    ],
    "abrir_apps_ventanas": [
        "abre onshape en el navegador",
        "abre canva y latex en mi estacion de trabajo",
        "lanza visual studio code por favor",
        "abre la terminal y chrome",
        "acomoda todas mis ventanas en mosaico",
        "divide la pantalla con mis aplicaciones",
        "pon esta ventana en pantalla completa",
        "maximiza todas las ventanas abiertas",
        "limpia el escritorio pizarra limpia",
        "cierra todas las ventanas abiertas",
        "cierra todo lo que tengo abierto",
        "fija esta ventana siempre encima",
        "abre whatsapp y gemini",
        "inicia el editor de codigo vs code",
        "organiza mi espacio de trabajo en cuadrantes",
        "ejecuta protocolo de estudio en el escritorio",
        "abre el navegador de internet",
        "quita todas las ventanas del escritorio",
        "ponme mis herramientas de ingenieria abiertas",
        "lanza el programa de diseño cad",
        "abrir onshape y visual studio code",
        "acomoda las ventanas en cuatro cuadrantes",
        "cierra las aplicaciones abiertas ahorita",
        "abre google chrome por favor",
        "maximiza la ventana activa",
        "ordena mis ventanas en mosaico simetrico",
        "abre overleaf y canva en chrome",
        "limpia todas las ventanas con pizarra limpia",
    ],
    "grabacion_clips": [
        "clipea esto ahora mismo",
        "saca un clip de los ultimos quince segundos",
        "guarda lo que acaba de pasar en video",
        "graba mi pantalla por favor",
        "inicia la grabacion de pantalla",
        "deten la grabacion de video",
        "para de grabar la pantalla",
        "guarda una caja negra del sistema",
        "captura un videoclip de lo que estoy haciendo",
        "hazme un clip rapido de la pantalla",
        "empieza a grabar un video del escritorio",
        "termina de grabar el clip",
        "salva los ultimos segundos en un video",
        "activa la caja negra ahora",
        "graba esta demostracion en pantalla",
        "corta la grabacion de video",
        "guarda este momento en clip",
        "saca una grabacion corta de esto",
        "registra un clip de lo que se ve",
        "deten el video que estas grabando",
        "clipea los ultimos segundos por favor",
        "comienza a grabar la pantalla en video",
        "frena la grabacion de pantalla",
        "guarda un videoclip de esto",
        "graba un clip rapido del escritorio",
        "activa grabacion de caja negra",
        "para el video que estas grabando",
        "saca un videoclip de los ultimos 15 segundos",
    ],
    "hardware_energia": [
        "activa el modo ahorro de bateria",
        "se me esta acabando la pila ahorra bateria",
        "pon la laptop en modo turbo maximo rendimiento",
        "dime el estado del sistema y temperatura",
        "cuanta bateria y memoria ram me quedan",
        "como anda el uso de cpu y gpu ahorita",
        "sube el brillo de la pantalla",
        "baja el brillo que me lastima los ojos",
        "apaga la luz del teclado",
        "prende la iluminacion del teclado",
        "cambia el perfil de los ventiladores",
        "cuantos grados tiene mi tarjeta grafica",
        "pon el modo balanceado de energia",
        "revisa el consumo de recursos de mi laptop",
        "baja la intensidad de las luces del teclado",
        "dime la telemetria completa del equipo",
        "haz que la bateria dure mas tiempo",
        "sube el brillo al maximo",
        "checa si se esta calentando la computadora",
        "pon energia en ahorro para que aguante la pila",
        "se me muere la pila activa ahorro",
        "cuanta carga de bateria tiene la laptop",
        "temperatura de la cpu y la rtx ahorita",
        "apaga los leds rgb del teclado",
        "enciende el brillo del teclado",
        "cambia a modo ahorro de energia",
        "modo rendimiento turbo en los ventiladores",
        "dime porcentaje de cpu ram y bateria",
    ],
    "modo_silencio": [
        "activa el modo silencio",
        "no me molestes voy a entrar a clase",
        "silenciate estoy en clase de suma",
        "guarda silencio hasta que te vuelva a hablar",
        "pon modo no molestar por favor",
        "callate un rato que estoy en reunion",
        "despierta del modo silencio",
        "vuelve en linea ya termine la clase",
        "sal del modo silencio jarvis",
        "reactivate ya puedes hablar normal",
        "voy a dar asesoria no hables nada",
        "pausa tus comentarios autonomos por ahora",
        "silencio total durante la junta",
        "ya acabe mi clase vuelve a activarte",
        "modo silencio activado",
        "no interrumpas en un buen rato",
        "puedes volver a hablar ya sali de clase",
        "apaga las respuestas espontaneas",
        "desactiva el modo silencio",
        "estoy en examen quedate callado",
        "pon silencio porque voy a dar clase",
        "no digas nada hasta que te avise",
        "ya termine de dar clase despierta",
        "quita el modo no molestar",
        "entra en modo silencio por favor",
        "silencia tus alertas estoy en junta",
        "reactivate jarvis ya acabo la reunion",
        "quedate en silencio un buen rato",
    ],
    "seguridad_red": [
        "vigila mi laptop por intrusos",
        "activa el centinela anti intrusos",
        "quien esta conectado en mi red wifi",
        "escanea los dispositivos de mi red local",
        "activa el modo sigilo ahora",
        "revisa si hay intrusos cerca de la camara",
        "protege mi estacion mientras me paro",
        "checa que equipos estan en el wifi",
        "pon vigilancia con la camara web",
        "muestrame las ips conectadas a mi router",
        "asegura la laptop en modo sigilo",
        "detecta si alguien toca mi computadora",
        "haz un escaneo de seguridad de red",
        "cuantos dispositivos hay en mi internet",
        "activa alerta de intrusos",
        "revisa la seguridad de mi conexion wifi",
        "vigila el cuarto con la camara",
        "alguien desconocido esta en mi wifi",
        "inicia protocolo de vigilancia",
        "verifica los aparatos en mi red",
        "escanea quien se colgo de mi wifi",
        "cuida mi laptop por si llega un intruso",
        "activa vigilancia de camara anti intrusos",
        "lista los equipos conectados a mi red",
        "pon modo sigilo y vigila el equipo",
        "revisa las direcciones ip de mi red",
        "vigilancia activa contra intrusos",
        "quienes estan usando mi red local",
    ],
    "apagar_sistema": [
        "apaga la laptop ahora",
        "apaga el sistema completamente",
        "apaga la computadora por favor",
        "ya estuvo por hoy apaga todo",
        "buenas noches apaga la laptop",
        "inicia secuencia de apagado total",
        "cierra todo y apaga el equipo",
        "duerme y apaga la compu",
        "terminamos por hoy apaga la maquina",
        "desconecta todo y apaga ubuntu",
        "apagate ya me voy a dormir",
        "ejecuta el apagado definitivo del sistema",
        "corta corriente y apaga la laptop",
        "apagar computadora ahora mismo",
        "ya termine de trabajar apaga todo",
        "hasta mañana apaga el sistema",
        "mandala a apagar por completo",
        "quiero apagar mi laptop",
        "procede a apagar el equipo",
        "apaga la pc por completo",
        "apaga mi equipo ya me voy",
        "secuencia de apagado definitivo ahora",
        "apagar sistema operativo ubuntu",
        "ya acabe apaga la computadora",
        "apaga esta laptop por favor",
        "apagado total del sistema ahora",
        "desconecta y apaga la maquina",
        "apaga la laptop buenas noches",
    ],
}


def asegurar_dataset_v3() -> dict[str, list[str]]:
    RUTA_DATASET_INTENT.parent.mkdir(parents=True, exist_ok=True)
    migrado = {k: list(v) for k, v in DATASET_BASE_V3.items()}

    if RUTA_DATASET_INTENT.exists():
        previo = json.loads(RUTA_DATASET_INTENT.read_text(encoding="utf-8"))
        # Migrar frases personalizadas previas (fusionando musica_reproducir + musica_control -> musica_spotify)
        mapa_alias = {"musica_reproducir": "musica_spotify", "musica_control": "musica_spotify"}
        for k_old, frases in previo.items():
            k_new = mapa_alias.get(k_old, k_old)
            if k_new in migrado:
                norm_set = {normalizar_texto_intent(x) for x in migrado[k_new]}
                for f in frases:
                    if normalizar_texto_intent(f) not in norm_set:
                        migrado[k_new].append(f)
                        norm_set.add(normalizar_texto_intent(f))

    RUTA_DATASET_INTENT.write_text(json.dumps(migrado, indent=2, ensure_ascii=False), encoding="utf-8")
    return migrado


def agregar_frase_a_dataset(intencion: str, frase: str) -> None:
    if intencion not in INTENCIONES_JARVIS:
        print(f"[!] Intención desconocida: '{intencion}'. Válidas:\n  " + ", ".join(INTENCIONES_JARVIS))
        return
    datos = asegurar_dataset_v3()
    datos.setdefault(intencion, []).append(frase.strip())
    RUTA_DATASET_INTENT.write_text(json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[OK] Frase agregada a '{intencion}': \"{frase}\"")
    print("     Ahora ejecuta: python entrenar_intent_nn.py --entrenar")


def entrenar_intent_v3(epocas: int = 80) -> None:
    print("\n============================================================")
    print("  ENTRENAMIENTO FASE 2 (v3) — TRANSFER LEARNING EN PYTORCH")
    print("============================================================")
    datos = asegurar_dataset_v3()

    rng = random.Random(42)
    train_texts, train_labels = [], []
    val_texts, val_labels = [], []

    for idx_c, nombre_c in enumerate(INTENCIONES_JARVIS):
        frases = list(datos.get(nombre_c, []))
        rng.shuffle(frases)
        n_val = max(4, int(round(len(frases) * 0.20)))
        for f in frases[:n_val]:
            val_texts.append(f)
            val_labels.append(idx_c)
        for f in frases[n_val:]:
            train_texts.append(f)
            train_labels.append(idx_c)
        print(f"  [{idx_c:02d}] {nombre_c:<22}: {len(frases):2d} frases (Train {len(frases)-n_val} | Val {n_val})")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"\nCargando codificador semántico en {device}" + (f" ({torch.cuda.get_device_name(0)})" if device.type == "cuda" else "") + "...")
    print("(La primera vez descarga ~470 MB en caché local; después carga en <1 s)")

    t0 = time.time()
    codificador = CodificadorSematicoEspanol(MODELO_HF_DEFECTO, device)
    emb_train = codificador.codificar(train_texts, batch_size=32)  # (N_tr, 384)
    emb_val = codificador.codificar(val_texts, batch_size=32)      # (N_val, 384)
    y_train = torch.tensor(train_labels, dtype=torch.long, device=device)
    y_val = torch.tensor(val_labels, dtype=torch.long, device=device)
    print(f"[OK] Embeddings extraídos en {time.time() - t0:.2f}s -> Train: {tuple(emb_train.shape)} | Val: {tuple(emb_val.shape)}\n")

    # Calcular prototipos unitarios de cada clase para salvaguarda semántica OOD
    prototipos = []
    for c_i in range(len(INTENCIONES_JARVIS)):
        mask = (y_train == c_i)
        proto = F.normalize(emb_train[mask].mean(dim=0, keepdim=True), p=2, dim=-1)
        prototipos.append(proto)
    prototipos_t = torch.cat(prototipos, dim=0)  # (12, 384)

    # Aumentación geométrica sobre la hiperesfera (Mixup intra-clase + ruido suave)
    aug_x, aug_y = [emb_train], [y_train]
    for c_i in range(len(INTENCIONES_JARVIS)):
        embs_c = emb_train[y_train == c_i]
        n_c = embs_c.shape[0]
        if n_c >= 2:
            n_gen = n_c * 3
            idx1 = torch.randint(0, n_c, (n_gen,), device=device)
            idx2 = torch.randint(0, n_c, (n_gen,), device=device)
            lam = torch.empty((n_gen, 1), device=device).uniform_(0.25, 0.75)
            mix = lam * embs_c[idx1] + (1.0 - lam) * embs_c[idx2]
            mix = mix + torch.randn_like(mix) * 0.035
            mix = F.normalize(mix, p=2, dim=-1)
            aug_x.append(mix)
            aug_y.append(torch.full((n_gen,), c_i, dtype=torch.long, device=device))

    X_tr_all = torch.cat(aug_x, dim=0)
    Y_tr_all = torch.cat(aug_y, dim=0)

    dl_train = DataLoader(TensorDataset(X_tr_all, Y_tr_all), batch_size=32, shuffle=True)

    cabeza = JarvisSemanticHead(embed_dim=emb_train.shape[1], hidden_dim=128, num_clases=len(INTENCIONES_JARVIS)).to(device)
    pesos_cls = torch.ones(len(INTENCIONES_JARVIS), device=device)
    pesos_cls[0] = 1.25  # Priorizar conversacion_general ante ambigüedad
    pesos_cls[1] = 0.85  # Compensar mayor volumen de ejemplos en musica_spotify
    criterio = nn.CrossEntropyLoss(weight=pesos_cls, label_smoothing=0.06)
    opt = torch.optim.AdamW(cabeza.parameters(), lr=2.5e-3, weight_decay=1.5e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epocas)

    mejor_acc, mejor_loss, mejor_estado = -1.0, 999.0, None
    t_tr = time.time()

    for ep in range(1, epocas + 1):
        cabeza.train()
        l_tr, ok_tr, tot_tr = 0.0, 0, 0
        for bx, by in dl_train:
            # Ruido leve en línea en la hiperesfera para evitar sobreajuste
            bx_n = F.normalize(bx + torch.randn_like(bx) * 0.025, p=2, dim=-1)
            opt.zero_grad(set_to_none=True)
            out = cabeza(bx_n)
            loss = criterio(out, by)
            loss.backward()
            opt.step()
            l_tr += loss.item() * len(by)
            ok_tr += int((out.argmax(dim=1) == by).sum().item())
            tot_tr += len(by)
        sched.step()

        cabeza.eval()
        with torch.no_grad():
            out_v = cabeza(emb_val)
            val_loss = float(criterio(out_v, y_val).item())
            val_acc = float((out_v.argmax(dim=1) == y_val).float().mean().item())

        if val_acc > mejor_acc or (val_acc == mejor_acc and val_loss < mejor_loss):
            mejor_acc, mejor_loss = val_acc, val_loss
            mejor_estado = {k: v.detach().cpu().clone() for k, v in cabeza.state_dict().items()}

        if ep == 1 or ep % 10 == 0 or ep == epocas:
            print(f"  Época {ep:02d}/{epocas} | Train Loss: {l_tr/tot_tr:.4f} Acc: {ok_tr/tot_tr*100:5.1f}% | Val Loss: {val_loss:.4f} Acc: {val_acc*100:5.1f}%")

    cabeza.load_state_dict(mejor_estado)
    cabeza.eval()
    errores = []
    with torch.no_grad():
        probs_v = torch.softmax(cabeza(emb_val), dim=-1)
        preds_v = probs_v.argmax(dim=1).cpu().tolist()
        for i, (txt, y_r, y_p) in enumerate(zip(val_texts, val_labels, preds_v)):
            if y_r != y_p:
                errores.append((txt, INTENCIONES_JARVIS[y_r], INTENCIONES_JARVIS[y_p], float(probs_v[i, y_p].item())))

    DIR_MODELOS_NN.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": mejor_estado,
            "prototipos": prototipos_t.detach().cpu(),
            "train_embs": emb_train.detach().cpu(),
            "train_labels": y_train.detach().cpu(),
            "clases": list(INTENCIONES_JARVIS),
            "modelo_hf": MODELO_HF_DEFECTO,
            "embed_dim": int(emb_train.shape[1]),
            "hidden_dim": 128,
            "val_acc": float(mejor_acc),
            "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
            "arquitectura": "JarvisIntentNet_v3_MiniLM_TL",
        },
        RUTA_MODELO_INTENT,
    )

    if errores:
        print(f"\n--- Confusiones en validación ({len(errores)}/{len(val_texts)}) ---")
        for txt, real, pred, p in errores:
            print(f"  '{txt}' -> Real: {real} | Pred: {pred} ({p*100:.1f}%)")
    else:
        print("\n--- ¡Validación perfecta: 0 errores en todas las intenciones! ---")

    print(f"\n[OK] Modelo v3 (Transfer Learning) guardado en {RUTA_MODELO_INTENT}")
    print(f"     Mejor Val Accuracy: {mejor_acc*100:.1f}% | Tiempo cabeza: {time.time() - t_tr:.1f}s\n")


def probar_interactivo() -> None:
    if not RUTA_MODELO_INTENT.exists():
        print("[!] Primero entrena el modelo con: python entrenar_intent_nn.py --entrenar")
        return
    print("\n============================================================")
    print("  CONSOLA EN VIVO — JarvisIntentNet v3 (MiniLM Transfer Learning)")
    print("============================================================")
    print("Escribe frases libres, jerga, sinónimos o groserías ('salir' para terminar):\n")
    while True:
        try:
            frase = input("Tú > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not frase or frase.lower() in ("salir", "exit", "quit"):
            break
        res = predecir_intencion_texto(frase)
        if res:
            top3 = " | ".join(f"{c}:{p*100:.1f}%" for c, p in res["top3"])
            ood_tag = " [OOD]" if res.get("ood_activado") else ""
            print(
                f"  [{res['dispositivo'].upper()} {res['latencia_ms']:.2f}ms | sim={res['sim_coseno']:.2f}]{ood_tag} "
                f"-> {res['intencion'].upper()} (conf={res['confianza']*100:.1f}%, margen={res['margen']*100:.1f}%)"
            )
            print(f"  Top-3: {top3}\n")


if __name__ == "__main__":
    if "--entrenar" in sys.argv:
        entrenar_intent_v3()
    elif "--probar" in sys.argv:
        probar_interactivo()
    elif "--agregar" in sys.argv:
        idx = sys.argv.index("--agregar")
        if idx + 2 < len(sys.argv):
            agregar_frase_a_dataset(sys.argv[idx + 1], " ".join(sys.argv[idx + 2 :]))
        else:
            print('Uso: python entrenar_intent_nn.py --agregar <intencion> "<frase>"')
    else:
        print('Uso: python entrenar_intent_nn.py [--entrenar | --probar | --agregar <intencion> "<frase>"]')
