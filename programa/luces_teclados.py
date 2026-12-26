"""Busca el teclado del PC y le manda colores por la via que corresponda.

Directo: RK61 con chip Sonix y teclados con chip EVision (varios Redragon).
Por el programa de la marca: Razer (Chroma), Logitech (G HUB) y SteelSeries (GG). El resto: OpenRGB con su servidor encendido.
"""
import ctypes
import http.client
import json
import os
import socket
import struct
import sys
import threading
import time

import luces_rk61 as L

try:
    import hid
except ImportError:
    hid = None

NOMBRE = "OzRGB"
MARCAS = {0x1532: "Razer", 0x046D: "Logitech", 0x1038: "SteelSeries", 0x1B1C: "Corsair",
          0x0951: "HyperX", 0x03F0: "HyperX / HP", 0x258A: "Royal Kludge u otra con chip Sinowealth",
          0x0C45: "Royal Kludge, Redragon u otra con chip Sonix", 0x3434: "Keychron",
          0x0B05: "ASUS", 0x320F: "Redragon u otra", 0x2516: "Cooler Master", 0x31E3: "Wooting",
          0x1E7D: "Roccat", 0x048D: "ITE", 0x04D9: "Holtek", 0x1462: "MSI", 0x1044: "Gigabyte",
          0x342D: "Epomaker u otra", 0x3151: "Akko, Attack Shark u otra", 0x05AC: "Apple u otra"}
SERIES = ("blackwidow", "huntsman", "ornata", "cynosa", "deathstalker", "apex", "keyboard", "teclado",
          "g213", "g413", "g512", "g513", "g515", "g613", "g715", "g810", "g815", "g910", "g915", "k70",
          "k95", "k65", "alloy", "draconic", "redragon")
CARPETA = "."           # donde guardar respaldos; la pone el programa


# ------------------------------------------------------------------ escaner
def escanear():
    """Teclados conectados: [{vid, pid, marca, nombre, usos}]. No incluye numeros de serie."""
    vistos = {}
    for d in (hid.enumerate() if hid else []):
        k = (d["vendor_id"], d["product_id"])
        x = vistos.setdefault(k, {"vid": k[0], "pid": k[1], "marca": MARCAS.get(k[0], ""),
                                  "nombre": "", "usos": set()})
        partes = [str(d.get(c) or "").strip() for c in ("manufacturer_string", "product_string")]
        if partes[1].lower().startswith(partes[0].lower()):
            partes[0] = ""          # "Razer Razer BlackWidow"
        x["nombre"] = x["nombre"] or " ".join(p for p in partes if p)
        x["usos"].add((d["usage_page"], d["usage"]))
    lista = [x for x in vistos.values() if (1, 6) in x["usos"]]
    # Primero los que por nombre son teclados: muchos mouse tambien se presentan como teclado
    lista.sort(key=lambda x: not es_teclado(x))
    return lista


def es_teclado(x):
    return (x["vid"], x["pid"]) == (L.VID, L.PID) or x["pid"] in EVision.MODELOS.get(x["vid"], ()) or any(s in x["nombre"].lower() for s in SERIES)


def informe(lista, conexion):
    lineas = ["Informe de OzRGB", "Conexion: " + (conexion or "ninguna")]
    for x in lista:
        usos = " ".join("%04X:%04X" % u for u in sorted(x["usos"]))
        lineas.append("%04X:%04X  %s  [%s]  usos %s" % (x["vid"], x["pid"], x["nombre"] or "sin nombre",
                                                        x["marca"] or "marca desconocida", usos))
    return "\n".join(lineas if lista else lineas + ["No aparece ningun teclado"])


def consejo(lista):
    """Que hacer cuando no hay conexion."""
    vids = [x["vid"] for x in lista if es_teclado(x)] or [x["vid"] for x in lista]
    if 0x1532 in vids:
        return "Es Razer: abre Razer Synapse e instala Chroma Studio o Chroma Connect."
    if 0x1038 in vids:
        return "Es SteelSeries: abre SteelSeries GG con Engine encendido."
    if 0x046D in vids:
        return "Es Logitech: abre G HUB y permite que los juegos controlen la iluminación."
    if 0x258A in vids:
        return ("Este teclado (Redragon, Royal Kludge u otro) usa un chip que todavía no manejo directo: "
                "varios modelos comparten código y una orden equivocada puede dañarlos. Aprieta Copiar "
                "informe y mándalo para agregar el tuyo.")
    if not lista:
        return "No encontré ningún teclado. Conéctalo por cable."
    return ("Este teclado no lo manejo directo. Si OpenRGB lo soporta: ábrelo, ve a SDK Server, "
            "aprieta Start Server y deja este programa abierto.")


