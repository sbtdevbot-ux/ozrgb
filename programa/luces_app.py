"""OzRGB: ventana para las luces reactivas de LoL."""
import collections
import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import colorchooser

import customtkinter as ctk

import luces_rk61 as L
import luces_logo
import luces_teclados as T

if sys.platform == "win32":
    import luces_bandeja

NOMBRE = "OzRGB"
ANTES = (("Gato RGB", "GatoRGB"), ("Luces RK61", "LucesRK61"))      # nombres anteriores y su clave
WINDOWS = sys.platform == "win32"
CARPETA = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~/.config"), NOMBRE)
AJUSTES = os.path.join(CARPETA, "ajustes.json")
INSTALADO = os.path.join(os.environ.get("LOCALAPPDATA") or CARPETA, "Programs", NOMBRE)
DESINSTALAR = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
CLAVE_APPS = DESINSTALAR + r"\OzRGB"
VERSION = "1.2.0"
AVISO_RIOT = ("OzRGB isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games\n"
              "or anyone officially involved in producing or managing Riot Games properties.\nRiot Games, and all associated "
              "properties are trademarks or registered trademarks of Riot Games, Inc.")
CLAVE_INICIO = r"Software\Microsoft\Windows\CurrentVersion\Run"

PANEL, TARJETA, TEXTO, SUAVE = "#14161c", "#1d2029", "#eceef4", "#9298a8"
VERDE, AMBAR, GRIS, ACENTO = "#3ddc97", "#ffb84d", "#5b6072", "#4c7dff"

EFECTOS = [("dano", "Recibir daño"), ("oro", "Farmear"), ("nivel", "Subir de nivel"),
           ("kill", "Kills"), ("asistencia", "Asistencias"), ("dragon", "Dragón"),
           ("baron", "Barón"), ("final", "Victoria o derrota")]
MENU = [("cola", "Buscando partida"), ("encontrada", "Partida encontrada"),
        ("invitacion", "Invitaciones"), ("seleccion", "Elegir campeón"),
        ("carga", "Barra de carga")]
FASES = {"Lobby": "En la sala de LoL", "Matchmaking": "Buscando partida", "ReadyCheck": "¡Partida encontrada!",
         "ChampSelect": "Eligiendo campeón", "GameStart": "Cargando la partida",
         "InProgress": "Cargando la partida", "None": "En el menú de LoL"}
COLORES = [("HABILIDAD", "Habilidades"), ("ULTI", "Ulti"), ("SIN_APRENDER", "Sin aprender"),
           ("HECHIZO", "Hechizos"), ("MANA", "Maná"), ("NIVEL", "Nivel"),
           ("REPOSO", "Color fijo")]

TEXTOS = {"Backspace": "Back", "LShift": "Shift", "RShift": "Shift", "LCtrl": "Ctrl", "RCtrl": "Ctrl",
          "LWin": "Win", "LAlt": "Alt", "RAlt": "Alt", "Space": "", "PrtSc": "Prt", "ScrLk": "Scr",
          "Pause": "Pau", "Home": "Hom", "PgUp": "PU", "PgDn": "PD", "Up": "\u2191", "Down": "\u2193",
          "Left": "\u2190", "Right": "\u2192", "NEnter": "Ent", "Menu": "Men\u00fa"}
TAMANOS = {"Según el teclado": "", "60% (sin F1 a F12)": "60", "TKL (sin numérico)": "tkl",
           "Completo": "completo"}


ORDENES = {"Automático": None, "Normal": False, "Rojo y verde cambiados": True}


def de_la_tienda():
    """True si corre como app de Microsoft Store: ahi Windows instala, actualiza y desinstala."""
    if not WINDOWS:
        return False
    largo = ctypes.c_uint32(0)
    return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(largo), None) != 15700


def a_hex(c):
    return "#%02x%02x%02x" % tuple(c)


def visible(c):
    """Aclara el color para la pantalla: un LED tenue se ve mas fuerte que su numero."""
    return "#%02x%02x%02x" % tuple(int(38 + 217 * (x / 255) ** 0.55) if max(c) else 38 for x in c)


