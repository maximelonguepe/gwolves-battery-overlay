"""A real notification-area icon, drawn at runtime.

This is not a window placed over the taskbar: Windows owns the icon and
places it among the others, hides it behind the overflow chevron if the
user says so, and scales it with the display.

The icon is generated for each new reading. There is no image file and no
imaging library: text is rasterised by GDI into a 32-bit DIB, then the
pixels are walked to turn the grey levels GDI produced into an alpha
channel, which is what gives a clean edge over any taskbar colour.
"""
import ctypes as C
from ctypes import wintypes

user32 = C.WinDLL("user32", use_last_error=True)
gdi32 = C.WinDLL("gdi32", use_last_error=True)
shell32 = C.WinDLL("shell32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)

SM_CXSMICON, SM_CYSMICON = 49, 50
WM_DESTROY, WM_COMMAND, WM_USER = 0x0002, 0x0111, 0x0400
WM_TRAY = WM_USER + 20
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
WM_TASKBARCREATED = None  # resolved at runtime

NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x01, 0x02, 0x04
NIF_INFO = 0x10
NOTIFYICON_VERSION_4 = 4

TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x0002, 0x0100
MF_STRING, MF_SEPARATOR, MF_CHECKED = 0x0000, 0x0800, 0x0008

DT_CENTER, DT_VCENTER, DT_SINGLELINE, DT_NOCLIP = 0x1, 0x4, 0x20, 0x100
TRANSPARENT = 1
BI_RGB = 0
DIB_RGB_COLORS = 0
FW_BOLD = 700
ANTIALIASED_QUALITY = 4
DEFAULT_CHARSET = 1


class WNDCLASSEX(C.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT),
                ("lpfnWndProc", C.WINFUNCTYPE(C.c_long, wintypes.HWND,
                                              wintypes.UINT, wintypes.WPARAM,
                                              wintypes.LPARAM)),
                ("cbClsExtra", C.c_int), ("cbWndExtra", C.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class NOTIFYICONDATA(C.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", C.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]


class BITMAPINFOHEADER(C.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class ICONINFO(C.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD),
                ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP),
                ("hbmColor", wintypes.HBITMAP)]


WNDPROC = C.WINFUNCTYPE(C.c_long, wintypes.HWND, wintypes.UINT,
                        wintypes.WPARAM, wintypes.LPARAM)

# Every handle-taking call needs argtypes: ctypes passes a bare Python int
# as a 32-bit C int, which silently truncates a 64-bit HDC or HBITMAP.
user32.DefWindowProcW.restype = C.c_long
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                  wintypes.WPARAM, wintypes.LPARAM]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR,
                                   wintypes.LPCWSTR, wintypes.DWORD,
                                   C.c_int, C.c_int, C.c_int, C.c_int,
                                   wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, C.c_void_p]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, C.c_int,
                             C.POINTER(wintypes.RECT), wintypes.UINT]
user32.CreateIconIndirect.restype = wintypes.HICON
user32.CreateIconIndirect.argtypes = [C.POINTER(ICONINFO)]
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT,
                               C.c_void_p, wintypes.LPCWSTR]
user32.TrackPopupMenu.restype = C.c_int
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, C.c_int,
                                  C.c_int, C.c_int, wintypes.HWND,
                                  C.c_void_p]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.RegisterWindowMessageW.restype = wintypes.UINT

gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC,
                                   C.POINTER(BITMAPINFOHEADER), wintypes.UINT,
                                   C.POINTER(C.c_void_p), wintypes.HANDLE,
                                   wintypes.DWORD]
gdi32.CreateFontW.restype = wintypes.HANDLE
gdi32.CreateFontW.argtypes = [C.c_int] * 8 + [wintypes.DWORD] * 5 + \
                             [wintypes.LPCWSTR]
gdi32.SelectObject.restype = wintypes.HANDLE
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.SetBkMode.argtypes = [wintypes.HDC, C.c_int]
gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
gdi32.GetTextExtentPoint32W.argtypes = [wintypes.HDC, wintypes.LPCWSTR,
                                        C.c_int, C.POINTER(wintypes.SIZE)]
gdi32.CreateBitmap.restype = wintypes.HBITMAP
gdi32.CreateBitmap.argtypes = [C.c_int, C.c_int, wintypes.UINT,
                               wintypes.UINT, C.c_void_p]

shell32.Shell_NotifyIconW.restype = wintypes.BOOL
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD,
                                      C.POINTER(NOTIFYICONDATA)]


def small_icon_size():
    """Notification-area icon size for the current DPI (16 at 100%)."""
    w = user32.GetSystemMetrics(SM_CXSMICON) or 16
    h = user32.GetSystemMetrics(SM_CYSMICON) or 16
    return max(16, w), max(16, h)


def _hex_to_bgr(colour):
    colour = (colour or "#ffffff").lstrip("#")
    r, g, b = (int(colour[i:i + 2], 16) for i in (0, 2, 4))
    return b, g, r