# ------------------------------------------------------------------ conexiones
class RK61:
    nombre, forma, tope = "RK61, directo por cable", "60", 12

    def __init__(self):
        ruta = next((d["path"] for d in (hid.enumerate(L.VID, L.PID) if hid else [])
                     if d["interface_number"] == 0), None)
        if ruta is None:
            raise OSError("no hay RK61")
        self.dev = L.Teclado(hid, ruta)

    def pintar(self, colores):
        self.dev.pintar(colores)

    def normal(self, forzar=False):
        self.dev.sucio = self.dev.sucio or forzar
        L.volver_a_normal(self.dev)

    def cerrar(self):
        self.dev.cerrar()


# Codigo USB de cada tecla
_USOS = {0x28: "Enter", 0x29: "Esc", 0x2A: "Backspace", 0x2B: "Tab", 0x2C: "Space", 0x2D: "-", 0x2E: "=",
         0x2F: "[", 0x30: "]", 0x31: "\\", 0x33: ";", 0x34: "'", 0x35: "`", 0x36: ",", 0x37: ".", 0x38: "/",
         0x39: "Caps", 0x46: "PrtSc", 0x47: "ScrLk", 0x48: "Pause", 0x49: "Ins", 0x4A: "Home", 0x4B: "PgUp",
         0x4C: "Del", 0x4D: "End", 0x4E: "PgDn", 0x4F: "Right", 0x50: "Left", 0x51: "Down", 0x52: "Up",
         0x53: "Num", 0x54: "N/", 0x55: "N*", 0x56: "N-", 0x57: "N+", 0x58: "NEnter", 0x62: "N0", 0x63: "N.",
         0x65: "Menu"}