def anotar(texto):
    """Registro de problemas, para poder revisar despues que paso."""
    try:
        with open(os.path.join(CARPETA, "registro.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + texto + "\n")
    except OSError:
        pass


class TecladoVivo:
    """Teclado que se busca solo, aguanta desconexiones y recuerda el ultimo cuadro."""

    def __init__(self):
        self.real, self.cuadro, self.proximo, self.error = None, L.todo((0, 0, 0)), 0.0, ""
        self.envios = collections.deque(maxlen=40)      # (hora, segundos que tomo)
        self.eleccion, self.tamano, self.lista = "Automática", "", []
        self.pedido = self.mostrando = self.forzar = False
        self.bloqueado = False      # dejo de responder: no se le manda nada mas hasta que lo pidas

    @property
    def conectado(self):
        return self.real is not None

    def _abrir(self):
        if time.monotonic() < self.proximo:
            return
        self.proximo = time.monotonic() + 3
        self.lista = T.escanear()
        self.real = T.conectar(self.eleccion)
        if self.real is not None:
            self.error = ""
            L.poner_tope(self.real.tope)
        self.ajustar()

    def ajustar(self):
        """Aplica el tamano elegido, o el que diga la conexion."""
        forma = self.tamano or (self.real.forma if self.real else L.FORMA)
        if forma != L.FORMA:
            L.usar_forma(forma)

    def reconectar(self):
        """Pide buscar de nuevo; lo hace el hilo que le habla al teclado."""
        self.pedido = True

    def _atender(self):
        if self.pedido:
            self.pedido, self.proximo, self.bloqueado, self.error = False, 0.0, False, ""
            self._intentar("normal")
            self.cerrar()
        if self.real is None and not self.bloqueado:
            self._abrir()

    def _intentar(self, que, *args):
        """Llama a la conexion y maneja las fallas. Devuelve True si salio bien."""
        if self.real is None:
            return False
        inicio = time.monotonic()
        try:
            getattr(self.real, que)(*args)
            return True
        except (OSError, ValueError, KeyError) as e:
            tardo = time.monotonic() - inicio
            anotar("Error tras %d ms en %s: %s" % (tardo * 1000, self.real.nombre, e))
            if tardo > 0.3 and isinstance(self.real, T.DIRECTAS):
                self.bloquear("dejó de responder")
            else:                   # se desconecto: se busca de nuevo
                self.error = str(e)
                self.cerrar()
            return False

    def pintar(self, colores):
        self._atender()
        self.cuadro = dict(colores)
        if self.real is None:
            time.sleep(0.05)
            return
        inicio = time.monotonic()
        primero = not self.mostrando
        if not self._intentar("pintar", colores):
            return
        self.mostrando = True
        tardo = time.monotonic() - inicio
        self.envios.append((inicio, tardo))
        if tardo > 0.3 and not primero and isinstance(self.real, T.DIRECTAS):
            anotar("Cuadro lento: %d ms" % (tardo * 1000))
            self.bloquear("respondió muy lento (%d ms)" % (tardo * 1000))

    def ritmo(self):
        """(cambios en el ultimo segundo, ms promedio por envio)"""
        ahora = time.monotonic()
        ultimos = [t for h, t in list(self.envios) if ahora - h < 1]
        return len(ultimos), (1000 * sum(ultimos) / len(ultimos) if ultimos else 0)

    def bloquear(self, motivo):
        self.bloqueado, self.error = True, motivo
        self.cerrar()

    def normal(self):
        self._atender()
        fijo = L.todo(L.REPOSO) if not L.EFECTO_NORMAL else L.todo((0, 0, 0))
        self.cuadro = fijo          # el efecto propio del teclado no se puede dibujar
        if self.mostrando or self.forzar:
            self._intentar("normal", self.forzar)
            self.mostrando = self.forzar = False

    def cerrar(self):
        if self.real is not None:
            try:
                self.real.cerrar()
            except (OSError, ValueError):
                pass
            self.real, self.mostrando = None, False


class Motor(threading.Thread):
    """Un solo hilo le habla al teclado: el juego o la prueba, nunca los dos."""

    def __init__(self, mensajes):
        super().__init__(daemon=True)
        self.teclado, self.mensajes = TecladoVivo(), mensajes
        self.modo, self.vivo = "pausa", True
        self.datos, self.teclas = None, {}
        self.cliente = L.Cliente()
        self.cliente.start()

    def _estado(self, datos, teclas):
        self.datos, self.teclas = datos, teclas

    def run(self):
        while self.vivo:
            try:
                if self.modo == "lol":
                    L.jugar(self.teclado, lambda: self.vivo and self.modo == "lol",
                            self._estado, self.cliente)
                    self.datos = None
                elif self.modo == "prueba":
                    self._prueba()
                    if self.modo == "prueba":
                        self.modo = "lol"
                else:
                    self.teclado.normal()
                    time.sleep(0.1)
            except Exception as e:      # el programa sigue vivo y muestra que paso
                self.mensajes.put("Error: %s" % e)
                self.teclado.cerrar()
                time.sleep(2)
        self.teclado.normal()
        self.teclado.cerrar()

    def _prueba(self):
        def esperar(segundos):
            fin = time.monotonic() + segundos
            while time.monotonic() < fin and self.vivo and self.modo == "prueba":
                time.sleep(0.05)
        for color in ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)):
            self.teclado.pintar(L.todo(color))
            esperar(0.9)
        for paso in range(20, -1, -1):
            if self.modo != "prueba":
                return
            f = paso / 20
            cuadro = L.barra(L.FILA_VIDA, f, L.color_vida(f))
            cuadro.update(L.barra(L.FILA_MANA, f, L.MANA))
            self.teclado.pintar(cuadro)
            esperar(0.15)


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=PANEL)
        self.title(NOMBRE)
        self.resizable(False, False)
        icono = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "icono.ico")
        if WINDOWS and os.path.exists(icono):
            self.icono = icono
            self.after(300, lambda: self.iconbitmap(icono))     # la libreria pone el suyo al partir
        else:
            self.icono = None
        self.mensajes, self.pintado, self.ultimo_pj = queue.Queue(), {}, None
        L.avisar = self.mensajes.put
        os.makedirs(CARPETA, exist_ok=True)
        T.CARPETA = CARPETA
        for nombre, _ in ANTES:
            viejos = os.path.join(os.path.dirname(CARPETA), nombre, "ajustes.json")
            if not os.path.exists(AJUSTES) and os.path.exists(viejos):
                try:
                    shutil.copyfile(viejos, AJUSTES)
                except OSError:
                    pass
        L.ARCHIVO_ORDEN = os.path.join(CARPETA, "orden_habilidades.json")
        self.ordenes, self.bandeja, self.al_reloj, self.explicado = queue.Queue(), None, True, False
        self.motor = Motor(self.mensajes)
        self.cargar()
        self.armar()
        self.update_idletasks()
        libre = self.winfo_screenheight() - 90
        if self.winfo_reqheight() > libre:      # pantallas chicas o con el texto agrandado
            ctk.set_widget_scaling(max(0.6, libre / self.winfo_reqheight()))
        self.protocol("WM_DELETE_WINDOW", self.salir)
        self.motor.modo = "lol"
        self.motor.start()
        if WINDOWS:
            b = luces_bandeja.Bandeja(NOMBRE, icono, self.menu_bandeja, self.ordenes.put)
            b.start()
            b.lista.wait(3)
            if b.visible:       # sin icono no se esconde: quedaria sin forma de volver
                self.bandeja = b
                self.bind("<Unmap>", self.al_minimizar)
        if "--minimizado" in sys.argv:
            self.after(300, self.esconder if self.bandeja else self.iconify)
        self.refrescar()

    # ------------------------------------------------- icono junto al reloj
    def menu_bandeja(self):
        return [("Abrir " + NOMBRE, "abrir"),
                ("Reanudar luces" if self.motor.modo == "pausa" else "Pausar luces", "pausa"), ("Salir", "salir")]

    def al_minimizar(self, evento):
        if evento.widget is self and self.al_reloj:
            self.after(50, lambda: self.state() == "iconic" and self.esconder())

    def esconder(self):
        self.withdraw()
        if not self.explicado and "--minimizado" not in sys.argv:
            self.explicado = True
            self.bandeja.avisar("Sigue funcionando aquí, junto al reloj. Haz clic en el icono para abrirlo.")
            self.guardar()

    def mostrar(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def atender_bandeja(self):
        """Los clics llegan de otro hilo: aqui se cumplen en el de la ventana. True si hay que salir."""
        while not self.ordenes.empty():
            orden = self.ordenes.get()
            if orden == "abrir":
                self.mostrar()
            elif orden == "pausa":
                self.boton.invoke()
            elif orden == "salir":
                self.salir()
                return True
        return False

    # ---------------------------------------------------------------- ajustes
    def cargar(self):
        try:
            with open(AJUSTES, encoding="utf-8") as f:
                a = json.load(f)
            L.BRILLO_FONDO = min(1.0, max(0.0, float(a.get("brillo", L.BRILLO_FONDO))))
            L.poner_fps(float(a.get("fps", L.FPS)))
            if a.get("conexion") in T.CONEXIONES:
                self.motor.teclado.eleccion = a["conexion"]
            if a.get("invertir") in ORDENES.values():
                T.EVision.invertir = a.get("invertir")
            if a.get("tamano") in TAMANOS.values():
                self.motor.teclado.tamano = a["tamano"]
                self.motor.teclado.ajustar()
            self.al_reloj, self.explicado = bool(a.get("al_reloj", True)), bool(a.get("explicado"))
            L.SEPARAR = bool(a.get("separar", L.SEPARAR))
            L.AVISAR_SUBIR = bool(a.get("subir", L.AVISAR_SUBIR))
            L.APAGADOS = {n for n in a.get("apagados", []) if n in L.DESTELLOS or n in dict(MENU) or n == "final"}
            L.EFECTO_NORMAL = int(a.get("efecto", L.EFECTO_NORMAL)) % len(L.EFECTOS_TECLADO)
            for nombre, _ in COLORES:
                if nombre in a.get("colores", {}):
                    setattr(L, nombre, tuple(int(x) for x in a["colores"][nombre])[:3])
            L.COLORES_PROPIOS = {k: tuple(v) for k, v in a.get("campeones", {}).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def guardar(self):
        a = {"brillo": L.BRILLO_FONDO, "fps": L.FPS, "conexion": self.motor.teclado.eleccion,
             "tamano": self.motor.teclado.tamano, "invertir": T.EVision.invertir,
             "al_reloj": self.al_reloj, "explicado": self.explicado, "separar": L.SEPARAR, "subir": L.AVISAR_SUBIR,
             "efecto": L.EFECTO_NORMAL,
             "apagados": sorted(L.APAGADOS), "colores": {n: getattr(L, n) for n, _ in COLORES},
             "campeones": L.COLORES_PROPIOS}
        try:
            with open(AJUSTES, "w", encoding="utf-8") as f:
                json.dump(a, f, indent=1)
        except OSError as e:
            self.mensajes.put("No pude guardar los ajustes: %s" % e)

    # ---------------------------------------------------------------- ventana
    def armar(self):
        letra = "Segoe UI"
        arriba = ctk.CTkFrame(self, fg_color="transparent")
        arriba.pack(fill="x", padx=24, pady=(20, 10))
        ideal = 56 * ctk.ScalingTracker.get_window_scaling(self)
        lado = min(luces_logo.LOGOS, key=lambda n: abs(n - ideal))
        self.logo = tk.PhotoImage(master=self, data=luces_logo.LOGOS[lado])    # guardado: si no, se borra
        tk.Label(arriba, image=self.logo, bg=PANEL, bd=0).pack(side="left", padx=(0, 12))
        ctk.CTkLabel(arriba, text=NOMBRE, font=(letra, 24, "bold"), text_color=TEXTO).pack(side="left")
        self.boton = ctk.CTkButton(arriba, text="Pausar", width=110, height=34, fg_color=ACENTO,
                                   font=(letra, 14, "bold"), command=self.alternar)
        self.boton.pack(side="right")
        ctk.CTkButton(arriba, text="Mi teclado", width=110, height=34, fg_color=TARJETA,
                      hover_color="#2a2e3a", font=(letra, 14), text_color=TEXTO,
                      command=self.ver_teclado).pack(side="right", padx=(0, 10))
        ctk.CTkButton(arriba, text="Probar luces", width=120, height=34, fg_color=TARJETA,
                      hover_color="#2a2e3a", font=(letra, 14), text_color=TEXTO,
                      command=self.probar).pack(side="right", padx=(0, 10))

        estado = ctk.CTkFrame(self, fg_color=TARJETA, corner_radius=12)
        estado.pack(fill="x", padx=24, pady=6)
        self.luz_teclado, self.txt_teclado = self.renglon(estado, letra)
        self.luz_juego, self.txt_juego = self.renglon(estado, letra)

        ritmo = ctk.CTkFrame(estado, fg_color="transparent")
        ritmo.place(relx=1, rely=0.5, x=-18, anchor="e")
        titulo = ctk.CTkFrame(ritmo, fg_color="transparent")
        titulo.pack(fill="x")
        self.txt_fps = ctk.CTkLabel(titulo, text="", font=(letra, 14, "bold"), text_color=TEXTO, height=20)
        self.txt_fps.pack(side="left")
        self.txt_real = ctk.CTkLabel(titulo, text="", font=(letra, 12), text_color=SUAVE, height=20)
        self.txt_real.pack(side="right")
        self.barra_fps = ctk.CTkSlider(ritmo, from_=L.FPS_MINIMO, to=L.FPS_MAXIMO, width=330,
                                       number_of_steps=L.FPS_MAXIMO - L.FPS_MINIMO,
                                       command=self.cambiar_fps)
        self.barra_fps.set(L.FPS)
        self.barra_fps.pack(pady=(4, 2))
        self.txt_aviso = ctk.CTkLabel(ritmo, text="", font=(letra, 12), text_color=SUAVE, height=18)
        self.txt_aviso.pack(anchor="w")
        self.cambiar_fps(L.FPS, guardar=False)

        self.lienzo = tk.Canvas(self, width=864, height=244, bg=TARJETA, highlightthickness=0)
        self.lienzo.pack(padx=24, pady=8)
        self.dibujar()

        abajo = ctk.CTkFrame(self, fg_color="transparent")
        abajo.pack(fill="x", padx=24, pady=(4, 4))
        for i in range(4):
            abajo.grid_columnconfigure(i, weight=1, uniform="c")

        fondo = self.tarjeta(abajo, 0, "Fondo", letra)
        self.txt_brillo = ctk.CTkLabel(fondo, text="", font=(letra, 13), text_color=SUAVE)
        self.txt_brillo.pack(anchor="w", padx=16)
        barra = ctk.CTkSlider(fondo, from_=0, to=1, number_of_steps=20, progress_color=ACENTO,
                              command=self.cambiar_brillo)
        barra.set(L.BRILLO_FONDO)
        barra.pack(fill="x", padx=12, pady=(2, 10))
        self.cambiar_brillo(L.BRILLO_FONDO, guardar=False)
        self.interruptor(fondo, "Separar los grupos", L.SEPARAR, letra,
                         lambda v: setattr(L, "SEPARAR", v))
        self.boton_pj = ctk.CTkButton(fondo, text="Color del campeón", height=32, state="disabled",
                                      fg_color="#2a2e3a", hover_color="#363b4a", font=(letra, 13),
                                      command=self.color_pj)
        self.boton_pj.pack(fill="x", padx=16, pady=(8, 6))
        ctk.CTkLabel(fondo, text="Al salir, volver a (RK61)", font=(letra, 13), text_color=SUAVE).pack(
            anchor="w", padx=16, pady=(6, 0))
        menu = ctk.CTkOptionMenu(fondo, values=L.EFECTOS_TECLADO, command=self.elegir_efecto, height=30,
                                 fg_color="#2a2e3a", button_color="#363b4a", font=(letra, 13))
        menu.set(L.EFECTOS_TECLADO[L.EFECTO_NORMAL])
        menu.pack(fill="x", padx=16, pady=(2, 8))
        if WINDOWS:
            self.interruptor(fondo, "Minimizar junto al reloj", self.al_reloj, letra,
                             lambda v: setattr(self, "al_reloj", v))
        if de_la_tienda():
            ctk.CTkButton(fondo, text="Abrir con Windows...", height=30, fg_color="#2a2e3a",
                          hover_color="#363b4a", font=(letra, 13),
                          command=lambda: os.startfile("ms-settings:startupapps")).pack(fill="x", padx=16, pady=4)
        elif WINDOWS:
            self.interruptor(fondo, "Abrir con Windows", self.con_windows(), letra,
                             self.poner_con_windows, guardar=False)

        efectos = self.tarjeta(abajo, 1, "En partida", letra)
        self.interruptor(efectos, "Subir habilidad", L.AVISAR_SUBIR, letra,
                         lambda v: setattr(L, "AVISAR_SUBIR", v))
        for nombre, texto in EFECTOS:
            self.interruptor(efectos, texto, nombre not in L.APAGADOS, letra,
                             lambda v, n=nombre: (L.APAGADOS.discard if v else L.APAGADOS.add)(n))

        menus = self.tarjeta(abajo, 2, "En el menú", letra)
        for nombre, texto in MENU:
            self.interruptor(menus, texto, nombre not in L.APAGADOS, letra,
                             lambda v, n=nombre: (L.APAGADOS.discard if v else L.APAGADOS.add)(n))

        colores = self.tarjeta(abajo, 3, "Colores", letra)
        for nombre, texto in COLORES:
            linea = ctk.CTkFrame(colores, fg_color="transparent")
            linea.pack(fill="x", padx=16, pady=3)
            ctk.CTkLabel(linea, text=texto, font=(letra, 13), text_color=TEXTO).pack(side="left")
            b = ctk.CTkButton(linea, text="", width=46, height=24, corner_radius=6,
                              fg_color=a_hex(getattr(L, nombre)), hover_color=a_hex(getattr(L, nombre)))
            b.configure(command=lambda n=nombre, t=texto, b=b: self.elegir_color(n, t, b))
            b.pack(side="right")

        self.pie = ctk.CTkLabel(self, text="", font=(letra, 12), text_color=SUAVE, anchor="w")
        self.pie.pack(fill="x", padx=26, pady=(4, 2))
        ctk.CTkLabel(self, text=AVISO_RIOT, font=(letra, 10), text_color=SUAVE, anchor="w", justify="left").pack(fill="x", padx=26, pady=(0, 10))

    def dibujar(self):
        """Dibuja el teclado del tamano que corresponda."""
        self.lienzo.delete("all")
        self.items, self.forma = {}, L.FORMA
        for tecla in L.BORDES:
            self.pintado.pop(tecla, None)
        u, v, m = 840 / L.ANCHO, 220 / L.ALTO, 12
        letra = ("Segoe UI", 10 if L.FORMA == "60" else 9 if L.FORMA == "tkl" else 8, "bold")
        for tecla, (x, y) in list(L.BORDES.items()):
            x, y, ancho = m + x * u, m + y * v, L.ANCHOS.get(tecla, 1) * u
            texto = TEXTOS.get(tecla, tecla[1:] if tecla[0] == "N" and tecla not in ("N", "Num") else tecla)
            self.items[tecla] = (
                self.lienzo.create_rectangle(x + 2, y + 2, x + ancho - 2, y + v - 2, fill="#262626", outline=""),
                self.lienzo.create_text(x + ancho / 2, y + v / 2, text=texto, fill=TEXTO, font=letra))

    def renglon(self, padre, letra):
        f = ctk.CTkFrame(padre, fg_color="transparent")
        f.pack(fill="x", padx=16, pady=7)
        luz = ctk.CTkLabel(f, text="●", font=(letra, 16), text_color=GRIS)
        luz.pack(side="left", padx=(0, 10))
        texto = ctk.CTkLabel(f, text="", font=(letra, 14), text_color=TEXTO, anchor="w")
        texto.pack(side="left")
        return luz, texto

    def tarjeta(self, padre, columna, titulo, letra):
        f = ctk.CTkFrame(padre, fg_color=TARJETA, corner_radius=12)
        f.grid(row=0, column=columna, sticky="nsew", padx=(0 if columna == 0 else 5, 0 if columna == 3 else 5))
        ctk.CTkLabel(f, text=titulo, font=(letra, 15, "bold"), text_color=TEXTO).pack(
            anchor="w", padx=16, pady=(12, 4))
        return f

    def interruptor(self, padre, texto, valor, letra, al_cambiar, guardar=True):
        def cambio():
            al_cambiar(bool(s.get()))
            if guardar:
                self.guardar()
        s = ctk.CTkSwitch(padre, text=texto, font=(letra, 13), text_color=TEXTO,
                          progress_color=ACENTO, command=cambio)
        if valor:
            s.select()
        s.pack(anchor="w", padx=16, pady=4)
        return s

    # ---------------------------------------------------------------- acciones
    def ver_teclado(self):
        """Ventana con lo que encontro el escaner y como conectarse."""
        if getattr(self, "hoja", None) and self.hoja.winfo_exists():
            self.hoja.focus()
            return
        letra, t = "Segoe UI", self.motor.teclado
        h = self.hoja = ctk.CTkToplevel(self, fg_color=PANEL)
        h.title("Mi teclado")
        h.resizable(False, False)
        h.transient(self)
        h.after(200, h.lift)
        if self.icono:
            h.iconbitmap(self.icono)
        ctk.CTkLabel(h, text="Mi teclado", font=(letra, 20, "bold"), text_color=TEXTO).pack(
            anchor="w", padx=22, pady=(18, 6))
        self.txt_lista = ctk.CTkLabel(h, text="", font=(letra, 13), text_color=TEXTO, justify="left",
                                      wraplength=440, fg_color=TARJETA, corner_radius=10, width=476, anchor="w")
        self.txt_lista.pack(padx=22, ipady=10)
        self.txt_consejo = ctk.CTkLabel(h, text="", font=(letra, 13), text_color=AMBAR, justify="left",
                                        wraplength=470, anchor="w")
        self.txt_consejo.pack(fill="x", padx=24, pady=8)
        for texto, valores, actual, al_elegir in (
                ("Conexión", ["Automática", *T.CONEXIONES], t.eleccion, self.elegir_conexion),
                ("Tamaño", list(TAMANOS), next(k for k, v in TAMANOS.items() if v == t.tamano),
                 self.elegir_tamano),
                ("Colores (Redragon)", list(ORDENES),
                 next(k for k, v in ORDENES.items() if v is T.EVision.invertir), self.elegir_orden)):
            linea = ctk.CTkFrame(h, fg_color="transparent")
            linea.pack(fill="x", padx=22, pady=5)
            ctk.CTkLabel(linea, text=texto, font=(letra, 13), text_color=TEXTO).pack(side="left")
            menu = ctk.CTkOptionMenu(linea, values=valores, command=al_elegir, width=230, height=30,
                                     fg_color="#2a2e3a", button_color="#363b4a", font=(letra, 13))
            menu.set(actual)
            menu.pack(side="right")
        linea = ctk.CTkFrame(h, fg_color="transparent")
        linea.pack(fill="x", padx=22, pady=(10, 20))
        ctk.CTkButton(linea, text="Buscar de nuevo", height=34, fg_color=ACENTO, font=(letra, 13, "bold"),
                      command=t.reconectar).pack(side="left")
        self.boton_informe = ctk.CTkButton(linea, text="Copiar informe", height=34, fg_color=TARJETA,
                                           hover_color="#2a2e3a", font=(letra, 13), text_color=TEXTO,
                                           command=self.copiar_informe)
        self.boton_informe.pack(side="right")
        self.pintado.pop("hoja", None)

    def copiar_informe(self):
        t = self.motor.teclado
        self.clipboard_clear()
        self.clipboard_append(T.informe(t.lista, t.real.nombre if t.real else ""))
        self.boton_informe.configure(text="Copiado")
        self.after(1500, lambda: self.boton_informe.winfo_exists() and
                   self.boton_informe.configure(text="Copiar informe"))

    def elegir_conexion(self, v):
        self.motor.teclado.eleccion = v
        self.motor.teclado.reconectar()
        self.guardar()

    def elegir_orden(self, v):
        T.EVision.invertir = ORDENES[v]
        self.guardar()

    def elegir_tamano(self, v):
        self.motor.teclado.tamano = TAMANOS[v]
        self.motor.teclado.reconectar()
        self.guardar()

    def alternar(self):
        t = self.motor.teclado
        if t.bloqueado:
            t.bloqueado, t.error = False, ""
            self.motor.modo = "lol"
        else:
            self.motor.modo = "pausa" if self.motor.modo != "pausa" else "lol"

    def probar(self):
        if not self.motor.teclado.bloqueado:
            self.motor.modo = "prueba"

    def cambiar_fps(self, v, guardar=True):
        L.poner_fps(v)
        if L.FPS <= 5:
            color, aviso = VERDE, "Suave con el teclado, menos fluido"
        elif L.FPS <= 8 or L.FPS_MAXIMO > 12:
            color, aviso = ACENTO, "Equilibrado" if L.FPS <= 12 else "Más fluido"
        else:
            color, aviso = AMBAR, "Más fluido, con más riesgo de que se pegue"
        self.txt_fps.configure(text="FPS de luces: %d" % L.FPS)
        self.barra_fps.configure(progress_color=color, button_color=color, button_hover_color=color)
        self.txt_aviso.configure(text=aviso, text_color=AMBAR if color == AMBAR else SUAVE)
        if guardar:
            self.guardar()

    def cambiar_brillo(self, v, guardar=True):
        L.BRILLO_FONDO = round(float(v), 2)
        self.txt_brillo.configure(text="Brillo: %d%%" % round(L.BRILLO_FONDO * 100))
        if guardar:
            self.guardar()

    def elegir_efecto(self, texto):
        L.EFECTO_NORMAL = L.EFECTOS_TECLADO.index(texto)
        self.motor.teclado.forzar = True    # lo aplica apenas no haya partida
        self.guardar()

    def elegir_color(self, nombre, texto, boton):
        c = colorchooser.askcolor(a_hex(getattr(L, nombre)), title=texto, parent=self)[0]
        if c:
            c = tuple(int(x) for x in c)
            setattr(L, nombre, c)
            boton.configure(fg_color=a_hex(c), hover_color=a_hex(c))
            self.guardar()

    def color_pj(self):
        datos = self.motor.datos
        if not datos:
            return
        j = L.mi_jugador(datos)
        c = colorchooser.askcolor(a_hex(L.color_campeon(j)), title=j.get("championName", ""), parent=self)[0]
        if c:
            L.COLORES_PROPIOS[L.nombre_interno(j)] = tuple(int(x) for x in c)
            self.guardar()

    @staticmethod
    def orden_inicio():
        if getattr(sys, "frozen", False):
            return '"%s" --minimizado' % sys.executable
        return '"%s" "%s" --minimizado' % (sys.executable, os.path.abspath(__file__))

    def con_windows(self):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CLAVE_INICIO) as k:
                return winreg.QueryValueEx(k, NOMBRE)[0] == self.orden_inicio()
        except OSError:
            return False

    def poner_con_windows(self, si):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CLAVE_INICIO, 0, winreg.KEY_SET_VALUE) as k:
                if si:
                    winreg.SetValueEx(k, NOMBRE, 0, winreg.REG_SZ, self.orden_inicio())
                else:
                    winreg.DeleteValue(k, NOMBRE)
        except OSError as e:
            self.mensajes.put("No pude cambiar el inicio con Windows: %s" % e)

    def refrescar(self):
        if self.atender_bandeja():
            return
        m = self.motor
        try:
            while True:
                self.pie.configure(text=self.mensajes.get_nowait())
        except queue.Empty:
            pass
        if time.monotonic() - self.pintado.get("hora_fps", 0) > 0.5:
            self.pintado["hora_fps"] = time.monotonic()
            fps, ms = m.teclado.ritmo()
            real = "ahora %d, envío %d ms" % (fps, ms) if fps else "en reposo" if m.teclado.conectado else ""
            if real != self.pintado.get("real"):
                self.pintado["real"] = real
                self.txt_real.configure(text=real)
        if m.teclado.bloqueado:
            t = (AMBAR, "Luces frenadas: el teclado %s" % m.teclado.error)
        elif m.teclado.conectado:
            t = (VERDE, m.teclado.real.nombre if m.teclado.real else "Conectado")
        else:
            t = (AMBAR if m.modo != "pausa" else GRIS, "Sin conexión con el teclado. Mira Mi teclado")
        datos, pj = m.datos, None
        if m.modo == "pausa":
            j = (GRIS, "En pausa")
        elif m.modo == "prueba":
            j = (ACENTO, "Probando las luces")
        elif datos:
            jugador = L.mi_jugador(datos)
            pj = jugador.get("championName", "?")
            j = (VERDE, "En partida con %s, nivel %s" % (pj, datos["activePlayer"].get("level", "?")))
        else:
            j = (ACENTO, FASES[m.cliente.fase]) if m.cliente.fase in FASES else (AMBAR, "Esperando a que abras LoL")
        nuevo = (t, j, m.modo == "pausa" or m.teclado.bloqueado, pj)
        if nuevo != self.pintado.get("estado"):
            self.pintado["estado"] = nuevo
            self.luz_teclado.configure(text_color=t[0])
            self.txt_teclado.configure(text=t[1])
            self.luz_juego.configure(text_color=j[0])
            self.txt_juego.configure(text=j[1])
            self.boton.configure(text="Reanudar" if nuevo[2] else "Pausar")
            self.boton_pj.configure(state="normal" if pj else "disabled",
                                    text="Color de %s" % pj if pj else "Color del campeón")
        if m.teclado.conectado and self.pintado.get("tope") != L.FPS_MAXIMO:
            self.pintado["tope"] = L.FPS_MAXIMO
            self.barra_fps.configure(to=L.FPS_MAXIMO, number_of_steps=L.FPS_MAXIMO - L.FPS_MINIMO)
            self.barra_fps.set(L.FPS)
            self.cambiar_fps(L.FPS, guardar=False)
        if self.forma != L.FORMA:
            self.dibujar()
        if getattr(self, "hoja", None) and self.hoja.winfo_exists():
            real, lista = m.teclado.real, m.teclado.lista
            texto = "\n".join("%s  (%04X:%04X)" % (x["nombre"] or x["marca"] or "Teclado", x["vid"], x["pid"])
                              for x in lista) or "Ninguno todavía"
            aviso = "Conectado: " + real.nombre if real else T.consejo(lista)
            if (texto, aviso) != self.pintado.get("hoja"):
                self.pintado["hoja"] = (texto, aviso)
                self.txt_lista.configure(text=texto)
                self.txt_consejo.configure(text=aviso, text_color=VERDE if real else AMBAR)
        if self.state() != "iconic":
            cuadro = m.teclado.cuadro
            for tecla, (caja, texto) in self.items.items():
                c = cuadro.get(tecla, (0, 0, 0))
                if self.pintado.get(tecla) != c:
                    self.pintado[tecla] = c
                    v = visible(c)
                    luz = sum(int(v[i:i + 2], 16) * p for i, p in ((1, .3), (3, .59), (5, .11)))
                    self.lienzo.itemconfigure(caja, fill=v)
                    self.lienzo.itemconfigure(texto, fill="#101010" if luz > 140 else TEXTO)
        self.after(50, self.refrescar)

    def salir(self):
        self.motor.vivo = False
        self.motor.join(3)
        if self.bandeja:
            self.bandeja.cerrar()
        self.destroy()


