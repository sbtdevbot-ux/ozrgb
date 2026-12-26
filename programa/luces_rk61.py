"""
Luces reactivas para el RK61 con chip Sonix (USB 0C45:8016).

    python luces_rk61.py            busca el teclado, no cambia nada
    python luces_rk61.py minima     un solo cambio de color y termina
    python luces_rk61.py colores    prueba de colores
    python luces_rk61.py teclas     muestra las teclas que LoL tiene guardadas
    python luces_rk61.py lol        reacciona a tu partida de LoL (Ctrl+C para salir)

Requiere:  pip install hidapi      y el teclado POR CABLE, con el software de RK cerrado.

En partida los colores son "cuadros" temporales: segun la documentacion no quedan guardados
en el teclado. Al salir se le pide volver a uno de sus propios efectos (EFECTO_NORMAL).
No toca firmware ni el mapa de teclas.

Protocolo documentado por el proyecto KludgeKit (licencia MIT):
https://github.com/777elysium/kludgekit/blob/main/docs/PROTOCOL.md
"""
import base64
import http.client
import json
import math
import os
import re
import signal
import ssl
import sys
import threading
import time
import urllib.request

VID, PID = 0x0C45, 0x8016
RUTA_LOL = "/liveclientdata/allgamedata"      # en https://127.0.0.1:2999
PAUSA_PAGINA = 0.004    # con 0.002 y sin descanso, un RK61 real dejo de responder en partida
RAFAGA = 14             # cambios seguidos a ritmo rapido antes de volver al sostenido
FPS_MINIMO, FPS_MAXIMO = 4, 12      # RK61: cada envio toma unos 65 ms, mas de 12 no alcanza


def poner_fps(v):
    """FPS que se sostienen en partida. Las animaciones cortas y el menu van algo mas rapido."""
    global FPS, ENTRE_CUADROS, ENTRE_CUADROS_MENU
    FPS = int(max(FPS_MINIMO, min(FPS_MAXIMO, round(v))))
    ENTRE_CUADROS = 1 / FPS
    ENTRE_CUADROS_MENU = 1 / min(FPS_MAXIMO, FPS * 1.7)


poner_fps(7)


def poner_tope(v):
    """Maximo de FPS segun el teclado conectado."""
    global FPS_MAXIMO
    FPS_MAXIMO = v
    poner_fps(FPS)
LEER_CADA = 0.1         # segundos entre lecturas de la partida

# Posicion del LED de cada tecla
LED = {"Esc": 19, "-": 30, "=": 31, "Backspace": 103, "Tab": 37, "[": 48, "]": 49,
       "\\": 67, "Caps": 55, ";": 65, "'": 66, "Enter": 85, "LShift": 73, ",": 81,
       ".": 82, "/": 83, "RShift": 84, "LCtrl": 91, "LWin": 92, "LAlt": 93,
       "Space": 94, "RAlt": 95, "Menu": 96, "RCtrl": 97, "Fn": 98}
for _teclas, _inicio in (("1234567890", 20), ("QWERTYUIOP", 38),
                         ("ASDFGHJKL", 56), ("ZXCVBNM", 74)):
    for _i, _t in enumerate(_teclas):
        LED[_t] = _inicio + _i

ANCHOS = {"Backspace": 2, "Tab": 1.5, "\\": 1.5, "Caps": 1.75, "Enter": 2.25, "LShift": 2.25,
          "RShift": 2.75, "Space": 6.25, "LCtrl": 1.25, "LWin": 1.25, "LAlt": 1.25,
          "RAlt": 1.25, "Menu": 1.25, "RCtrl": 1.25, "Fn": 1.25, "N0": 2}
_LETRAS = [["Tab", *"QWERTYUIOP[]\\"], ["Caps", *"ASDFGHJKL;'", "Enter"],
           ["LShift", *"ZXCVBNM,./", "RShift"],
           ["LCtrl", "LWin", "LAlt", "Space", "RAlt", "Fn", "Menu", "RCtrl"]]


def _posiciones(tamano):
    """{tecla: (x, fila)} con x = borde izquierdo, en anchos de tecla."""
    lugar = {}

    def poner(fila, x, teclas):
        for t in teclas:
            lugar[t] = (x, fila)
            x += ANCHOS.get(t, 1)
    baja = 0 if tamano == "60" else 1
    if tamano == "60":
        poner(0, 0, ["Esc", *"1234567890-=", "Backspace"])
    else:
        poner(0, 0, ["Esc"])
        for x, desde in ((2, 1), (6.5, 5), (11, 9)):
            poner(0, x, ["F%d" % n for n in range(desde, desde + 4)])
        poner(1, 0, ["`", *"1234567890-=", "Backspace"])
        poner(0, 15.25, ["PrtSc", "ScrLk", "Pause"])
        poner(1, 15.25, ["Ins", "Home", "PgUp"])
        poner(2, 15.25, ["Del", "End", "PgDn"])
        poner(4, 16.25, ["Up"])
        poner(5, 15.25, ["Left", "Down", "Right"])
    for k, fila in enumerate(_LETRAS):
        poner(k + 1 + baja, 0, fila)
    if tamano == "60":      # en el RK61 la Fn va al final
        poner(4, 11.25, ["Menu", "RCtrl", "Fn"])
    if tamano == "completo":
        poner(1, 18.5, ["Num", "N/", "N*", "N-"])
        poner(2, 18.5, ["N7", "N8", "N9", "N+"])
        poner(3, 18.5, ["N4", "N5", "N6"])
        poner(4, 18.5, ["N1", "N2", "N3", "NEnter"])
        poner(5, 18.5, ["N0", "N."])
    return lugar


def usar_forma(tamano):
    """Tamano del teclado: '60', 'tkl' o 'completo'. Cambia el dibujo y donde va cada barra."""
    global FORMA, BORDES, TODAS, FILAS, LUGAR, COLUMNA, ANCHO, ALTO, FILA_VIDA, FILA_MANA
    BORDES = _posiciones(tamano)
    ANCHO = {"60": 15, "tkl": 18.25, "completo": 22.5}[tamano]
    ALTO = 5 if tamano == "60" else 6
    LUGAR = {t: (x + ANCHOS.get(t, 1) / 2, y) for t, (x, y) in BORDES.items()}
    COLUMNA = {t: x / ANCHO for t, (x, _) in LUGAR.items()}
    FILAS = [sorted((t for t in LUGAR if LUGAR[t][1] == y), key=lambda t: LUGAR[t][0]) for y in range(ALTO)]
    if tamano == "60":
        FILA_VIDA, FILA_MANA = [*"67890-="], [*"YUIOP[]"]       # F6 a F12, y justo debajo
    else:
        FILA_VIDA, FILA_MANA = ["F%d" % n for n in range(6, 13)], [*"67890-="]
    TODAS = list(BORDES)
    FORMA = tamano