_USOS.update({0x04 + i: c for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")})
_USOS.update({0x1E + i: c for i, c in enumerate("1234567890")})
_USOS.update({0x3A + i: "F%d" % (i + 1) for i in range(12)})
_USOS.update({0x59 + i: "N%d" % (i + 1) for i in range(9)})
_MODIFICADORES = {1: "LCtrl", 2: "LShift", 4: "LAlt", 8: "LWin", 0x10: "RCtrl", 0x20: "RShift", 0x40: "RAlt"}


class EVision:
    """Redragon y otros con chip EVision/Sonix, directo por cable.

    Los colores van solo a la memoria temporal (orden 0x12). Nunca usa la 0x11, que graba en la
    memoria permanente y la gasta. Protocolo segun mitra-bad-apple (MIT) y OpenRGB:
    https://github.com/skylerzzzzzzzzzzzz/mitra-bad-apple
    """
    nombre, forma, tope = "Redragon, directo por cable", "completo", 12
    MODELOS = {0x320F: (0x5000, 0x502A, 0x505B, 0x5064, 0x5078, 0x5084),
               0x0C45: (0x5004, 0x5104, 0x5204, 0x652F, 0x7672, 0x7698, 0x8513, 0x8520)}
    PERMITIDAS = {0x01, 0x02, 0x05, 0x06, 0x12, 0x13}
    invertir = None         # True si el rojo y el verde salen cambiados; None = segun modelo

    def __init__(self):
        d = next((d for v, pids in self.MODELOS.items() for d in (hid.enumerate(v, 0) if hid else [])
                  if d["product_id"] in pids and d["usage_page"] == 0xFF1C), None)
        if d is None:
            raise OSError("no hay teclado EVision")
        self.dev, self.seguro = hid.device(), threading.RLock()
        self.dev.open_path(d["path"])
        self.codigo = "%04X_%04X" % (d["vendor_id"], d["product_id"])
        self.previo, self.original, self.ultimo, self.falla = None, None, 0.0, None
        self.grb = (d["vendor_id"], d["product_id"]) == (0x320F, 0x5000)    # comprobado en ese modelo
        try:
            self.ranuras = self._leer_teclas()
            if len(self.ranuras) < 40:
                raise OSError("no reconozco las teclas de este modelo")
            self._recuperar()
        except (OSError, ValueError):
            self.dev.close()
            raise
        producto = str(d.get("product_string") or "").strip()
        teclas = set(self.ranuras.values())
        if "draconic" in producto.lower() or "F6" not in teclas:
            self.forma = "60"
        else:
            self.forma = "completo" if {"N5", "Num"} <= teclas else "tkl"
        self.nombre = (producto if producto and producto != "USB DEVICE" else "Redragon") + ", directo por cable"

    def _orden(self, orden, lugar=0, datos=b"", largo=None):
        if orden not in self.PERMITIDAS:
            raise ValueError("orden no permitida")
        p = bytearray(64)
        p[0], p[3], p[4] = 4, orden, len(datos) if datos else (largo or 0)
        p[5], p[6] = lugar & 0xFF, lugar >> 8
        p[8:8 + len(datos)] = datos
        suma = sum(p[3:]) & 0xFFFF
        p[1], p[2] = suma & 0xFF, suma >> 8
        with self.seguro:
            if self.dev.write(bytes(p)) < 0:
                raise OSError("el teclado no acepto la orden")
            fin = time.monotonic() + 0.4
            while time.monotonic() < fin:
                r = bytes(self.dev.read(64, 50) or b"")
                if len(r) >= 8 and r[0] == 4 and r[3] == orden and r[5] | r[6] << 8 == lugar:
                    if r[7]:
                        raise OSError("el teclado rechazo la orden %02X (%d)" % (orden, r[7]))
                    return r[8:8 + r[4]]
        raise OSError("el teclado no respondio")

    def _leer(self, lugar, largo):
        out = b""
        while len(out) < largo:
            x = self._orden(0x05, lugar + len(out), largo=min(56, largo - len(out)))
            if not x:
                raise OSError("lectura vacia")
            out += x
        return out[:largo]

    def _leer_teclas(self):
        """{posicion de la luz: tecla}, leido del propio teclado."""
        tabla, out = self._leer(0xC0, 384), {}
        for i in range(128):
            tipo, pagina, valor = tabla[i * 3:i * 3 + 3]
            t = None
            if (tipo, pagina) == (2, 2):
                t = _USOS.get(valor)
            elif (tipo, pagina) == (2, 1):
                t = _MODIFICADORES.get(valor)
            elif tipo == 5:
                t = "Fn"
            if t and t not in out.values():
                out[i] = t
        return out

    def _respaldo(self):
        return os.path.join(CARPETA, "respaldo_%s.json" % self.codigo)

    def _escribir_modo(self, cabecera):
        with self.seguro:
            self._orden(0x01)
            try:
                self._orden(0x06, 0, bytes(cabecera))
            finally:
                self._orden(0x02)

    def _recuperar(self):
        """Si el programa se cerro mal, devuelve el efecto que tenia el teclado."""
        try:
            with open(self._respaldo(), encoding="utf-8") as f:
                previo = bytes(json.load(f))
        except (OSError, ValueError, TypeError):
            return
        if len(previo) == 8 and self._leer(0, 8)[0] == 0x14:
            self._escribir_modo(previo)
        os.remove(self._respaldo())

    def _entrar(self):
        """Pasa al modo de colores por tecla. Se graba una vez al partir y otra al volver."""
        cabecera = bytes(self._leer(0, 8))
        if cabecera[0] != 0x14:
            with open(self._respaldo(), "w", encoding="utf-8") as f:
                json.dump(list(cabecera), f)
            self.original = cabecera
            self._escribir_modo(bytes([0x14]) + cabecera[1:])

    def _mandar(self, datos, todo=False):
        with self.seguro:
            for i in range(0, 384, 56):
                parte = datos[i:i + 56]
                if todo or self.previo is None or self.previo[i:i + 56] != parte:
                    self._orden(0x12, i, parte)
            self.previo, self.ultimo = datos, time.monotonic()

    def _mantener(self, marca):
        """El teclado suelta los colores si no recibe nada: se repite el ultimo cuadro."""
        while self.marca is marca:
            time.sleep(0.03)
            with self.seguro:
                if self.marca is marca and time.monotonic() - self.ultimo > 0.12:
                    try:
                        self._mandar(self.previo, True)
                    except (OSError, ValueError) as e:
                        self.falla, self.marca = e, None

    marca = None

    def pintar(self, colores):
        if self.falla:
            e, self.falla = self.falla, None
            raise OSError(str(e))
        cambiar = self.grb if self.invertir is None else self.invertir
        esc60 = self.forma != "60" and "F1" not in L.TODAS
        datos = bytearray(384)
        for i, t in self.ranuras.items():
            c = colores.get("Esc" if esc60 and t == "`" else t, (0, 0, 0))
            datos[i * 3:i * 3 + 3] = bytes((c[1], c[0], c[2]) if cambiar else c)
        with self.seguro:
            if self.marca is None:
                self._entrar()
                self.previo = None
                self._mandar(bytes(datos), True)
                self.marca = object()
                threading.Thread(target=self._mantener, args=(self.marca,), daemon=True).start()
            else:
                self._mandar(bytes(datos))

    def normal(self, forzar=False):
        with self.seguro:
            if self.marca is None and self.original is None:
                return
            self.marca, self.previo = None, None
            self._orden(0x13)
            if self.original:
                self._escribir_modo(self.original)
                self.original = None
                try:
                    os.remove(self._respaldo())
                except OSError:
                    pass

    def cerrar(self):
        self.marca = None
        with self.seguro:
            self.dev.close()


def _json(host, puerto, metodo, ruta, cuerpo=None, espera=2):
    con = http.client.HTTPConnection(host, puerto, timeout=espera)
    try:
        con.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None,
                    {"Content-Type": "application/json"})
        r = con.getresponse()
        texto = r.read()
        if r.status >= 400:
            raise OSError("respuesta %d" % r.status)
        return json.loads(texto) if texto.strip() else {}
    except (http.client.HTTPException, ValueError) as e:
        raise OSError(str(e))
    finally:
        con.close()


def _celdas(filas):
    """{tecla: (fila, columna)} a partir de (fila, primera columna, teclas)."""
    return {t: (f, c + i) for f, c, teclas in filas for i, t in enumerate(teclas) if t}


FUNCION = ["F%d" % i for i in range(1, 13)]
RAZER = _celdas([
    (0, 1, ["Esc", None, *FUNCION, "PrtSc", "ScrLk", "Pause"]),
    (1, 1, ["`", *"1234567890-=", "Backspace", "Ins", "Home", "PgUp", "Num", "N/", "N*", "N-"]),
    (2, 1, ["Tab", *"QWERTYUIOP[]\\", "Del", "End", "PgDn", "N7", "N8", "N9", "N+"]),
    (3, 1, ["Caps", *"ASDFGHJKL;'", None, "Enter", None, None, None, "N4", "N5", "N6"]),
    (4, 1, ["LShift", None, *"ZXCVBNM,./", None, "RShift", None, "Up", None, "N1", "N2", "N3", "NEnter"]),
    (5, 1, ["LCtrl", "LWin", "LAlt", None, None, None, "Space", None, None, None, "RAlt", "Fn", "Menu",
            "RCtrl", "Left", "Down", "Right", None, "N0", "N."])])


class Razer:
    nombre, forma, tope = "Razer, por Chroma", "completo", 20
    PUERTO = 54235

    def __init__(self):
        _json("localhost", self.PUERTO, "GET", "/razer/chromasdk")
        self.sesion, self.seguro = None, threading.Lock()

    def _abrir(self):
        r = _json("localhost", self.PUERTO, "POST", "/razer/chromasdk", {
            "title": NOMBRE, "description": "Luces reactivas para League of Legends",
            "author": {"name": NOMBRE, "contact": "local"}, "device_supported": ["keyboard"],
            "category": "application"}, 5)
        if "uri" not in r:
            raise OSError("Chroma no abrio la sesion")
        host, _, resto = r["uri"].split("//", 1)[1].partition("/")
        nombre, _, puerto = host.partition(":")
        self.sesion = (nombre, int(puerto or 80), "/" + resto)
        time.sleep(1)               # Chroma demora un poco en tomar el teclado
        threading.Thread(target=self._latir, args=(self.sesion,), daemon=True).start()

    def _latir(self, sesion):
        while self.sesion is sesion:
            try:
                _json(sesion[0], sesion[1], "PUT", sesion[2] + "/heartbeat")
            except OSError:
                pass
            time.sleep(1)

    def pintar(self, colores):
        if self.sesion is None:
            self._abrir()
        grilla = [[0] * 22 for _ in range(6)]
        forma60 = "F1" not in L.TODAS
        for t, (r, g, b) in colores.items():
            if t in RAZER:
                f, c = RAZER["`"] if forma60 and t == "Esc" else RAZER[t]
                grilla[f][c] = r | g << 8 | b << 16
        _json(self.sesion[0], self.sesion[1], "PUT", self.sesion[2] + "/keyboard",
              {"effect": "CHROMA_CUSTOM", "param": grilla})

    def normal(self, forzar=False):
        """Cierra la sesion: Synapse vuelve a poner el efecto de la persona."""
        s, self.sesion = self.sesion, None
        if s:
            _json(s[0], s[1], "DELETE", s[2])

    def cerrar(self):
        try:
            self.normal()
        except OSError:
            pass


class SteelSeries:
    nombre, forma, tope = "SteelSeries, por GG", "completo", 20
    JUEGO = "OZRGB"

    def __init__(self):
        archivo = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "SteelSeries",
                               "SteelSeries Engine 3", "coreProps.json")
        with open(archivo, encoding="utf-8") as f:
            host, puerto = json.load(f)["address"].rsplit(":", 1)
        self.destino, self.lista, self.valor = (host, int(puerto)), False, 0
        self._post("/game_metadata", {"game": self.JUEGO, "game_display_name": NOMBRE, "developer": NOMBRE})

    def _post(self, ruta, cuerpo):
        return _json(*self.destino, "POST", ruta, cuerpo)

    def pintar(self, colores):
        if not self.lista:
            self._post("/bind_game_event", {"game": self.JUEGO, "event": "LUCES", "value_optional": True,
                                            "handlers": [{"device-type": "rgb-per-key-zones", "mode": "bitmap"}]})
            self.lista = True
        mapa = [[0, 0, 0] for _ in range(132)]
        ancho, alto = max(L.ANCHO, 15), L.ALTO
        for t, c in colores.items():
            x, y = L.LUGAR[t] if t in L.LUGAR else (0, 0)
            # la grilla cubre un teclado completo de 22,5 teclas de ancho
            f, col = y + (1 if alto == 5 else 0), min(21, int(x / 22.5 * 22))
            for extra in range(int(L.ANCHOS.get(t, 1)) if ancho else 1):
                corr = col - int(L.ANCHOS.get(t, 1)) // 2 + extra
                if 0 <= corr < 22:
                    mapa[f * 22 + corr] = list(c)
        self.valor = self.valor % 100 + 1
        self._post("/game_event", {"game": self.JUEGO, "event": "LUCES",
                                   "data": {"value": self.valor, "frame": {"bitmap": mapa}}})

    def normal(self, forzar=False):
        if self.lista:
            self._post("/stop_game", {"game": self.JUEGO})
            self.lista = False

    def cerrar(self):
        try:
            self.normal()
        except OSError:
            pass


