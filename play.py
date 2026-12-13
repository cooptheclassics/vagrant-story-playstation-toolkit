"""Host or join a direct two-player Vagrant Story session on Windows."""

import argparse
from contextlib import ExitStack
from getpass import getpass
import os
from pathlib import Path
import secrets
import time

from coop.core import Core
from coop.link import Link
from coop.session import Session
from coop.window import Window
from tools.disc import inspect

ROOT = Path(__file__).resolve().parent
PSX = ROOT.parent
CUE = PSX / "Vagrant Story (USA)/Vagrant Story (USA).cue"
RA = PSX / "tools/retroarch"


def paths(parser):
    parser.add_argument("--cue", type=Path, default=CUE)
    parser.add_argument("--retroarch", type=Path, default=RA, help="Portable RetroArch directory")


def play(args, key):
    name = "guest" if args.join else "host"
    title = f"Vagrant Story | {name.title()}"
    target = (args.join, args.port) if args.join else None
    with ExitStack() as stack:
        link = Link((args.bind, 0 if target else args.port), target, key)
        stack.callback(link.close)
        window = Window(args.retroarch / "SDL2.dll", title, args.mute)
        stack.callback(window.close)
        core = Core(args.retroarch, args.cue, ROOT / "local" / name, window)
        stack.callback(core.close)
        game = Session(link, args.shared_damage)
        print(f"{title} | {core.bios} | UDP {link.address[0]}:{link.address[1]}")
        print("Esc closes the game. Use the in-game save points for progress.")
        last = None
        due = time.perf_counter()
        while True:
            buttons = window.buttons()
            if buttons < 0:
                break
            game.tick(core.ram)
            status = game.status()
            if status != last:
                window.status(f"{title} | {status}")
                last = status
            core.step(buttons)
            due += 1 / core.fps
            now = time.perf_counter()
            if due > now:
                time.sleep(due - now)
            elif now - due > .1:
                due = now


def prompt(args):
    print("\nVagrant Story | Two-player field test\n")
    print("Each player runs a separate game. The blue character is your partner.")
    print("Two Wine Cellar fights can share damage. Saves stay separate.\n")
    choice = input("Host or join? [H/J] > ").strip().lower()
    if choice in ("j", "join"):
        args.join = input("Host address > ").strip()
        if not args.join:
            raise ValueError("Enter the host's address")
    elif choice in ("h", "host"):
        args.host = True
    else:
        raise ValueError("Choose H to host or J to join")
    args.shared_damage = input("Test shared damage? Both players must opt in [y/N] > ").strip().lower() in ("y", "yes")
    if not args.cue.is_file():
        args.cue = Path(input("Full path to USA CUE > ").strip().strip('"'))
    if not (args.retroarch / "cores/pcsx_rearmed_libretro.dll").is_file():
        args.retroarch = Path(input("Portable RetroArch folder > ").strip().strip('"'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    role = parser.add_mutually_exclusive_group(required=True)
    role.add_argument("--host", action="store_true")
    role.add_argument("--setup", action="store_true", help="Prompt for role and missing file paths")
    role.add_argument("--join", metavar="HOST", help="Host's IPv4 address or DNS name")
    paths(parser)
    parser.add_argument("--bind", default="0.0.0.0", help="Local IPv4 adapter")
    parser.add_argument("--port", type=int, default=31940, help="Host UDP port")
    parser.add_argument("--mute", action="store_true")
    parser.add_argument("--shared-damage", action="store_true", help="Test shared damage in zone 9, maps 3 and 5")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    try:
        if args.setup:
            prompt(args)
        print("Checking the USA disc...")
        inspect(args.cue)
        key = os.environ.get("VS_COOP_KEY")
        if not key and args.host:
            key = secrets.token_urlsafe(18)
            print(f"Give this private session key to the guest\n{key}", flush=True)
        if not key:
            key = getpass("Host's session key (hidden) > ").strip()
        play(args, key)
    except (OSError, RuntimeError, ValueError, EOFError) as exc:
        parser.exit(1, f"Cannot run co-op. {exc}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