def _acceso_menu(nombre):
    return os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs", nombre + ".lnk")


def _powershell(texto):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", texto],
                          creationflags=0x08000000, capture_output=True, timeout=30).returncode == 0


def instalar():
    """Copia el programa a la carpeta del usuario, sin permisos de administrador."""
    import winreg
    os.makedirs(INSTALADO, exist_ok=True)
    destino = os.path.join(INSTALADO, NOMBRE + ".exe")
    with open(sys.executable, "rb") as de, open(destino, "wb") as a:
        shutil.copyfileobj(de, a, 1 << 20)
    menu = _acceso_menu(NOMBRE)
    _powershell(
        "$s = New-Object -ComObject WScript.Shell; "
        "foreach ($r in @('%s', (Join-Path ([Environment]::GetFolderPath('Desktop')) '%s.lnk'))) { "
        "$l = $s.CreateShortcut($r); $l.TargetPath = '%s'; $l.WorkingDirectory = '%s'; $l.Save() }"
        % tuple(x.replace("'", "''") for x in (menu, NOMBRE, destino, INSTALADO)))
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, CLAVE_APPS) as k:
        for nombre, valor in (("DisplayName", NOMBRE), ("DisplayIcon", destino), ("DisplayVersion", VERSION),
                              ("InstallLocation", INSTALADO),
                              ("UninstallString", '"%s" --desinstalar' % destino)):
            winreg.SetValueEx(k, nombre, 0, winreg.REG_SZ, valor)
        for nombre in ("NoModify", "NoRepair"):
            winreg.SetValueEx(k, nombre, 0, winreg.REG_DWORD, 1)
    if not os.path.exists(menu):
        ctypes.windll.user32.MessageBoxW(
            None, "Quedó instalado, pero Windows no dejó crear los accesos directos.\n\nEstá en:\n" + destino,
            NOMBRE, 0x30)
    for nombre, clave in ANTES:
        quitar(nombre, DESINSTALAR + "\\" + clave)
    return destino