# Codigos de tecla del SDK de Logitech (scan codes)
LOGI = {"Esc": 0x01, "Backspace": 0x0E, "Tab": 0x0F, "Enter": 0x1C, "LCtrl": 0x1D, "`": 0x29, "LShift": 0x2A,
        "\\": 0x2B, "RShift": 0x36, "N*": 0x37, "LAlt": 0x38, "Space": 0x39, "Caps": 0x3A, "Num": 0x45,
        "ScrLk": 0x46, "N-": 0x4A, "N+": 0x4E, "N0": 0x52, "N.": 0x53, "F11": 0x57, "F12": 0x58,
        "PrtSc": 0x137, "Pause": 0x145, "Ins": 0x152, "Home": 0x147, "PgUp": 0x149, "Del": 0x153,
        "End": 0x14F, "PgDn": 0x151, "Up": 0x148, "Left": 0x14B, "Down": 0x150, "Right": 0x14D,
        "NEnter": 0x11C, "N/": 0x135, "RCtrl": 0x11D, "RAlt": 0x138, "LWin": 0x15B, "Fn": 0x15C, "Menu": 0x15D}
for _inicio, _teclas in ((0x02, [*"1234567890-="]), (0x10, [*"QWERTYUIOP[]"]), (0x1E, [*"ASDFGHJKL;'"]),
                         (0x2C, [*"ZXCVBNM,./"]), (0x3B, FUNCION[:10]), (0x47, ["N7", "N8", "N9"]),
                         (0x4B, ["N4", "N5", "N6"]), (0x4F, ["N1", "N2", "N3"])):
    for _i, _t in enumerate(_teclas):
        LOGI[_t] = _inicio + _i


