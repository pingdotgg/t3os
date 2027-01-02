"""Turns Caps Lock of the screen off. desktop_mcp.py runs it before it types or presses keys.

It sets the lock instead of pressing Caps_Lock. Two agents on a shared screen can both see
Caps Lock on, and then a second press turns it on again.
"""

import ctypes
import sys

USE_CORE_KEYBOARD = 0x100  # XkbUseCoreKbd
LOCK_MASK = 1 << 1  # the modifier of Caps Lock


def caps_lock_off() -> None:
    x = ctypes.CDLL("libX11.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    screen = ctypes.c_void_p(x.XOpenDisplay(None))
    if not screen:
        sys.exit("cannot open the screen to turn Caps Lock off")
    if not x.XkbLockModifiers(screen, USE_CORE_KEYBOARD, LOCK_MASK, 0):
        sys.exit("cannot turn Caps Lock off")
    x.XSync(screen, 0)


if __name__ == "__main__":
    caps_lock_off()
