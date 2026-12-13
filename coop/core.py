"""Small, single-instance libretro frontend for the PCSX ReARMed interpreter."""

import ctypes as C
from pathlib import Path
from tempfile import TemporaryDirectory


P, S, Z, U, I, B = C.c_void_p, C.c_char_p, C.c_size_t, C.c_uint, C.c_int, C.c_bool
_OPTIONS = {
    b"pcsx_rearmed_bios": b"auto",
    b"pcsx_rearmed_drc": b"disabled",
    b"pcsx_rearmed_show_bios_bootlogo": b"disabled",
    b"pcsx_rearmed_memcard1": b"libretro",
    b"pcsx_rearmed_memcard2": b"none",
}
_CARD_SIZE = 128 * 1024


class _Game(C.Structure):
    _fields_ = [("path", S), ("data", P), ("size", Z), ("meta", S)]


class _AV(C.Structure):
    _fields_ = [("geometry", U * 4), ("aspect", C.c_float),
                ("fps", C.c_double), ("sample_rate", C.c_double)]


class _Descriptor(C.Structure):
    _fields_ = [("flags", C.c_uint64), ("ptr", P), ("offset", Z), ("start", Z),
                ("select", Z), ("disconnect", Z), ("length", Z), ("space", S)]


class _Map(C.Structure):
    _fields_ = [("regions", C.POINTER(_Descriptor)), ("count", U)]


def _load(path: Path):
    dll = C.CDLL(str(path))
    for name, result, *args in (
        ("init", None), ("deinit", None), ("run", None),
        ("load_game", B, C.POINTER(_Game)), ("unload_game", None),
        ("get_system_av_info", None, C.POINTER(_AV)),
        ("set_controller_port_device", None, U, U),
        ("get_memory_data", P, U), ("get_memory_size", Z, U),
        ("serialize_size", Z), ("serialize", B, P, Z), ("unserialize", B, P, Z),
    ):
        fn = getattr(dll, "retro_" + name)
        fn.argtypes, fn.restype = args, result
    return dll