usar_forma("60")

# ------------------------------------------------ colores: cambialos a tu gusto
FONDO = (120, 120, 120)         # si el campeon no esta en la lista de colores
BRILLO_FONDO = 0.2              # 0 a 1
SEPARAR = True                  # apaga las teclas pegadas a cada grupo, para que no se mezclen
REPOSO = (0, 60, 160)           # teclado entero cuando no estas en partida
MANA = (0, 50, 255)             # azul puro: al lado del amarillo de la vida se lava menos
NIVEL = (150, 0, 255)
HABILIDAD = (0, 255, 200)       # aprendida
ULTI = (255, 0, 180)            # R aprendida
SIN_APRENDER = (110, 0, 0)
HECHIZO = (255, 220, 0)         # flash, ignite, etc.
MUERTO = (255, 0, 0)
# nombre: (color, segundos, donde). "todo" = teclado entero; "fondo" = sin tapar
# habilidades, vida, mana ni nivel
DESTELLOS = {
    "oro": ((255, 190, 0), 0.50, "fondo"),          # minion o monstruo
    "dano": ((255, 0, 0), 0.65, "fondo"),
    "asistencia": ((0, 255, 255), 0.9, "todo"),
    "dragon": ((255, 70, 0), 1.2, "todo"),
    "baron": ((160, 0, 255), 1.2, "todo"),
    "kill": ((255, 180, 0), 1.0, "todo"),
    "nivel": ((255, 255, 255), 1.0, "todo"),
}
APAGADOS = set()                    # efectos desactivados, por nombre
# Efecto propio del teclado al que se vuelve fuera de partida (0 = color fijo REPOSO)
EFECTO_NORMAL = 18
EFECTOS_TECLADO = ["Color fijo", "Estático", "Solo al presionar", "Apagar al presionar", "Destellos",
                   "Lluvia", "Colorido", "Respiración", "Espectro", "Hacia afuera", "Desplazamiento",
                   "Rodante", "Giratorio", "Explosión", "Lanzamiento", "Ondas", "Fluido", "Pulso",
                   "Inclinado", "Vaivén"]
AVISAR_SUBIR = True
# False: parpadean todas las habilidades que puedes subir. Riot no aprueba apps que decidan por el
# jugador, asi que la version publica no destaca una sola (ni baja el orden recomendado).
RECOMENDAR = False
PARPADEO_SUBIR = 0.35           # segundos prendida / apagada la habilidad recomendada
COLOR_SUBIR = (255, 255, 255)
ORO_MINIMO, ORO_MAXIMO = 10, 150    # salto de oro que cuenta como farmear
DANO_MINIMO = 0.01                  # parte de la vida maxima perdida de golpe

FILA_NIVEL = "ZXCVBNM"          # nivel de 1 a 18 (la API de LoL no entrega la experiencia)

# Si LoL no esta en la ruta normal, pon aqui su carpeta:  r"D:\Juegos\League of Legends"
CARPETA_LOL = ""
# Para fijar teclas a mano (tiene prioridad), por ejemplo:  {"Q": ["1"], "W": ["2"]}
TECLAS_A_MANO = {}


class Teclado:
    def __init__(self, hid, ruta):
        self.dev = hid.device()
        self.dev.open_path(ruta)
        self.sucio = False      # True mientras muestra un cuadro nuestro

    def cerrar(self):
        self.dev.close()

    def _enviar(self, datos):
        if self.dev.send_feature_report(b"\x00" + datos.ljust(64, b"\x00")) < 0:
            raise OSError("El teclado rechazo el paquete: %s" % self.dev.error())

    def _comando(self, datos):
        """Manda una orden y devuelve la respuesta. Nunca corta el envio a la mitad."""
        for _ in range(2):
            self._enviar(datos)
            time.sleep(0.004)
            r = self.dev.get_feature_report(0, 65)
            estado = r[4] if len(r) > 4 else -1
            if estado != 0xFF:          # FF = ocupado, se reintenta una vez
                break
        return estado

    def pintar(self, colores):
        """colores: {'Q': (r, g, b), ...}. Las teclas que faltan quedan apagadas.

        Devuelve las dos respuestas del teclado (1 = OK). Un 0 no es necesariamente un
        error: lo importante es mandar el cuadro completo y cerrarlo siempre, porque
        dejarlo a medias puede dejar al teclado esperando datos.
        """
        datos = b"".join(bytes((pos,) + tuple(colores.get(t, (0, 0, 0))))
                         for t, pos in LED.items()).ljust(512, b"\x00")
        # Ctrl+C espera a que termine el cuadro
        principal = threading.current_thread() is threading.main_thread()
        antes = signal.signal(signal.SIGINT, signal.SIG_IGN) if principal else None
        try:
            a = self._comando(bytes([0x04, 0x20, 0, 0, 0, 0, 0, 0, 8]))
            for i in range(0, 512, 64):
                self._enviar(datos[i:i + 64])
                time.sleep(PAUSA_PAGINA)
            b = self._comando(bytes([0x04, 0x02]))
            self.sucio = True
        finally:
            if principal:
                signal.signal(signal.SIGINT, antes)
        return a, b


def seccion_luces(efecto):
    """Seccion 0x13 (1152 bytes) con los ajustes de fabrica y 'efecto' (1 a 19) activo."""
    def registro(n):
        x = bytearray(16)
        x[0], x[1:4], x[8], x[9], x[10] = n, bytes((0xFF, 0xE1, 0x00)), 1, 15, 10
        x[11], x[14], x[15] = 3 if n == 10 else 0, 0xAA, 0x55
        return x
    datos = bytearray(1152)
    for n in range(1, 20):
        datos[16 * (n - 1):16 * n] = registro(n)
    datos[0x130], datos[0x139], datos[0x13E], datos[0x13F] = 0x80, 15, 0xAA, 0x55
    for k in range(144):
        datos[0x200 + 4 * k] = 0x80
    datos[0x440:0x450] = registro(efecto)
    return bytes(datos)


def volver_a_normal(teclado):
    """Deja el teclado con su propio efecto. Esto si se guarda, por eso va solo al salir."""
    if not teclado.sucio:
        return
    if not EFECTO_NORMAL:
        teclado.pintar(todo(REPOSO))
    else:
        datos = seccion_luces(EFECTO_NORMAL)
        teclado._comando(bytes([0x04, 0x18]))
        teclado._comando(bytes([0x04, 0x13, 0, 0, 0, 0, 0, 0, 18]))
        for i in range(0, len(datos), 64):
            teclado._enviar(datos[i:i + 64])
            time.sleep(0.004)
        teclado._comando(bytes([0x04, 0x02]))
        teclado._comando(bytes([0x04, 0xF0]))
    teclado.sucio = False