def render_bgra(text, level_colour, width, height, ink="#ffffff",
                ratio=None):
    """Draw the icon and return its raw BGRA pixels, top-down.

    Split out from `make_icon` so the result can be inspected as an image
    instead of being judged at 16 pixels in a taskbar.

    Layout: the reading fills the upper area in the taskbar's own ink
    colour, so it reads like a system icon, and a level bar runs along the
    bottom in the state colour. Colour carries the state, which is the one
    channel that still works at this size -- a charging bolt would be a
    handful of pixels.
    """
    bar_h = max(2, int(round(height / 6.0)))
    gap = 1 if height <= 16 else 2
    text_h = height - bar_h - gap
    # Three digits need every pixel of width; one or two can afford a margin
    # so they do not touch the edges.
    margin = 1 if len(text) <= 2 else 0

    screen_dc = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen_dc)

    header = BITMAPINFOHEADER()
    header.biSize = C.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height          # top-down
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = BI_RGB

    bits = C.c_void_p()
    bitmap = gdi32.CreateDIBSection(dc, C.byref(header), DIB_RGB_COLORS,
                                    C.byref(bits), None, 0)
    old_bitmap = gdi32.SelectObject(dc, bitmap)
    pixels = C.cast(bits, C.POINTER(C.c_ubyte * (width * height * 4))).contents
    C.memset(pixels, 0, width * height * 4)

    # Shrink until it fits the text band, so "100" stays inside a 16px icon.
    chosen = None
    for point in range(text_h + 2, 4, -1):
        font = gdi32.CreateFontW(-point, 0, 0, 0, FW_BOLD, 0, 0, 0,
                                 DEFAULT_CHARSET, 0, 0, ANTIALIASED_QUALITY,
                                 0, "Segoe UI")
        previous = gdi32.SelectObject(dc, font)
        size = wintypes.SIZE()
        gdi32.GetTextExtentPoint32W(dc, text, len(text), C.byref(size))
        if size.cx <= width - margin * 2 and size.cy <= text_h + 2:
            chosen = (font, previous)
            break
        gdi32.SelectObject(dc, previous)
        gdi32.DeleteObject(font)
    if chosen is None:
        font = gdi32.CreateFontW(-5, 0, 0, 0, FW_BOLD, 0, 0, 0,
                                 DEFAULT_CHARSET, 0, 0, ANTIALIASED_QUALITY,
                                 0, "Segoe UI")
        chosen = (font, gdi32.SelectObject(dc, font))

    gdi32.SetBkMode(dc, TRANSPARENT)
    gdi32.SetTextColor(dc, 0x00FFFFFF)
    rect = wintypes.RECT(margin, 0, width - margin, text_h)
    user32.DrawTextW(dc, text, len(text), C.byref(rect),
                     DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOCLIP)

    # GDI cannot write alpha, so the grey it produced becomes the coverage.
    ink_b, ink_g, ink_r = _hex_to_bgr(ink)
    for i in range(0, width * height * 4, 4):
        alpha = pixels[i]
        if alpha:
            pixels[i] = ink_b
            pixels[i + 1] = ink_g
            pixels[i + 2] = ink_r
            pixels[i + 3] = alpha

    out = bytearray(bytes(pixels))

    gdi32.SelectObject(dc, chosen[1])
    gdi32.DeleteObject(chosen[0])
    gdi32.SelectObject(dc, old_bitmap)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(dc)
    user32.ReleaseDC(None, screen_dc)

    _draw_bar(out, width, height, bar_h, level_colour, ink, ratio)
    return bytes(out)


def _put(buf, width, x, y, b, g, r, a):
    i = (y * width + x) * 4
    buf[i], buf[i + 1], buf[i + 2], buf[i + 3] = b, g, r, a


def _draw_bar(buf, width, height, bar_h, level_colour, ink, ratio):
    """Level bar along the bottom: a dim track, filled to `ratio`."""
    top = height - bar_h
    inset = 1
    span = width - inset * 2
    track_b, track_g, track_r = _hex_to_bgr(ink)
    fill_b, fill_g, fill_r = _hex_to_bgr(level_colour)
    filled = (-1 if ratio is None
              else inset + int(round(span * max(0.0, min(1.0, ratio)))) - 1)
    for y in range(top, height):
        for x in range(inset, width - inset):
            if ratio is not None and x <= filled:
                _put(buf, width, x, y, fill_b, fill_g, fill_r, 255)
            else:
                # Keep the empty part visible but quiet.
                _put(buf, width, x, y, track_b, track_g, track_r, 50)


def make_icon(text, level_colour, width, height, ink="#ffffff", ratio=None):
    """Build an HICON with a real alpha channel."""
    data = render_bgra(text, level_colour, width, height, ink, ratio)

    screen_dc = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen_dc)
    header = BITMAPINFOHEADER()
    header.biSize = C.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = BI_RGB
    bits = C.c_void_p()
    bitmap = gdi32.CreateDIBSection(dc, C.byref(header), DIB_RGB_COLORS,
                                    C.byref(bits), None, 0)
    C.memmove(bits, data, len(data))

    mask = gdi32.CreateBitmap(width, height, 1, 1, None)
    info = ICONINFO(True, 0, 0, mask, bitmap)
    icon = user32.CreateIconIndirect(C.byref(info))

    gdi32.DeleteObject(bitmap)
    gdi32.DeleteObject(mask)
    gdi32.DeleteDC(dc)
    user32.ReleaseDC(None, screen_dc)
    return icon


