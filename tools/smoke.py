"""Boot two PS1 instances, test the draw hook over loopback, and share one defeat."""

import argparse
from contextlib import ExitStack
import ctypes
import multiprocessing as mp
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from coop import combat, field
from coop.core import Core
from coop.link import Link
from coop.session import Session
from play import ROOT, paths
from tools.disc import inspect


class Capture:
    """For private test screenshots only. Optional Pillow dependency."""
    def audio(self, ptr, frames):
        pass

    def video(self, ptr, width, height, pitch, fmt):
        self.frame = (width, height, pitch, fmt, ctypes.string_at(ptr, pitch * height))

    def save(self, name):
        from PIL import Image
        w, h, pitch, fmt, data = self.frame
        image = Image.frombytes("RGB", (w, h), data, "raw", ("BGR;15", "BGRX", "BGR;16")[fmt], pitch)
        image.save(ROOT / "local" / (name + ".png"))


def require(condition, description):
    if not condition:
        raise RuntimeError(description)


def exercise(args, folder, link, barrier, guest):
    role = "guest" if guest else "host"
    display = Capture() if args.screens else None
    with ExitStack() as stack:
        stack.callback(link.close)
        core = Core(args.retroarch, args.cue, folder / role, display)
        stack.callback(core.close)
        ram = core.ram
        for i in range(6500):
            core.step(8 if i % 80 < 5 else 0)  # Start through opening scenes
            if field.room(ram) == (9, 0) and field.active(ram):
                break
        else:
            raise RuntimeError("Did not reach Wine Cellar from a blank card")
        for _ in range(110):
            core.step(0)
        print(role, core.bios, "reached 9/0 at", i, flush=True)
        initial = core.save_state()
        game = Session(link, shared_damage=True)
        start = field.Pose.capture(ram).position

        def tick(keys):
            # Deterministic controller inputs. All game state flows over UDP.
            barrier.wait(timeout=60)
            game.tick(ram)
            core.step(keys)

        for frame in range(105):
            tick((0x60 if frame < 21 else 0x800 if 40 <= frame < 62 else 0) if guest else 0)
            if frame in (35, 100) and display:
                display.save(f"{role}-{frame}")
        here = field.Pose.capture(ram).position
        require(game.puppet.visible, "Peer did not appear")
        require((here != start) == guest, "Local movement leaked into partner")
        require(game.peer.pose.position != here, "Actors have identical coordinates")
        require(field.word(ram, field.COPY+0x88), "Peer draw produced no root transform")
        print(role, "local", here, "partner", game.peer.pose.position, flush=True)

        # Restore the local unmodified field checkpoint and enter the next room
        # at different times. No snapshot is transmitted.
        core.load_state(initial)
        game = Session(link, shared_damage=True)
        apart = False
        bat_alive = False
        for frame in range(720):
            offset = 130 if not guest else 0
            tick(0x60 if offset <= frame < offset+500 else 0)
            if game.room and game.peer and game.peer.room != game.room:
                require(not game.puppet.visible, "Partner leaked across rooms")
                apart = True
            if combat.sample(ram):
                bat_alive = True
        print(role, "reunion", game.status(), "bat", bat_alive, "apart", apart, flush=True)
        require(field.room(ram) == (9, 3) and bat_alive, f"{role} missed the Bat")
        require(apart, "Did not observe distinct room IDs")
        require(game.puppet.visible, "Partner did not return in the Bat room")

        # Only the host approaches and attacks. The guest stays near the door.
        for frame in range(640):
            attack = any(t <= frame < t+5 for t in (160, 195, 230, 285, 320, 355))
            keys = 0x60 if frame < 160 else 0x100 if attack else 0
            tick(0 if guest else keys)
            if frame == 100 and display:
                display.save(role + "-bat")
        print(role, "received HP writes", game.applied, "Bat list", hex(field.word(ram, field.ACTOR)),
              "room", field.room(ram), flush=True)
        require(field.room(ram) == (9, 3) and not field.word(ram, field.ACTOR),
                "Bat is still linked after the attack")
        require(not guest or game.applied > 0, "Guest never processed the host's damage")


def guest_process(args, folder, endpoint, key, barrier):
    try:
        exercise(args, folder, Link(("127.0.0.1", 0), endpoint, key), barrier, True)
    except BaseException:
        barrier.abort()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    paths(parser)
    parser.add_argument("--screens", action="store_true", help="Save private PNGs using Pillow")
    args = parser.parse_args()
    inspect(args.cue)
    key = secrets.token_hex(16)
    host = Link(("127.0.0.1", 0), None, key)
    barrier = mp.Barrier(2)
    (ROOT / "local").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / "local") as tmp:
        guest = mp.Process(target=guest_process, args=(args, Path(tmp), host.address, key, barrier))
        guest.start()
        try:
            exercise(args, Path(tmp), host, barrier, False)
        except BaseException:
            barrier.abort()
            raise
        finally:
            guest.join(60)
            if guest.is_alive():
                guest.terminate()
                guest.join()
        require(guest.exitcode == 0, "Guest test failed")
    print("PASS | independent movement, two-way draw, room separation, reunion and shared defeat")


if __name__ == "__main__":
    main()