def buscar(hid):
    todos = hid.enumerate(VID, PID)
    if not todos:
        sys.exit("No encontre el teclado 0C45:8016. Revisa que este por cable.")
    for d in todos:
        print("  interfaz %s  uso %04X:%04X" % (d["interface_number"], d["usage_page"], d["usage"]))
    for d in todos:
        if d["interface_number"] == 0:
            return d["path"]
    sys.exit("Esta el teclado, pero no su interfaz 0. Copiame esto.")


# ------------------------------------------------ prueba de colores
def todo(color):
    return {t: color for t in TODAS}


def color_vida(f):
    return (int(255 * min(1, 2 * (1 - f))), int(255 * min(1, 2 * f)), 0)


def barra(fila, f, color):
    """Pinta la fila segun f (0 a 1); la ultima tecla queda a media luz."""
    out, lleno = {}, max(0.0, min(1.0, f)) * len(fila)
    for i, t in enumerate(fila):
        nivel = round(max(0.0, min(1.0, lleno - i)) * 8) / 8    # pasos: la regeneracion no satura
        out[t] = tuple(int(c * nivel) for c in color)
    return out


def minima(teclado):
    print("\nMandando UN solo cuadro azul...")
    print("Respuestas del teclado: %s y %s" % teclado.pintar(todo((0, 0, 255))))
    print("Listo. Ahora prueba si el teclado escribe.")


def prueba(teclado):
    print("\n1) Todo el teclado en AZUL")
    teclado.pintar(todo((0, 0, 255)))
    time.sleep(4)
    print("2) Q roja, W verde, E azul, R amarilla; el resto apagado")
    teclado.pintar({"Q": (255, 0, 0), "W": (0, 255, 0), "E": (0, 0, 255), "R": (255, 200, 0)})
    time.sleep(4)
    print("3) Barra de vida LLENA y quieta: deben prender 6 7 8 9 0 - =")
    teclado.pintar(barra(FILA_VIDA, 1, color_vida(1)))
    time.sleep(5)
    print("4) Solo las dos teclas entre el 0 y el Backspace, en blanco")
    teclado.pintar({"-": (255, 255, 255), "=": (255, 255, 255)})
    time.sleep(5)
    print("5) Barra de vida bajando. Escribe algo mientras baja")
    tiempos = []
    for paso in range(50, -1, -1):
        f = paso / 50
        inicio = time.perf_counter()
        teclado.pintar(barra(FILA_VIDA, f, color_vida(f)))
        tiempos.append((time.perf_counter() - inicio) * 1000)
        time.sleep(0.05)
    print("   Por cuadro: promedio %.0f ms, maximo %.0f ms"
          % (sum(tiempos) / len(tiempos), max(tiempos)))
    volver_a_normal(teclado)
    print("\nListo. El teclado volvio a su efecto normal.")


avisar = print      # el programa con ventana lo cambia para mostrar los mensajes ahi


# ------------------------------------------------ color de cada campeon
COLORES_CAMPEON = """
aatrox c00000|ahri ff4070|akali 00c060|akshan e0a030|alistar 7030c0|ambessa c02020|amumu 40c060
anivia 40c0ff|annie ff4000|aphelios 6080ff|ashe 40b0ff|aurelionsol 5040ff|aurora 80a0ff
azir ffc000|bard ffb040|belveth 9020ff|blitzcrank ffc000|brand ff4000|braum 40a0ff|briar e00030
caitlyn 8040ff|camille 00a0ff|cassiopeia 40d040|chogath 9030e0|corki ff8000|darius d00000
diana 90a0ff|draven d02000|drmundo b040ff|ekko 00ffc0|elise e00050|evelynn ff30a0|ezreal ffd040
fiddlesticks 80e000|fiora ff5070|fizz 00b0ff|galio ffb030|gangplank ff7000|garen 3070ff
gnar ffa040|gragas ff9020|graves c04020|gwen 40e0ff|hecarim 00ffa0|heimerdinger ffc030
hwei 60a0ff|illaoi 00e090|irelia 40a0ff|ivern 60e030|janna 60e0ff|jarvaniv ffc020|jax a040ff
jayce ffb000|jhin ff2050|jinx ff30b0|kaisa 9040ff|kalista 00e0b0|karma 00e080|karthus 30e0a0
kassadin 7030ff|katarina ff0030|kayle ffd040|kayn e00030|kennen 9050ff|khazix 8030ff
kindred 60a0ff|kled ff6020|kogmaw a0e020|ksante ffb000|leblanc c030ff|leesin ff5010|leona ffb000
lillia ff70c0|lissandra 40a0ff|locke ffffff|lucian 60d0ff|lulu b050ff|lux fff060|malphite c08040
malzahar a030ff|maokai 40c060|masteryi 80ff40|mel ffd060|milio ff9030|missfortune ff3040
monkeyking ffa000|mordekaiser 00e080|morgana a030d0|naafiri d02030|nami 00d0ff|nasus 60a0ff
nautilus 20b090|neeko 60ff80|nidalee ffb040|nilah 40a0ff|nocturne 4030ff|nunu 60c0ff|olaf ff4020
orianna 40c0ff|ornn ff5000|pantheon ffb040|poppy 60a0ff|pyke 00e0a0|qiyana ffd000|quinn 4080ff
rakan ffb030|rammus ffb000|reksai b040e0|rell c0c0ff|renata ff40b0|renekton 40e000|rengar ffa020
riven 40ff60|rumble ff8020|ryze 4060ff|samira ff3020|sejuani 50b0ff|senna 40ffc0|seraphine ff70e0
sett ff5030|shaco ff1030|shen 8060ff|shyvana ff5020|singed 80e000|sion ff2010|sivir ffc030
skarner a040ff|smolder ff6020|sona 30c0ff|soraka ffe060|swain e00020|sylas 40b0ff|syndra b030ff
tahmkench 40a080|taliyah ffa050|talon 4060ff|taric ff60e0|teemo 80e020|thresh 00ff90|tristana c060ff
trundle 40c0ff|tryndamere ff5030|twistedfate ff3030|twitch 80e000|udyr 40c0ff|urgot 60e030
varus c030ff|vayne d02040|veigar 7030ff|velkoz b030ff|vex 7050ff|vi ff40a0|viego 00ffb0|viktor ffb000
vladimir e00020|volibear 60b0ff|warwick 40e060|xayah e030a0|xerath 40a0ff|xinzhao ffb020
yasuo 60c0ff|yone ff3050|yorick 20e0a0|yunara ffa0c0|yuumi 60b0ff|zaahen ff3000|zac 50ff40|zed ff1020
zeri 80ff20|ziggs ff9020|zilean 40c0ff|zoe ff60e0|zyra 60e040
"""
COLORES_CAMPEON = {n: tuple(bytes.fromhex(c)) for n, c in
                   (x.split() for x in re.split(r"[|\n]", COLORES_CAMPEON.strip()))}