class MSG(C.Structure):
    _fields_ = [("hWnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt_x", wintypes.LONG),
                ("pt_y", wintypes.LONG)]


user32.PeekMessageW.argtypes = [C.POINTER(MSG), wintypes.HWND,
                                wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [C.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [C.POINTER(MSG)]
user32.GetCursorPos.argtypes = [C.POINTER(wintypes.POINT)]

PM_REMOVE = 0x0001


class TrayIcon(object):
    """A notification-area icon driven from the Tk main loop.

    Messages are pumped by `pump()` rather than a thread of its own, so
    menu commands run on the same thread as the UI and no cross-thread Tk
    call is ever needed.
    """

    _CLASS = "GWolvesBatteryTray"

    def __init__(self, tooltip="Mouse battery"):
        self._items = []
        self._commands = {}
        self._icon = None
        self._tooltip = tooltip
        self._added = False
        self._last = None

        global WM_TASKBARCREATED
        WM_TASKBARCREATED = user32.RegisterWindowMessageW("TaskbarCreated")

        self._proc = WNDPROC(self._wndproc)   # kept alive deliberately
        hinst = kernel32.GetModuleHandleW(None)
        cls = WNDCLASSEX()
        cls.cbSize = C.sizeof(WNDCLASSEX)
        cls.lpfnWndProc = self._proc
        cls.hInstance = hinst
        cls.lpszClassName = self._CLASS
        user32.RegisterClassExW(C.byref(cls))   # harmless if already there
        self.hwnd = user32.CreateWindowExW(0, self._CLASS, self._CLASS, 0,
                                           0, 0, 0, 0, None, None, hinst, None)
        if not self.hwnd:
            raise OSError("cannot create the tray helper window")

    # ------------------------------------------------------------ menu

    def set_menu(self, items):
        """items: a list of (label, callback), or None for a separator."""
        self._items = list(items)
        self._commands = {}
        for index, entry in enumerate(self._items, start=1):
            if entry is not None:
                self._commands[index] = entry[1]

    def _show_menu(self):
        menu = user32.CreatePopupMenu()
        for index, entry in enumerate(self._items, start=1):
            if entry is None:
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            else:
                user32.AppendMenuW(menu, MF_STRING, index, entry[0])
        point = wintypes.POINT()
        user32.GetCursorPos(C.byref(point))
        # Required, or the menu will not close when focus moves elsewhere.
        user32.SetForegroundWindow(self.hwnd)
        chosen = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD,
                                       point.x, point.y, 0, self.hwnd, None)
        user32.DestroyMenu(menu)
        callback = self._commands.get(chosen)
        if callback:
            callback()

    # --------------------------------------------------------- plumbing

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            event = lparam & 0xFFFF
            if event in (WM_RBUTTONUP, WM_LBUTTONUP):
                self._show_menu()
            return 0
        if WM_TASKBARCREATED and msg == WM_TASKBARCREATED:
            # Explorer restarted and dropped every icon; put ours back.
            self._added = False
            self._push(NIM_ADD)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _push(self, action):
        data = NOTIFYICONDATA()
        data.cbSize = C.sizeof(NOTIFYICONDATA)
        data.hWnd = self.hwnd
        data.uID = 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = WM_TRAY
        data.hIcon = self._icon or 0
        data.szTip = self._tooltip[:127]
        ok = shell32.Shell_NotifyIconW(action, C.byref(data))
        if ok and action == NIM_ADD:
            self._added = True
            data.uVersion = NOTIFYICON_VERSION_4
            shell32.Shell_NotifyIconW(NIM_SETVERSION, C.byref(data))
        return bool(ok)

    def update(self, text, colour, tooltip, ink="#ffffff", ratio=None):
        """Redraw the icon. Cheap to call: identical state is skipped."""
        state = (text, colour, tooltip, ink, ratio)
        if state == self._last and self._added:
            return
        self._last = state
        self._tooltip = tooltip
        width, height = small_icon_size()
        icon = make_icon(text, colour, width, height, ink, ratio)
        old = self._icon
        self._icon = icon
        self._push(NIM_MODIFY if self._added else NIM_ADD)
        if old:
            user32.DestroyIcon(old)

    def pump(self, budget=20):
        """Drain pending messages. Call regularly from the UI loop."""
        msg = MSG()
        for _ in range(budget):
            if not user32.PeekMessageW(C.byref(msg), None, 0, 0, PM_REMOVE):
                break
            user32.TranslateMessage(C.byref(msg))
            user32.DispatchMessageW(C.byref(msg))

    def close(self):
        if self._added:
            self._push(NIM_DELETE)
            self._added = False
        if self._icon:
            user32.DestroyIcon(self._icon)
            self._icon = None
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
