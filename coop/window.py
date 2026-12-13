"""SDL2 video, queued stereo audio and one digital PS1 pad per process."""

import ctypes as C
from pathlib import Path
import sys


# libretro joypad order: B, Y, Select, Start, directions, A, X, L/R, L2/R2, L3/R3.
_KEYS = (29, 4, 229, 40, 82, 81, 80, 79, 27, 22, 20, 26, 30, 31, 32, 33)
_PAD = (0, 2, 4, 6, 11, 12, 13, 14, 1, 3, 9, 10, None, None, 7, 8)
_FORMATS = (0x15130F02, 0x16161804, 0x15151002)  # RGB555, XRGB8888, RGB565


class _AudioSpec(C.Structure):
    _fields_ = [
        ("freq", C.c_int), ("format", C.c_uint16), ("channels", C.c_uint8),
        ("silence", C.c_uint8), ("samples", C.c_uint16), ("padding", C.c_uint16),
        ("size", C.c_uint32), ("callback", C.c_void_p), ("userdata", C.c_void_p),
    ]


def _load(dll: Path):
    try:
        sdl = C.CDLL(str(dll.resolve()))
    except OSError as exc:
        raise RuntimeError(f"Cannot load {dll}. Supply an SDL2.dll matching Python's architecture.") from exc
    ptr, num, uint, string = C.c_void_p, C.c_int, C.c_uint32, C.c_char_p
    for name, result, *args in (
        ("SetMainReady", None), ("Init", num, uint), ("InitSubSystem", num, uint),
        ("Quit", None), ("GetError", string),
        ("CreateWindow", ptr, string, num, num, num, num, uint),
        ("SetWindowTitle", None, ptr, string), ("DestroyWindow", None, ptr),
        ("CreateRenderer", ptr, ptr, num, uint), ("DestroyRenderer", None, ptr),
        ("RenderSetLogicalSize", num, ptr, num, num),
        ("CreateTexture", ptr, ptr, uint, num, num, num), ("DestroyTexture", None, ptr),
        ("UpdateTexture", num, ptr, ptr, ptr, num), ("RenderClear", num, ptr),
        ("RenderCopy", num, ptr, ptr, ptr, ptr), ("RenderPresent", None, ptr),
        ("PollEvent", num, ptr), ("GetKeyboardState", C.POINTER(C.c_uint8), ptr),
        ("NumJoysticks", num), ("IsGameController", num, num),
        ("GameControllerOpen", ptr, num), ("GameControllerGetAttached", num, ptr),
        ("GameControllerGetButton", C.c_uint8, ptr, num),
        ("GameControllerGetAxis", C.c_int16, ptr, num), ("GameControllerClose", None, ptr),
        ("OpenAudioDevice", uint, string, num, ptr, ptr, num),
        ("PauseAudioDevice", None, uint, num), ("CloseAudioDevice", None, uint),
        ("QueueAudio", num, uint, ptr, uint), ("GetQueuedAudioSize", uint, uint),
        ("ClearQueuedAudio", None, uint),
    ):
        fn = getattr(sdl, "SDL_" + name)
        fn.argtypes, fn.restype = args, result
    return sdl


class Window:
    def __init__(self, dll: Path, title: str, mute: bool):
        s = self.s = _load(dll)
        self.window = self.renderer = self.texture = self.pad = self.shape = None
        self.device = 0
        self.event = (C.c_uint32 * 16)()
        try:
            s.SDL_SetMainReady()
            if s.SDL_Init(0x20 | 0x2000) < 0:  # video + game controller
                raise self._error()
            center = 0x2FFF0000
            self.window = s.SDL_CreateWindow(title.encode(), center, center, 960, 720, 0x20)
            if not self.window:
                raise self._error()
            self.renderer = s.SDL_CreateRenderer(self.window, -1, 0)
            if not self.renderer or s.SDL_RenderSetLogicalSize(self.renderer, 640, 480) < 0:
                raise self._error()
            if not mute:
                spec = _AudioSpec(44100, 0x8010, 2, 0, 1024)  # AUDIO_S16LSB
                if s.SDL_InitSubSystem(0x10) == 0:
                    self.device = s.SDL_OpenAudioDevice(None, 0, C.byref(spec), None, 0)
                if self.device:
                    s.SDL_PauseAudioDevice(self.device, 0)
                else:
                    print(f"{self._error()} (continuing muted)", file=sys.stderr)
        except Exception:
            self.close()
            raise

    def _error(self):
        return RuntimeError("SDL2: " + self.s.SDL_GetError().decode(errors="replace"))

    def buttons(self) -> int:
        s = self.s
        while s.SDL_PollEvent(self.event):
            if self.event[0] == 0x100:  # SDL_QUIT
                return -1
        keys = s.SDL_GetKeyboardState(None)
        if keys[41]:  # Escape
            return -1
        bits = sum(1 << bit for bit, key in enumerate(_KEYS) if keys[key])
        if self.pad and not s.SDL_GameControllerGetAttached(self.pad):
            s.SDL_GameControllerClose(self.pad)
            self.pad = None
        if not self.pad:
            for index in range(s.SDL_NumJoysticks()):
                if s.SDL_IsGameController(index):
                    self.pad = s.SDL_GameControllerOpen(index)
                    if self.pad:
                        break
        if self.pad:
            for bit, button in enumerate(_PAD):
                if button is not None and s.SDL_GameControllerGetButton(self.pad, button):
                    bits |= 1 << bit
            x, y, lt, rt = (s.SDL_GameControllerGetAxis(self.pad, i) for i in (0, 1, 4, 5))
            for bit, axis in ((4, -y), (5, y), (6, -x), (7, x), (12, lt), (13, rt)):
                if axis > 16000:
                    bits |= 1 << bit
        return bits

    def video(self, data: int, width: int, height: int, pitch: int, fmt: int):
        if not data:  # libretro duplicate frame
            return
        s = self.s
        shape = (width, height, fmt)
        if self.shape != shape:
            if fmt not in (0, 1, 2):
                raise ValueError(f"Unsupported libretro pixel format {fmt}")
            texture = s.SDL_CreateTexture(self.renderer, _FORMATS[fmt], 1, width, height)
            if not texture:
                raise self._error()
            if self.texture:
                s.SDL_DestroyTexture(self.texture)
            self.texture, self.shape = texture, shape
        if (s.SDL_UpdateTexture(self.texture, None, data, pitch) < 0
                or s.SDL_RenderClear(self.renderer) < 0
                or s.SDL_RenderCopy(self.renderer, self.texture, None, None) < 0):
            raise self._error()
        s.SDL_RenderPresent(self.renderer)

    def audio(self, data: int, frames: int):
        if not self.device or not data or frames <= 0:
            return
        s = self.s
        if s.SDL_GetQueuedAudioSize(self.device) > 44100 * 4 // 8:  # trim >125 ms
            s.SDL_ClearQueuedAudio(self.device)
        if s.SDL_QueueAudio(self.device, data, frames * 4) < 0:
            raise self._error()

    def status(self, title: str):
        self.s.SDL_SetWindowTitle(self.window, title.encode())

    def close(self):
        s = self.s
        if s is None:
            return
        if self.device:
            s.SDL_CloseAudioDevice(self.device)
        if self.pad:
            s.SDL_GameControllerClose(self.pad)
        if self.texture:
            s.SDL_DestroyTexture(self.texture)
        if self.renderer:
            s.SDL_DestroyRenderer(self.renderer)
        if self.window:
            s.SDL_DestroyWindow(self.window)
        s.SDL_Quit()
        self.s = None