COLORES_PROPIOS = {}            # nombre interno: color; tiene prioridad


def color_campeon(jugador):
    """Color del campeon; usa el nombre interno, igual en todos los idiomas."""
    nombre = nombre_interno(jugador)
    return tuple(COLORES_PROPIOS.get(nombre) or COLORES_CAMPEON.get(nombre, FONDO))


# ------------------------------------------------ habilidad recomendada para subir
# El orden sale de los archivos del juego, publicados por CommunityDragon. Se baja una vez
# por campeon y queda guardado junto al script.
URL_ORDEN = "https://raw.communitydragon.org/latest/game/data/characters/%s/%s.bin.json"
ARCHIVO_ORDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "orden_habilidades.json")
R_GRATIS = {"jayce", "elise", "nidalee", "karma"}   # parten con la R aprendida
SIN_ORDEN = {"aphelios"}                            # no sube habilidades como el resto


def nombre_interno(jugador):
    return re.sub(r"[^a-z]", "", str(jugador.get("rawChampionName", "")).split("_")[-1].lower())


def sacar_orden(archivo):
    """Lista de recomendaciones: mapa, linea, primeros niveles y prioridad (0-3 = QWER)."""
    out = []
    for objeto in archivo.values():
        if isinstance(objeto, dict) and objeto.get("__type") == "RecSpellRankUpInfoList":
            for x in objeto.get("RecSpellRankUpInfos", []):
                out.append({"mapa": x.get("MapId"), "linea": str(x.get("Position", "")).lower(),
                            "base": bool(x.get("IsDefaultRecommendation")),
                            "primeros": x.get("mEarlyLevelOverrides", []),
                            "prioridad": x.get("mDefaultPriority", [3, 0, 1, 2])})
    return out


class Orden(threading.Thread):
    """Consigue el orden de un campeon sin frenar las luces."""

    def __init__(self, campeon):
        super().__init__(daemon=True)
        self.campeon, self.lista = campeon, None

    def run(self):
        try:
            with open(ARCHIVO_ORDEN, encoding="utf-8") as f:
                guardado = json.load(f)
        except (OSError, ValueError):
            guardado = {}
        previo = guardado.get(self.campeon)
        if previo:
            self.lista = previo["orden"]
            if time.time() - previo["fecha"] < 7 * 86400:
                return
        try:
            pedido = urllib.request.Request(URL_ORDEN % (self.campeon, self.campeon),
                                            headers={"User-Agent": "ozrgb"})
            with urllib.request.urlopen(pedido, timeout=20) as r:
                lista = sacar_orden(json.load(r))
        except (OSError, ValueError):
            lista = []
        if lista:
            self.lista = lista
            guardado[self.campeon] = {"fecha": time.time(), "orden": lista}
            try:
                with open(ARCHIVO_ORDEN, "w", encoding="utf-8") as f:
                    json.dump(guardado, f)
            except OSError:
                pass
        elif self.lista is None:
            avisar("No pude bajar el orden recomendado: parpadean todas las que puedes subir.")
            self.lista = []


def por_subir(datos, jugador, lista):
    """Habilidades ('Q', 'W', 'E', 'R') que deben parpadear ahora."""
    yo, pj = datos["activePlayer"], nombre_interno(jugador)
    hab, nivel = yo.get("abilities") or {}, yo.get("level", 0)
    if pj in SIN_ORDEN or not nivel:
        return []
    rango = [(hab.get(x) or {}).get("abilityLevel", 0) for x in "QWER"]
    if pj in R_GRATIS:
        rango[3] = max(0, rango[3] - 1)
    if sum(rango) >= nivel:
        return []

    def se_puede(i):
        nuevo = rango[i] + 1
        if i == 3 and pj != "udyr":
            return pj != "jayce" and nuevo <= 3 and nivel >= 1 + 5 * nuevo
        return nuevo <= (6 if pj == "udyr" or pj == "jayce" else 5) and nivel >= 2 * nuevo - 1

    posibles = [i for i in range(4) if se_puede(i)]
    if lista:
        mapa = (datos.get("gameData") or {}).get("mapNumber", 11)
        linea = str(jugador.get("position", "")).lower()
        del_mapa = [x for x in lista if x["mapa"] == mapa] or lista
        elegida = next((x for x in del_mapa if linea and x["linea"] == linea),
                       next((x for x in del_mapa if x["base"]), del_mapa[0]))
        usados = elegida["primeros"][:sum(rango) + 1] if sum(rango) < len(elegida["primeros"]) else []
        for i in usados:
            if i in posibles and rango[i] < usados.count(i):
                return ["QWER"[i]]
        for i in elegida["prioridad"]:
            if i in posibles:
                return ["QWER"[i]]
    return ["QWER"[i] for i in posibles]


# ------------------------------------------------ teclas guardadas por LoL
ACCIONES = {"Q": "Spell1", "W": "Spell2", "E": "Spell3", "R": "Spell4",
            "D": "AvatarSpell1", "F": "AvatarSpell2"}
LANZAR = ("evtCast", "evtSmartCast", "evtSmartPlusSelfCast", "evtNormalCast")
NOMBRES = {t.lower(): t for t in _posiciones("completo")}
NOMBRES.update({"caps lock": "Caps", "capslock": "Caps", "return": "Enter",
                "shift": "LShift", "left shift": "LShift", "ctrl": "LCtrl", "alt": "LAlt"})


def carpeta_config():
    rutas = [CARPETA_LOL] if CARPETA_LOL else []
    datos = os.environ.get("ProgramData", r"C:\ProgramData")
    yaml = os.path.join(datos, "Riot Games", "Metadata", "league_of_legends.live",
                        "league_of_legends.live.product_settings.yaml")
    try:        # aqui anota Riot donde instalo el juego
        with open(yaml, encoding="utf-8", errors="ignore") as f:
            m = re.search(r'product_install_full_path:\s*"?([^"\r\n]+)', f.read())
        if m:
            rutas.append(m.group(1).strip())
    except OSError:
        pass
    rutas += [d + r":\Riot Games\League of Legends" for d in "CDEFG"]
    for r in rutas:
        if os.path.isdir(os.path.join(r, "Config")):
            return os.path.join(r, "Config")
    return None