def _read_card(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Unsafe memory card path: {path}")
    if not path.exists():
        return None
    if path.stat().st_size == _CARD_SIZE:
        data = path.read_bytes()
        if data.startswith(b"MC"):
            return data
    raise ValueError(f"Refusing to overwrite an unrecognized memory card: {path}")


class Core:
    """Use separate processes and dedicated save folders for the two players."""

    _active = False  # the DLL shares native globals within a process

    def __init__(self, ra: Path, cue: Path, folder: Path, display=None):
        if Core._active:
            raise RuntimeError("Run each PCSX instance in its own process")
        ra, cue, folder = ra.resolve(strict=True), cue.resolve(strict=True), folder.resolve()
        if folder.is_relative_to(ra) or folder.is_relative_to(cue.parent):
            raise ValueError("Choose a player folder outside the RetroArch and disc folders")
        self._system = (ra / "system").resolve(strict=True)
        self._dirs = {9: str(self._system).encode(), 30: str(folder).encode(), 31: str(folder).encode()}
        self._game = _Game(str(cue).encode(), None, 0, None)
        self._path = folder / "vagrant-story.mcr"
        self._saved = _read_card(self._path)
        folder.mkdir(parents=True, exist_ok=True)
        self._dll = _load(ra / "cores" / "pcsx_rearmed_libretro.dll")
        self._display = display
        self._callbacks = []
        self._fault = self._card = self.ram = self.bios = None
        self._initialized = self._loaded = self._interpreter = False
        self._buttons = self._fmt = self._ticks = 0
        Core._active = True
        try:
            self._start()
        except BaseException:
            self.close()
            raise

    def _start(self):
        d = self._dll
        self._bind("environment", self._env, B, U, P)
        self._bind("video_refresh", self._video, None, P, U, U, Z)
        self._bind("audio_sample", self._sample, None, C.c_int16, C.c_int16)
        self._bind("audio_sample_batch", self._audio, Z, P, Z)
        self._bind("input_poll", lambda: None, None)
        self._bind("input_state", self._input, C.c_int16, U, U, U, U)
        d.retro_init()
        self._initialized = True
        self._check()
        self._loaded = d.retro_load_game(C.byref(self._game))
        self._check()
        if not self._loaded:
            raise RuntimeError("PCSX could not load the disc. Check the CUE and BIN paths.")
        if not self._interpreter:
            raise RuntimeError("PCSX did not request the interpreter option")
        if self.bios is None:
            raise RuntimeError(f"Real BIOS required. Check scph5501.bin in {self._system}")
        d.retro_set_controller_port_device(0, 1)
        av = _AV()
        d.retro_get_system_av_info(C.byref(av))
        self._check()
        if not (0 < av.fps < 120 and av.sample_rate == 44100):
            raise RuntimeError("Unsupported PCSX frame or sample rate")
        self.fps = av.fps
        ram = d.retro_get_memory_data(2)
        card = d.retro_get_memory_data(0)
        if not ram or d.retro_get_memory_size(2) != 0x200000:
            raise RuntimeError("Expected 2 MiB of PS1 system RAM")
        if not card or d.retro_get_memory_size(0) != _CARD_SIZE:
            raise RuntimeError("Expected a libretro-managed 128 KiB memory card")
        self.ram = memoryview((C.c_ubyte * 0x200000).from_address(ram)).cast("B")
        if self._saved is not None:
            C.memmove(card, self._saved, _CARD_SIZE)
        self._card = card

    def _bind(self, name, callback, result, *args):
        # Never unwind Python exceptions through native frames. Surface them
        # immediately after libretro gives control back to the frontend.
        @C.CFUNCTYPE(result, *args)
        def guarded(*values):
            if self._fault is None:
                try:
                    return callback(*values)
                except BaseException as exc:
                    self._fault = exc
            return 0 if result is not None else None

        self._callbacks.append(guarded)
        setter = getattr(self._dll, "retro_set_" + name)
        setter.argtypes, setter.restype = [type(guarded)], None
        setter(guarded)

    def _check(self):
        if self._fault is not None:
            raise self._fault

    def _env(self, cmd, ptr):
        if cmd in self._dirs:
            C.cast(ptr, C.POINTER(S))[0] = self._dirs[cmd]
        elif cmd == 10:  # SET_PIXEL_FORMAT
            self._fmt = C.cast(ptr, C.POINTER(I))[0]
            return self._fmt in (0, 1, 2)
        elif cmd == 15:  # GET_VARIABLE
            pair = C.cast(ptr, C.POINTER(S))
            key = pair[0]
            pair[1] = _OPTIONS.get(key)
            if key == b"pcsx_rearmed_drc":
                self._interpreter = True
            return key in _OPTIONS
        elif cmd == 17:  # GET_VARIABLE_UPDATE
            C.cast(ptr, C.POINTER(B))[0] = False
        elif cmd == 0x10024:  # SET_MEMORY_MAPS. Reject silent HLE fallback.
            regions = C.cast(ptr, C.POINTER(_Map))[0]
            for region in regions.regions[:regions.count]:
                if region.start == 0x1FC00000 and region.length == 0x80000 and region.ptr:
                    rom = C.string_at(region.ptr + region.offset, region.length)
                    for path in self._system.glob("*.bin"):
                        if (path.is_file() and path.stat().st_size == len(rom)
                                and path.read_bytes() == rom):
                            self.bios = path.name
                            break
        else:
            return cmd in (11, 16, 35, 37)
        return True

    def _input(self, port, device, index, key):
        return int(port == 0 and device == 1 and index == 0 and key < 16
                   and bool(self._buttons & (1 << key)))

    def _video(self, ptr, width, height, pitch):
        if self._display is not None and ptr:
            self._display.video(ptr, width, height, pitch, self._fmt)

    def _sample(self, left, right):
        pair = (C.c_int16 * 2)(left, right)
        self._audio(C.addressof(pair), 1)

    def _audio(self, ptr, frames):
        if self._display is not None:
            self._display.audio(ptr, frames)
        return frames

    def step(self, buttons: int):
        self._buttons = buttons
        self._dll.retro_run()
        self._check()
        self._ticks += 1
        if self._ticks % 300 == 0:
            self._flush()

    def save_state(self) -> bytes:
        size = self._dll.retro_serialize_size()
        buf = C.create_string_buffer(size)
        if not size or not self._dll.retro_serialize(buf, size):
            raise RuntimeError("PCSX state capture failed")
        self._check()
        return buf.raw

    def load_state(self, data: bytes):
        """For trusted local snapshots from this same build only."""
        if not data or len(data) != self._dll.retro_serialize_size():
            raise ValueError("Wrong PCSX state size")
        if not self._dll.retro_unserialize(data, len(data)):
            raise RuntimeError("PCSX state restore failed")
        self._check()

    def _flush(self):
        data = C.string_at(self._card, _CARD_SIZE)
        if data == self._saved:
            return
        if not data.startswith(b"MC"):
            raise RuntimeError("Refusing to save a damaged memory card")
        with TemporaryDirectory(dir=self._path.parent) as tmp:
            staged = Path(tmp) / self._path.name
            staged.write_bytes(data)
            if _read_card(self._path) != self._saved:
                raise RuntimeError(f"Memory card changed externally: {self._path}")
            staged.replace(self._path)
        self._saved = data

    def close(self):
        if self._dll is None:
            return
        try:
            if self._card:
                self._flush()
        finally:
            if self.ram is not None:
                self.ram.release()
            if self._loaded:
                self._dll.retro_unload_game()
            if self._initialized:
                self._dll.retro_deinit()
            self._callbacks.clear()
            self._dll = None
            Core._active = False