class Logitech:
    nombre, forma, tope = "Logitech, por G HUB", "completo", 20

    def __init__(self):
        if sys.platform != "win32":
            raise OSError("solo en Windows")
        self.dll, self.activo, self.previo = ctypes.CDLL(self._ruta()), False, {}
        self.dll.LogiLedInit.restype = ctypes.c_bool

    @staticmethod
    def _ruta():
        import winreg
        clave = r"SOFTWARE\Classes\CLSID\{a6519e67-7632-4375-afdf-caa889744403}\ServerBinary"
        rutas = []
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, clave) as k:
                rutas.append(winreg.QueryValueEx(k, "")[0])
        except OSError:
            pass
        programas = os.environ.get("ProgramFiles", r"C:\Program Files")
        rutas += [os.path.join(programas, "LGHUB", "sdks", "sdk_legacy_led_x64.dll"),
                  os.path.join(programas, "Logitech Gaming Software", "SDK", "LED", "x64", "LogitechLed.dll")]
        for r in rutas:
            if os.path.isfile(r):
                return r
        raise OSError("G HUB no esta instalado")

    def pintar(self, colores):
        if not self.activo:
            if not self.dll.LogiLedInit():
                raise OSError("G HUB no respondio")
            time.sleep(1)           # el SDK demora un segundo en quedar listo
            self.dll.LogiLedSetTargetDevice(4)      # teclados con color por tecla
            self.activo, self.previo = True, {}
        esc60 = "F1" not in L.TODAS
        for t, c in colores.items():
            if self.previo.get(t) != c and t in LOGI:
                codigo = LOGI["`"] if esc60 and t == "Esc" else LOGI[t]
                self.dll.LogiLedSetLightingForKeyWithKeyName(codigo, *(round(x * 100 / 255) for x in c))
        self.previo = dict(colores)

    def normal(self, forzar=False):
        if self.activo:
            self.dll.LogiLedShutdown()      # G HUB recupera la iluminacion
            self.activo = False

    def cerrar(self):
        self.normal()