def leer_eventos(carpeta):
    """{evento: tecla} desde input.ini y, con prioridad, PersistedSettings.json."""
    eventos = {}
    try:
        with open(os.path.join(carpeta, "input.ini"), encoding="utf-8", errors="ignore") as f:
            for linea in f:
                if linea.startswith("evt") and "=" in linea:
                    k, v = linea.split("=", 1)
                    eventos[k.strip()] = v.strip()
    except OSError:
        pass
    try:
        with open(os.path.join(carpeta, "PersistedSettings.json"), encoding="utf-8-sig") as f:
            datos = json.load(f)
        for archivo in datos.get("files", []):
            if archivo.get("name", "").lower() == "input.ini":
                for seccion in archivo.get("sections", []):
                    for a in seccion.get("settings", []):
                        eventos[a["name"]] = str(a["value"])
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        pass
    return eventos


def teclas_de(valor):
    """'[1],[<Unbound>]' -> ['1'].  Las combinaciones como [Shift][q] se ignoran."""
    out = []
    for opcion in re.split(r"(?<=\])\s*,\s*(?=\[)", valor):
        m = re.fullmatch(r"\[([^\[\]]+|\[|\])\]", opcion.strip())
        if m and m.group(1).lower() in NOMBRES:
            out.append(NOMBRES[m.group(1).lower()])
    return out


def leer_teclas():
    """{'Q': ['1'], ...}: tecla fisica de cada habilidad y hechizo."""
    carpeta = carpeta_config()
    eventos = leer_eventos(carpeta) if carpeta else {}
    teclas = {}
    for accion, nombre in ACCIONES.items():
        valores = [eventos[p + nombre] for p in LANZAR if p + nombre in eventos]
        puestas = [t for v in valores for t in teclas_de(v)]
        if "evtCast" + nombre not in eventos and not puestas:
            puestas = [accion]          # LoL no la guardo: esta la de fabrica
        teclas[accion] = list(dict.fromkeys(puestas))
    teclas.update(TECLAS_A_MANO)
    return teclas


def mostrar_teclas():
    carpeta = carpeta_config()
    print("\nCarpeta de LoL:", carpeta or "NO ENCONTRADA (ponla en CARPETA_LOL)")
    eventos = leer_eventos(carpeta) if carpeta else {}
    print("\nGuardado en LoL:")
    for nombre in ACCIONES.values():
        for p in LANZAR:
            if p + nombre in eventos:
                print("  %-28s %s" % (p + nombre, eventos[p + nombre]))
    print("\nVoy a usar:")
    for accion, puestas in leer_teclas().items():
        print("  %s -> %s" % (accion, " y ".join(puestas) or "(sin tecla del RK61)"))


# ------------------------------------------------ LoL
class Lector(threading.Thread):
    """Lee la API local oficial de LoL sin parar, aparte del envio al teclado."""

    def __init__(self):
        super().__init__(daemon=True)
        self.datos, self.numero = None, 0       # numero cambia con cada lectura
        # El juego usa un certificado propio de Riot; solo se conecta a este mismo PC
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE

    def run(self):
        con, fallas = None, 0
        while True:
            try:
                if con is None:
                    con = http.client.HTTPSConnection("127.0.0.1", 2999, timeout=2, context=self.ctx)
                con.request("GET", RUTA_LOL)
                r = con.getresponse()
                datos = json.loads(r.read())
                if r.status != 200 or "championStats" not in (datos.get("activePlayer") or {}):
                    raise ValueError("sin partida")
                self.datos, fallas = datos, 0
                self.numero += 1
                time.sleep(LEER_CADA)
            except (OSError, ValueError, AttributeError, http.client.HTTPException):
                if con is not None:
                    con.close()
                con, fallas = None, fallas + 1
                if fallas >= 3:                 # una falla suelta no apaga las luces
                    self.datos = None
                time.sleep(0.05 if fallas < 3 else 1)


class Cliente(threading.Thread):
    """Mira en que pantalla esta el cliente de LoL. Solo lee: no acepta ni elige nada."""

    def __init__(self):
        super().__init__(daemon=True)
        self.fase, self.respuesta, self.mi_turno, self.color = "", "", False, None
        self.resultado = None                       # True gano, False perdio
        self.invitado, self.vivo = 0.0, True        # invitado: hora de la ultima invitacion
        self._con, self._clave, self._vistas, self._alias = None, None, None, None
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE

    def _conectar(self):
        """El cliente deja puerto y clave temporal en 'lockfile'; se usan solo en este PC."""
        carpeta = carpeta_config()
        if not carpeta:
            raise OSError("sin LoL")
        with open(os.path.join(os.path.dirname(carpeta), "lockfile"), encoding="utf-8") as f:
            _, _, puerto, clave, _ = f.read().strip().split(":")
        self._clave = "Basic " + base64.b64encode(("riot:" + clave).encode()).decode()
        self._con = http.client.HTTPSConnection("127.0.0.1", int(puerto), timeout=3, context=self.ctx)

    def _get(self, ruta):
        if self._con is None:
            self._conectar()
        self._con.request("GET", ruta, headers={"Authorization": self._clave})
        r = self._con.getresponse()
        cuerpo = r.read()
        return json.loads(cuerpo) if r.status == 200 and cuerpo else None

    def _seleccion(self):
        sesion = self._get("/lol-champ-select/v1/session") or {}
        yo = sesion.get("localPlayerCellId")
        self.mi_turno = any(a.get("actorCellId") == yo and a.get("isInProgress") and not a.get("completed")
                            for grupo in sesion.get("actions", []) for a in grupo)
        mio = next((x for x in sesion.get("myTeam", []) if x.get("cellId") == yo), {})
        pj = mio.get("championId") or mio.get("championPickIntent") or 0
        if self._alias is None:
            lista = self._get("/lol-game-data/assets/v1/champion-summary.json") or []
            self._alias = {x.get("id"): x.get("alias", "") for x in lista}
        nombre = self._alias.get(pj, "") if pj > 0 else ""
        self.color = color_campeon({"rawChampionName": nombre}) if nombre else None

    def run(self):
        while self.vivo:
            try:
                fase = self._get("/lol-gameflow/v1/gameflow-phase") or "None"
                if fase == "ReadyCheck":
                    self.respuesta = (self._get("/lol-matchmaking/v1/ready-check") or {}).get("playerResponse", "")
                elif fase == "ChampSelect":
                    self._seleccion()
                elif fase in ("None", "Lobby", "Matchmaking"):
                    self.color = None
                    ahora = {x.get("invitationId") for x in self._get("/lol-lobby/v2/received-invitations") or []
                             if x.get("state") == "Pending"}
                    if self._vistas is not None and ahora - self._vistas:
                        self.invitado = time.monotonic()
                    if not ahora:
                        self.invitado = 0.0
                    self._vistas = ahora
                elif fase in ("WaitForStats", "PreEndOfGame", "EndOfGame") and self.resultado is None:
                    for equipo in (self._get("/lol-end-of-game/v1/eog-stats-block") or {}).get("teams", []):
                        if equipo.get("isPlayerTeam") and "isWinningTeam" in equipo:
                            self.resultado = bool(equipo["isWinningTeam"])
                if fase in ("ChampSelect", "GameStart", "InProgress"):
                    self.resultado = None
                self.fase = fase
                time.sleep(2 if fase == "InProgress" else 0.3)
            except (OSError, ValueError, AttributeError, TypeError, http.client.HTTPException):
                if self._con is not None:
                    self._con.close()
                self._con, self.fase, self._vistas = None, "", None
                time.sleep(2)