def quitar(nombre, clave_apps):
    """Borra los accesos y el registro de una instalacion, y su .exe si no esta en uso."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CLAVE_INICIO, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, nombre)
    except OSError:
        pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, clave_apps)
    except OSError:
        return          # no estaba instalado
    _powershell("Remove-Item -ErrorAction SilentlyContinue -LiteralPath '%s', "
                "(Join-Path ([Environment]::GetFolderPath('Desktop')) '%s.lnk')"
                % (_acceso_menu(nombre).replace("'", "''"), nombre))
    carpeta = os.path.join(os.path.dirname(INSTALADO), nombre)
    try:
        os.remove(os.path.join(carpeta, nombre + ".exe"))
        os.rmdir(carpeta)
    except OSError:
        pass


def desinstalar():
    """Quita accesos, inicio con Windows, ajustes y el programa."""
    quitar(NOMBRE, CLAVE_APPS)
    shutil.rmtree(CARPETA, ignore_errors=True)
    # El .exe no puede borrarse a si mismo mientras corre: lo hace Windows al cerrarse
    subprocess.Popen('cmd /c ping -n 6 127.0.0.1 >nul & del /q "%s" & rmdir "%s"'
                     % (os.path.join(INSTALADO, NOMBRE + ".exe"), INSTALADO), creationflags=0x08000000,
                     cwd=os.environ.get("TEMP"))


def preguntar_instalar(candado):
    """True si se instalo y hay que abrir la copia instalada."""
    if not WINDOWS or not getattr(sys, "frozen", False) or de_la_tienda():
        return False
    if os.path.normcase(os.path.dirname(sys.executable)) == os.path.normcase(INSTALADO):
        return False
    r = ctypes.windll.user32.MessageBoxW(
        None, "¿Instalar OzRGB en este PC?\n\nSí: queda en el menú Inicio y en el escritorio.\n"
              "No: se abre sin instalar nada.", NOMBRE, 0x23)
    if r == 2:
        sys.exit()
    if r != 6:
        return False
    try:
        destino = instalar()
    except (OSError, subprocess.SubprocessError) as e:
        ctypes.windll.user32.MessageBoxW(None, "No se pudo instalar: %s\n\nLo abro sin instalar." % e, NOMBRE, 0x30)
        return False
    # Limpia lo que PyInstaller deja en el entorno: la copia debe partir de cero
    limpio = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    limpio["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(candado))     # si no, la copia cree que ya esta abierto
    subprocess.Popen([destino], cwd=INSTALADO, env=limpio)
    return True


def main():
    if WINDOWS and "--desinstalar" in sys.argv:
        ctypes.windll.kernel32.CreateMutexW(None, False, "LucesRK61")
        if ctypes.windll.kernel32.GetLastError() == 183:
            ctypes.windll.user32.MessageBoxW(None, "Primero cierra el programa.", NOMBRE, 0x40)
            return
        if ctypes.windll.user32.MessageBoxW(None, "¿Desinstalar OzRGB?", NOMBRE, 0x24) == 6:
            desinstalar()
        return
    if WINDOWS:
        # Una sola copia abierta: dos a la vez se pelearian por el teclado
        candado = ctypes.windll.kernel32.CreateMutexW(None, False, "LucesRK61")
        if ctypes.windll.kernel32.GetLastError() == 183:
            if not luces_bandeja.mostrar_la_abierta():
                ctypes.windll.user32.MessageBoxW(None, "Las luces ya están abiertas en otra ventana.", NOMBRE, 0x40)
            return
        if preguntar_instalar(candado):
            return
    ctk.set_appearance_mode("dark")
    App().mainloop()


if __name__ == "__main__":
    main()