OPENRGB = {"Escape": "Esc", "Backspace": "Backspace", "Tab": "Tab", "Caps Lock": "Caps", "Enter": "Enter",
           "Enter (ISO)": "Enter", "Left Shift": "LShift", "Right Shift": "RShift", "Left Control": "LCtrl",
           "Right Control": "RCtrl", "Left Windows": "LWin", "Left Alt": "LAlt", "Right Alt": "RAlt",
           "Space": "Space", "Menu": "Menu", "Right Fn": "Fn", "Left Fn": "Fn", "\\ (ANSI)": "\\",
           "Print Screen": "PrtSc", "Scroll Lock": "ScrLk", "Pause/Break": "Pause", "Insert": "Ins",
           "Home": "Home", "Page Up": "PgUp", "Delete": "Del", "End": "End", "Page Down": "PgDn",
           "Up Arrow": "Up", "Down Arrow": "Down", "Left Arrow": "Left", "Right Arrow": "Right",
           "Num Lock": "Num", "Number Pad Enter": "NEnter", "+": "=", "=": "="}


class _Lee:
    """Lector del formato binario de OpenRGB."""

    def __init__(self, datos):
        self.d, self.p = datos, 0

    def n(self, f):
        v = struct.unpack_from("<" + f, self.d, self.p)
        self.p += struct.calcsize("<" + f)
        return v[0] if len(v) == 1 else v

    def saltar(self, n):
        self.p += n

    def texto(self):
        largo = self.n("H")
        v = self.d[self.p:self.p + largo]
        self.p += largo
        return v.rstrip(b"\0").decode("utf-8", "replace")