def escala(color, f):
    return tuple(int(c * max(0.0, min(1.0, f))) for c in color)


def latido(t, periodo, minimo):
    """Sube y baja suave entre minimo y 1; al cuadrado porque el ojo exagera lo tenue."""
    return minimo + (1 - minimo) * (0.5 - 0.5 * math.cos(2 * math.pi * t / periodo)) ** 2


def mezclar(a, b, f):
    return {t: tuple(int(x + (y - x) * f) for x, y in zip(a.get(t, (0, 0, 0)), b[t])) for t in b}


def efecto_menu(c, ahora):
    """Nombre del efecto que toca en el menu de LoL, o '' para el efecto normal del teclado."""
    if c.fase == "ReadyCheck" and "encontrada" not in APAGADOS:
        return {"Accepted": "aceptada", "Declined": "rechazada"}.get(c.respuesta, "encontrada")
    if c.invitado and ahora - c.invitado < 12 and "invitacion" not in APAGADOS:
        return "invitacion"
    if c.fase == "Matchmaking" and "cola" not in APAGADOS:
        return "cola"
    if c.fase in ("GameStart", "InProgress"):
        return "carga" if "carga" not in APAGADOS else ""
    if c.fase == "ChampSelect" and "seleccion" not in APAGADOS:
        return "turno" if c.mi_turno else "seleccion"
    return ""


def demora_carga(nueva=None):
    """Segundos que tardo la ultima carga en este PC (45 si aun no hay). Con 'nueva' la guarda."""
    archivo = os.path.join(os.path.dirname(ARCHIVO_ORDEN), "carga.json")
    try:
        if nueva is None:
            with open(archivo, encoding="utf-8") as f:
                return min(300.0, max(8.0, float(json.load(f))))
        with open(archivo, "w", encoding="utf-8") as f:
            json.dump(round(nueva, 1), f)
    except (OSError, ValueError, TypeError):
        pass
    return 45.0


def avance_carga(t, demora):
    """Estimado: LoL no entrega el porcentaje. Llega a 92% en 'demora' y despues avanza lento."""
    if t < demora:
        return 0.92 * t / demora
    return 0.92 + 0.07 * (1 - math.exp(-(t - demora) / 20))


