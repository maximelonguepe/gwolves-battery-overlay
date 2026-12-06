"""Desktop geometry: screen, work area, taskbar and notification area.

Used to anchor the overlay to a corner, or beside the taskbar clock, instead
of pinning it to raw coordinates that break when the resolution or the
taskbar changes.

Windows only; every helper returns None elsewhere, and the caller falls back
to explicit coordinates.
"""
import ctypes as C
from ctypes import wintypes

ANCHORS = ("custom", "top-left", "top-right", "bottom-left", "bottom-right",
           "tray")

SPI_GETWORKAREA = 0x0030

try:
    _user32 = C.WinDLL("user32")
    _user32.FindWindowW.restype = wintypes.HWND
    _user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    _user32.FindWindowExW.restype = wintypes.HWND
    _user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND,
                                      wintypes.LPCWSTR, wintypes.LPCWSTR]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, C.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT,
                                              C.c_void_p, wintypes.UINT]
    _user32.SystemParametersInfoW.restype = wintypes.BOOL
except (OSError, AttributeError):  # pragma: no cover - non-Windows
    _user32 = None


def _rect(hwnd):
    if not _user32 or not hwnd:
        return None
    r = wintypes.RECT()
    if not _user32.GetWindowRect(hwnd, C.byref(r)):
        return None
    if r.right <= r.left or r.bottom <= r.top:
        return None
    return (r.left, r.top, r.right, r.bottom)


def work_area():
    """Desktop area excluding the taskbar, as (left, top, right, bottom)."""
    if not _user32:
        return None
    r = wintypes.RECT()
    if not _user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, C.byref(r), 0):
        return None
    return (r.left, r.top, r.right, r.bottom)


def taskbar_rect():
    if not _user32:
        return None
    return _rect(_user32.FindWindowW("Shell_TrayWnd", None))


def tray_rect():
    """The notification area, i.e. the tray icons and the clock."""
    if not _user32:
        return None
    tray = _user32.FindWindowW("Shell_TrayWnd", None)
    if not tray:
        return None
    return _rect(_user32.FindWindowExW(tray, None, "TrayNotifyWnd", None))


def anchor_position(anchor, width, height, margin_x, margin_y,
                    screen_width, screen_height):
    """Top-left corner for `anchor`, or None to keep explicit coordinates.

    `screen_width`/`screen_height` come from the toolkit, so the caller does
    not need a second way to measure the display.
    """
    anchor = (anchor or "custom").lower()
    if anchor == "custom" or anchor not in ANCHORS:
        return None

    if anchor == "tray":
        pos = _beside_clock(width, height, margin_x, margin_y,
                            screen_width, screen_height)
    else:
        # Corners use the work area so the overlay does not sit under the
        # taskbar; "tray" is the deliberate exception.
        left, top, right, bottom = (work_area()
                                    or (0, 0, screen_width, screen_height))
        x = (left + margin_x if anchor.endswith("left")
             else right - width - margin_x)
        y = (top + margin_y if anchor.startswith("top")
             else bottom - height - margin_y)
        pos = (x, y)
    return _clamp(pos, width, height, screen_width, screen_height)


def _clamp(pos, width, height, screen_width, screen_height):
    """Keep the window fully on screen.

    A widget can be taller than the taskbar -- the ring easily is -- and
    centring it there would push part of it past the bottom edge.
    """
    x, y = pos
    x = max(0, min(int(x), screen_width - width))
    y = max(0, min(int(y), screen_height - height))
    return x, y


def _beside_clock(width, height, margin_x, margin_y,
                  screen_width, screen_height):
    """Sit on the taskbar, just left of the clock and tray icons."""
    bar = taskbar_rect()
    tray = tray_rect()
    if bar is None:
        # No taskbar found: fall back to the bottom-right of the work area.
        return anchor_position("bottom-right", width, height,
                               margin_x, margin_y,
                               screen_width, screen_height)

    bar_left, bar_top, bar_right, bar_bottom = bar
    # A vertical or top taskbar has no room beside the clock for a wide
    # widget, so only the usual horizontal bar gets the tray treatment.
    if (bar_bottom - bar_top) > (bar_right - bar_left):
        return anchor_position("bottom-right", width, height,
                               margin_x, margin_y,
                               screen_width, screen_height)

    edge = tray[0] if tray else bar_right
    x = edge - width - margin_x
    y = bar_top + ((bar_bottom - bar_top) - height) // 2 + margin_y
    return int(max(bar_left, x)), int(y)


def taskbar_is_light():
    """True when the taskbar uses the light theme.

    Decides the ink of a tray icon: white text is invisible on a light
    taskbar, and black text on a dark one. Defaults to dark, the Windows 11
    default, when the value cannot be read.
    """
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        try:
            value, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
            return bool(value)
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False