class OpenRGB:
    nombre, forma, tope = "OpenRGB", "completo", 15
    PUERTO = 6742

    def __init__(self):
        self.s = socket.create_connection(("127.0.0.1", self.PUERTO), timeout=2)
        try:
            self.s.settimeout(4)
            self._mandar(0, 40, struct.pack("<I", 3))
            self.version = min(3, struct.unpack("<I", self._esperar(40)[:4])[0])
            self._mandar(0, 50, NOMBRE.encode() + b"\0")
            self._mandar(0, 0)
            cuantos = struct.unpack("<I", self._esperar(0)[:4])[0]
            for i in range(cuantos):
                self._mandar(i, 1, struct.pack("<I", self.version))
                if self._leer(self._esperar(1)):
                    self.indice = i
                    break
            else:
                raise OSError("OpenRGB no ve ningun teclado")
        except (OSError, struct.error) as e:
            self.s.close()
            raise OSError(str(e))
        self.activo = False

    def _mandar(self, equipo, orden, datos=b""):
        self.s.sendall(b"ORGB" + struct.pack("<III", equipo, orden, len(datos)) + datos)

    def _recibir(self, n):
        out = b""
        while len(out) < n:
            x = self.s.recv(n - len(out))
            if not x:
                raise OSError("OpenRGB se cerro")
            out += x
        return out

    def _esperar(self, orden):
        while True:
            _, _, o, largo = struct.unpack("<4sIII", self._recibir(16))
            datos = self._recibir(largo)
            if o == orden:
                return datos

    def _leer(self, datos):
        r = _Lee(datos)
        r.n("I")
        if r.n("i") != 5:           # 5 = teclado
            return False
        titulo = r.texto()
        for _ in range(5 if self.version >= 1 else 4):
            r.texto()
        modos, activo, self.modo, directo = r.n("H"), r.n("i"), None, False
        for m in range(modos):
            inicio = r.p
            directo = r.texto().lower() == "direct" or directo
            r.p += 4 * (12 if self.version >= 3 else 9)
            r.saltar(4 * r.n("H"))
            if m == activo:
                self.modo = struct.pack("<i", m) + datos[inicio:r.p]
        for _ in range(r.n("H")):
            r.texto()
            r.p += 16
            r.saltar(r.n("H"))
        self.teclas = []
        for _ in range(r.n("H")):
            n = r.texto()
            r.p += 4
            n = n[5:] if n.startswith("Key: ") else n
            if n.startswith("Number Pad ") and n not in OPENRGB:
                n = "N" + n[11:]
            self.teclas.append(OPENRGB.get(n, n))
        self.colores = [r.n("I") for _ in range(r.n("H"))]
        if not directo:
            # Sin modo directo cada cambio se graba en la memoria del teclado y la gasta
            raise OSError("este teclado no permite animar colores por OpenRGB")
        self.nombre = titulo + ", por OpenRGB"
        self.forma = "completo" if "Num" in self.teclas else "tkl" if "F1" in self.teclas else "60"
        return True

    def pintar(self, colores):
        self.s.setblocking(False)
        try:
            if not self.s.recv(65536):
                raise OSError("OpenRGB se cerro")
        except (BlockingIOError, InterruptedError):
            pass
        finally:
            self.s.settimeout(4)
        if not self.activo:
            self._mandar(self.indice, 1100)
            self.activo = True
        esc60 = self.forma != "60" and "F1" not in L.TODAS
        lista = []
        for t in self.teclas:
            c = colores.get("Esc" if esc60 and t == "`" else t, (0, 0, 0))
            lista.append(c[0] | c[1] << 8 | c[2] << 16)
        cuerpo = struct.pack("<H%dI" % len(lista), len(lista), *lista)
        self._mandar(self.indice, 1050, struct.pack("<I", len(cuerpo) + 4) + cuerpo)

    def normal(self, forzar=False):
        """Vuelve al modo que tenia el teclado al conectarnos, con sus colores."""
        if not self.activo:
            return
        cuerpo = struct.pack("<H%dI" % len(self.colores), len(self.colores), *self.colores)
        self._mandar(self.indice, 1050, struct.pack("<I", len(cuerpo) + 4) + cuerpo)
        if self.modo:
            self._mandar(self.indice, 1101, struct.pack("<I", len(self.modo) + 4) + self.modo)
        self.activo = False

    def cerrar(self):
        try:
            self.normal()
        except OSError:
            pass
        self.s.close()


CONEXIONES = {"RK61 directo": RK61, "Redragon directo": EVision, "OpenRGB": OpenRGB, "Razer Chroma": Razer,
              "Logitech G HUB": Logitech, "SteelSeries GG": SteelSeries}


DIRECTAS = (RK61, EVision)


def conectar(eleccion="Automática"):
    """Devuelve la primera conexion que funcione, o None."""
    if eleccion in CONEXIONES:
        orden = [CONEXIONES[eleccion]]
    else:
        orden = [RK61, EVision, OpenRGB]
        por_marca = {0x1532: Razer, 0x1038: SteelSeries, 0x046D: Logitech}
        for x in escanear():
            c = por_marca.get(x["vid"])
            if c and c not in orden:
                orden.append(c)
    for clase in orden:
        try:
            return clase()
        except (OSError, ValueError, KeyError, struct.error):
            continue
    return None
