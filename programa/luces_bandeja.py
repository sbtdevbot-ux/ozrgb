"""Icono junto al reloj de Windows, sin librerias extra."""
import ctypes
import threading
from ctypes import wintypes as w

CLASE = "OzRGBBandeja"
AVISO, ABRIR = 0x8001, 0x8002       # mensajes propios
AGREGAR, CAMBIAR, QUITAR = 0, 1, 2
RESULTADO = ctypes.c_ssize_t
PROC = ctypes.WINFUNCTYPE(RESULTADO, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class Clase(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", PROC), ("a", ctypes.c_int), ("b", ctypes.c_int),
                ("inst", w.HINSTANCE), ("icono", w.HICON), ("cursor", w.HANDLE), ("fondo", w.HBRUSH),
                ("menu", w.LPCWSTR), ("nombre", w.LPCWSTR)]


class Datos(ctypes.Structure):
    _fields_ = [("largo", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("partes", w.UINT), ("mensaje", w.UINT),
                ("icono", w.HICON), ("texto", w.WCHAR * 128), ("estado", w.DWORD), ("mascara", w.DWORD),
                ("info", w.WCHAR * 256), ("version", w.UINT), ("titulo", w.WCHAR * 64), ("tipo", w.DWORD),
                ("guid", ctypes.c_byte * 16), ("globo", w.HICON)]


def _funciones():
    u, s = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32")
    for f, res, args in (
            (u.DefWindowProcW, RESULTADO, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
            (u.CreateWindowExW, w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 +
             [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]),
            (u.RegisterClassW, w.ATOM, [ctypes.POINTER(Clase)]),
            (u.LoadImageW, w.HANDLE, [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]),
            (u.PostMessageW, w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
            (u.GetMessageW, ctypes.c_int, [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]),
            (u.DispatchMessageW, RESULTADO, [ctypes.POINTER(w.MSG)]),
            (u.FindWindowW, w.HWND, [w.LPCWSTR, w.LPCWSTR]),
            (u.CreatePopupMenu, w.HMENU, []),
            (u.AppendMenuW, w.BOOL, [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]),
            (u.TrackPopupMenu, w.BOOL, [w.HMENU, w.UINT] + [ctypes.c_int] * 3 + [w.HWND, w.LPVOID]),
            (u.DestroyMenu, w.BOOL, [w.HMENU]), (u.SetForegroundWindow, w.BOOL, [w.HWND]),
            (u.DestroyWindow, w.BOOL, [w.HWND]), (u.AllowSetForegroundWindow, w.BOOL, [w.DWORD]),
            (s.Shell_NotifyIconW, w.BOOL, [w.DWORD, ctypes.POINTER(Datos)])):
        f.restype, f.argtypes = res, args
    return u, s


def mostrar_la_abierta():
    """Pide a la copia que ya corre que muestre su ventana. False si no la encuentra."""
    u, _ = _funciones()
    ventana = u.FindWindowW(CLASE, None)
    if not ventana:
        return False
    u.AllowSetForegroundWindow(0xFFFFFFFF)
    return bool(u.PostMessageW(ventana, ABRIR, 0, 0))


class Bandeja(threading.Thread):
    """`menu()` devuelve [(texto, accion)]; `elegir(accion)` se llama desde este hilo."""

    def __init__(self, nombre, icono, menu, elegir):
        super().__init__(daemon=True)
        self.nombre, self.archivo, self.menu, self.elegir = nombre, icono, menu, elegir
        self.lista, self.visible, self.ventana = threading.Event(), False, None

    def run(self):
        self.u, self.s = _funciones()
        try:
            self._crear()
        finally:
            self.lista.set()
        m = w.MSG()
        while self.ventana and self.u.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
            self.u.DispatchMessageW(ctypes.byref(m))

    def _crear(self):
        self.proc = PROC(self._mensaje)         # guardada: si no, Python la borra
        self.clase = Clase(proc=self.proc, nombre=CLASE)
        self.renacer = self.u.RegisterWindowMessageW("TaskbarCreated")
        self.u.RegisterClassW(ctypes.byref(self.clase))
        self.ventana = self.u.CreateWindowExW(0, CLASE, self.nombre, 0, 0, 0, 0, 0, None, None, None, None)
        self.icono = self.u.LoadImageW(None, self.archivo, 1, 0, 0, 0x10 | 0x40)
        if self.ventana:
            self._poner()

    def _datos(self, **mas):
        return Datos(largo=ctypes.sizeof(Datos), hwnd=self.ventana, id=1, partes=7, mensaje=AVISO,
                     icono=self.icono, texto=self.nombre, **mas)

    def _poner(self):
        self.visible = bool(self.s.Shell_NotifyIconW(AGREGAR, ctypes.byref(self._datos())))

    def avisar(self, texto):
        d = self._datos(info=texto, titulo=self.nombre, tipo=1)
        d.partes = 0x17
        self.s.Shell_NotifyIconW(CAMBIAR, ctypes.byref(d))

    def cerrar(self):
        if self.ventana:
            self.s.Shell_NotifyIconW(QUITAR, ctypes.byref(self._datos()))
            self.u.PostMessageW(self.ventana, 0x10, 0, 0)

    def _mensaje(self, hwnd, m, wp, lp):
        if m == ABRIR or (m == AVISO and lp & 0xFFFF == 0x202):     # clic izquierdo
            self.elegir("abrir")
        elif m == AVISO and lp & 0xFFFF == 0x205:                   # clic derecho
            self._desplegar()
        elif m == self.renacer:                                     # se reinicio el Explorador
            self._poner()
        elif m == 2:
            self.u.PostQuitMessage(0)
        else:
            return self.u.DefWindowProcW(hwnd, m, wp, lp)
        return 0

    def _desplegar(self):
        opciones, menu, p = self.menu(), self.u.CreatePopupMenu(), w.POINT()
        for i, (texto, _) in enumerate(opciones, 1):
            self.u.AppendMenuW(menu, 0, i, texto)
        self.u.GetCursorPos(ctypes.byref(p))
        self.u.SetForegroundWindow(self.ventana)
        elegida = self.u.TrackPopupMenu(menu, 0x100 | 0x80 | 0x20, p.x, p.y, 0, self.ventana, None)
        self.u.DestroyMenu(menu)
        if elegida:
            self.elegir(opciones[elegida - 1][1])