def cuadro_menu(efecto, color, t):
    """Colores de un efecto del menu, t segundos despues de que empezo."""
    if efecto == "aceptada":
        return todo((0, 255, 60))
    if efecto == "rechazada":
        return todo((120, 0, 0))
    if efecto == "encontrada":          # anillos verdes que salen del centro
        out = {}
        for tecla, (x, y) in LUGAR.items():
            d = math.hypot(x - ANCHO / 2, (y - ALTO // 2) * 1.4) * 15 / ANCHO
            onda = (0.5 + 0.5 * math.cos(2 * math.pi * (d / 8 - t * 0.8))) ** 2
            out[tecla] = tuple(int(a + (b - a) * onda ** 2) for a, b in
                               zip(escala((0, 255, 60), 0.1 + 0.9 * onda), (150, 255, 170)))
        return out
    if efecto == "invitacion":
        return todo(escala((190, 0, 255), latido(t, 1.6, 0.06)))
    if efecto == "cola":                # luz ancha que va y vuelve, un poco inclinada
        centro = ANCHO / 2 - (ANCHO / 2 + 1) * math.cos(2 * math.pi * t / 5)
        return {tecla: escala((0, 110, 255), 0.05 + 0.95 * math.exp(-((x + y * 0.6 - 1.2 - centro) / 2.8) ** 2))
                for tecla, (x, y) in LUGAR.items()}
    base = color or (150, 150, 150)
    if efecto == "carga":               # se llena de izquierda a derecha con el color del PJ
        borde = ANCHO * avance_carga(t, demora_carga())
        punta = 0.6 + 0.4 * latido(t, 1.4, 0)
        out = {}
        for tecla, (x, _) in LUGAR.items():
            lleno = max(0.0, min(1.0, borde - x + 0.5))
            brillo = punta * math.exp(-((x - borde) / 0.8) ** 2)
            relleno = escala(base, 0.05 + 0.65 * lleno)
            out[tecla] = tuple(int(a + (255 - a) * brillo) for a in relleno)
        return out
    return todo(escala(base, latido(t, 1.8, 0.15) if efecto == "turno" else 0.45))


DURACION_FINAL = 6.0


def cuadro_final(gano, t):
    """Victoria: olas doradas y blancas. Derrota: rojo que late y se apaga."""
    if gano:
        out = {}
        for tecla, p in COLUMNA.items():
            ola = 0.5 + 0.5 * math.sin((t * 1.6 - p) * 2 * math.pi)
            color = tuple(int(a + (b - a) * ola ** 3) for a, b in zip((255, 150, 0), (255, 255, 255)))
            out[tecla] = escala(color, 0.25 + 0.75 * ola)
        return out
    return todo(escala((255, 0, 0), (1 - t / DURACION_FINAL) * (0.45 + 0.55 * abs(math.cos(t * 2.2)))))


def mis_nombres(yo):
    nombres = {yo.get("summonerName"), yo.get("riotId"), yo.get("riotIdGameName")}
    nombres |= {n.split("#")[0] for n in nombres if n}
    return {n for n in nombres if n}


def mi_jugador(datos):
    nombres = mis_nombres(datos["activePlayer"])
    for j in datos.get("allPlayers", []):
        if mis_nombres(j) & nombres:
            return j
    return {}


def metas_barras(datos):
    """Cuanto debe mostrar cada barra, de 0 a 1."""
    yo, st = datos["activePlayer"], datos["activePlayer"]["championStats"]
    metas = {"vida": st["currentHealth"] / max(1, st["maxHealth"]), "nivel": yo.get("level", 0) / 18}
    if st.get("resourceMax", 0) > 0:
        metas["mana"] = st["resourceValue"] / st["resourceMax"]
    return metas


def cuadro_base(datos, teclas, barras=None):
    """(colores, teclas con informacion, color del campeon)"""
    barras = barras or metas_barras(datos)
    yo = datos["activePlayer"]
    jugador = mi_jugador(datos)
    campeon = color_campeon(jugador)
    if jugador.get("isDead"):
        return todo(MUERTO), set(TODAS), campeon
    info = {}
    info.update(barra(FILA_VIDA, barras["vida"], color_vida(round(barras["vida"] * 25) / 25)))
    if "mana" in barras:
        info.update(barra(FILA_MANA, barras["mana"], MANA))
    info.update(barra(FILA_NIVEL, barras["nivel"], NIVEL))
    for accion, puestas in teclas.items():
        if accion in ("D", "F"):
            color = HECHIZO
        elif ((yo.get("abilities") or {}).get(accion) or {}).get("abilityLevel", 0) > 0:
            color = ULTI if accion == "R" else HABILIDAD
        else:
            color = SIN_APRENDER
        info.update({t: color for t in puestas})
    colores = todo(tuple(int(c * BRILLO_FONDO) for c in campeon))
    if SEPARAR:
        for fila in FILAS:
            for a, b in zip(fila, fila[1:]):
                if (a in info) != (b in info):
                    colores[b if a in info else a] = (0, 0, 0)
    colores.update(info)
    return colores, set(info), campeon


def parecidos(a, b):
    """True si dos colores tienen casi el mismo tono (el destello no se notaria)."""
    na, nb = [c / max(1, max(a)) for c in a], [c / max(1, max(b)) for c in b]
    return sum(abs(x - y) for x, y in zip(na, nb)) < 0.45


class Ritmo:
    """Cuando se puede mandar el siguiente cuadro en partida.

    Las animaciones salen en rafagas rapidas, pero el promedio queda limitado. Si el teclado
    tarda mas de lo normal (65 ms), baja el ritmo por medio minuto antes de que se cuelgue.
    """

    def __init__(self):
        self.creditos, self.ultimo, self.libre, self.lento = float(RAFAGA), 0.0, 0.0, 0.0

    def puede(self, ahora):
        return ahora >= self.libre

    def mandado(self, inicio, fin):
        self.creditos = min(RAFAGA, self.creditos + (inicio - self.ultimo) / ENTRE_CUADROS) - 1
        self.ultimo = inicio
        if fin - inicio > 0.12:
            if inicio > self.lento:
                avisar("El teclado va lento (%d ms): bajo el ritmo un rato." % ((fin - inicio) * 1000))
            self.lento, self.creditos = fin + 30, 0.0
        if fin < self.lento:
            self.libre = fin + 0.25
        else:
            self.libre = max(inicio + (ENTRE_CUADROS_MENU if self.creditos >= 1 else ENTRE_CUADROS),
                             fin + 0.015)


class Suave:
    """Hace que vida, mana y nivel se deslicen hacia su valor en vez de saltar."""

    def __init__(self):
        self.valores, self.hora = {}, 0.0

    def avanzar(self, metas, ahora):
        paso = 1 - math.exp(-(ahora - self.hora) / 0.12)
        self.hora = ahora
        for k, meta in metas.items():
            v = self.valores.get(k, meta)
            v += (meta - v) * paso
            self.valores[k] = meta if abs(meta - v) < 0.004 else v
        return dict(self.valores)


class Destellos:
    def __init__(self):
        self.activos = {}       # nombre: (inicio, fuerza)

    def lanzar(self, nombre, ahora, fuerza=1.0):
        if nombre in APAGADOS:
            return
        # Si ya estaba encendido lo mantiene, en vez de hacerlo parpadear
        self.activos[nombre] = (ahora, max(fuerza, self.fuerza(nombre, ahora)))

    def fuerza(self, nombre, ahora):
        if nombre not in self.activos:
            return 0.0
        inicio, f = self.activos[nombre]
        return f * max(0.0, 1 - (ahora - inicio) / DESTELLOS[nombre][1])

    def aplicar(self, colores, info, campeon, ahora):
        for nombre, (color, _, donde) in DESTELLOS.items():
            f = self.fuerza(nombre, ahora)
            if f <= 0:
                self.activos.pop(nombre, None)
                continue
            if donde == "fondo" and parecidos(color, campeon):
                color = (255, 255, 255)
            f = round(f * 12) / 12      # pasos: no manda cambios que no se notan
            for t, c in colores.items():
                if donde == "todo" or t not in info:
                    colores[t] = tuple(int(x + (y - x) * f) for x, y in zip(c, color))
        return colores


def destello_de(evento, nombres):
    tipo = evento.get("EventName")
    if tipo == "ChampionKill":
        if evento.get("KillerName") in nombres:
            return "kill"
        if nombres & set(evento.get("Assisters", [])):
            return "asistencia"
    return {"DragonKill": "dragon", "BaronKill": "baron"}.get(tipo)


class Partida:
    """Compara cada lectura con la anterior y lanza los destellos."""

    def __init__(self, datos):
        self.destellos, self.resultado = Destellos(), None
        self.evento = max([e["EventID"] for e in self._eventos(datos)], default=-1)
        self._guardar(datos)

    @staticmethod
    def _eventos(datos):
        return (datos.get("events") or {}).get("Events", [])

    def _guardar(self, datos):
        yo = datos["activePlayer"]
        self.nivel, self.oro = yo.get("level", 0), yo.get("currentGold", 0)
        self.vida = yo["championStats"]["currentHealth"]

    def actualizar(self, datos, ahora):
        yo, st = datos["activePlayer"], datos["activePlayer"]["championStats"]
        perdida = (self.vida - st["currentHealth"]) / max(1, st["maxHealth"])
        if perdida >= DANO_MINIMO:
            self.destellos.lanzar("dano", ahora, min(1.0, 0.5 + perdida * 4))
        if ORO_MINIMO <= yo.get("currentGold", 0) - self.oro <= ORO_MAXIMO:
            self.destellos.lanzar("oro", ahora)
        if yo.get("level", 0) > self.nivel:
            self.destellos.lanzar("nivel", ahora)
        for e in self._eventos(datos):
            if e["EventID"] > self.evento:
                self.evento = e["EventID"]
                if e.get("EventName") == "GameEnd":
                    self.resultado = e.get("Result") == "Win"
                nombre = destello_de(e, mis_nombres(yo))
                if nombre:
                    self.destellos.lanzar(nombre, ahora)
        self._guardar(datos)


def jugar(teclado, seguir=lambda: True, estado=lambda datos, teclas: None, cliente=None):
    avisar("Esperando una partida de LoL...")
    lector = Lector()
    lector.start()
    partida, teclas, releer, visto, antes = None, {}, 0.0, -1, None
    orden, subir, normal, repintar = None, [], 0.0, 0.0
    if cliente is None:
        cliente = Cliente()
        cliente.start()
    ritmo, suave = Ritmo(), Suave()
    efecto, desde, ya_jugo, desde_inicio = "", 0.0, False, False
    previo = ultimo = todo((0, 0, 0))
    libre = 0.0                         # hora desde la que se puede mandar otro cuadro
    final, celebrar = None, False       # final: (gano, inicio); celebrar: falta mostrarlo
    while seguir():
        datos, numero = lector.datos, lector.numero
        ahora = time.monotonic()
        if datos and (datos.get("gameData") or {}).get("gameTime", 99) < 1:
            # Pantalla de carga: ya hay datos, pero la partida no parte
            cliente.color, datos = color_campeon(mi_jugador(datos)), None
        if celebrar and final is None:
            gano = partida.resultado if partida and partida.resultado is not None else cliente.resultado
            if gano is not None:
                celebrar = False
                if "final" not in APAGADOS:
                    final = (gano, ahora)
                avisar("¡Victoria!" if gano else "Derrota.")
        if final:
            if ahora - final[1] < DURACION_FINAL:
                if ahora >= libre:
                    teclado.pintar(cuadro_final(final[0], ahora - final[1]))
                    libre = ahora + ENTRE_CUADROS_MENU
                antes = None
                time.sleep(0.005)
                continue
            final = None
        if datos is None:
            if partida:
                avisar("Partida terminada. Esperando otra...")
                partida, antes, ya_jugo, efecto = None, None, True, ""
                cliente.color = None
                estado(None, teclas)
            nuevo = efecto_menu(cliente, ahora)
            if nuevo != "carga":
                ya_jugo = False
            elif ya_jugo:               # recien termino: no es una carga
                nuevo = ""
            if nuevo != efecto:                 # pasa de un efecto a otro con un fundido
                desde_inicio = nuevo == "carga" and efecto in ("turno", "seleccion")
                efecto, desde, previo = nuevo, ahora, ultimo
            if efecto:
                normal = ahora + 1.5            # un respiro, para no ir y volver
                if ahora >= libre:
                    cuadro = cuadro_menu(efecto, cliente.color, ahora - desde)
                    if ahora - desde < 0.5:
                        cuadro = mezclar(previo, cuadro, (ahora - desde) / 0.5)
                    if cuadro != antes or ahora >= repintar:
                        teclado.pintar(cuadro)
                        libre = ahora + (ENTRE_CUADROS if efecto == "carga" else ENTRE_CUADROS_MENU)
                        antes, ultimo, repintar = cuadro, cuadro, ahora + 5
            elif ahora >= normal:
                (getattr(teclado, "normal", None) or (lambda: volver_a_normal(teclado)))()
                antes, ultimo = None, todo((0, 0, 0))
            time.sleep(0.005)
            continue
        if partida is None:
            partida, antes, releer, visto = Partida(datos), None, 0.0, -1
            celebrar, ritmo, suave = True, Ritmo(), Suave()
            if efecto == "carga":
                if desde_inicio and 5 < ahora - desde < 600:
                    demora_carga(ahora - desde)     # para calibrar la barra la proxima vez
                partida.destellos.lanzar("nivel", ahora)    # barra completa: destello y a jugar
            efecto = ""
            avisar("Partida detectada. Campeon: %s" % mi_jugador(datos).get("championName", "?"))
            orden = Orden(nombre_interno(mi_jugador(datos)))
            if RECOMENDAR:
                orden.start()
            else:
                orden.lista = []        # vacia: por_subir devuelve todas las que se pueden
        if ahora >= releer:             # cada 5 s, por si cambias teclas o cuenta
            nuevas, releer, visto = leer_teclas(), ahora + 5, -1
            antes = None                # y repinta, por si reconectaste el teclado
            if nuevas != teclas:
                teclas = nuevas
                avisar("Teclas: " + "  ".join("%s=%s" % (a, "/".join(t) or "?")
                                              for a, t in teclas.items()))
        if numero != visto:
            partida.actualizar(datos, ahora)
            visto = numero
            # Mientras se baja el orden no parpadea nada
            subir = [] if orden.lista is None or not AVISAR_SUBIR else por_subir(
                datos, mi_jugador(datos), orden.lista)
            estado(datos, teclas)
        if not ritmo.puede(ahora):
            time.sleep(0.004)
            continue
        colores, info, campeon = cuadro_base(datos, teclas, suave.avanzar(metas_barras(datos), ahora))
        cuadro = partida.destellos.aplicar(dict(colores), info, campeon, ahora)
        prendida = int(ahora / PARPADEO_SUBIR) % 2 == 0
        for accion in subir:
            for t in teclas.get(accion, []):
                cuadro[t] = COLOR_SUBIR if prendida else (0, 0, 0)
        if cuadro != antes:             # solo manda cuando algo cambio
            teclado.pintar(cuadro)
            ritmo.mandado(ahora, time.monotonic())
            antes = cuadro
        else:
            time.sleep(0.005)


def main():
    if sys.argv[1:2] == ["teclas"]:
        mostrar_teclas()
        return
    try:
        import hid
    except ImportError:
        sys.exit("Falta la libreria. Ejecuta:  pip install hidapi")
    print("Teclado RK61 (0C45:8016):")
    ruta = buscar(hid)
    modo = sys.argv[1] if len(sys.argv) > 1 else ""
    if modo not in ("minima", "colores", "lol"):
        print("\nEncontrado. No cambie nada. Sigue con:  python luces_rk61.py minima")
        return
    teclado = Teclado(hid, ruta)
    try:
        {"minima": minima, "colores": prueba, "lol": jugar}[modo](teclado)
    except KeyboardInterrupt:
        volver_a_normal(teclado)
        print("\nCerrado. El teclado volvio a su efecto normal.")
    except OSError as e:
        print("\nError con el teclado: %s\nCopiame este mensaje." % e)
    finally:
        teclado.cerrar()


if __name__ == "__main__":
    main()
