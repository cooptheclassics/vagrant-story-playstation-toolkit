# Vagrant Story Co-op

**Windows field test for two players, USA SLUS-01040.** Each person runs the game on their own PC with their own controls, camera and memory card. A blue copy of the local character shows the other player's movement, facing and pose. Try it in the Wine Cellar with fresh saves.

**Open for testing and improvements.** We need reports from two separate PCs, especially after a disconnect or room change. [Report a test](https://github.com/cooptheclassics/vagrant-story-playstation-toolkit/issues/new) or [contribute a fix](CONTRIBUTING.md). This is an experimental build with two shared encounters. Use fresh cards.

## Play together

Each PC needs 64-bit Python 3.10 or newer on PATH, its own matching USA CUE/BIN, and a portable 64-bit RetroArch folder with `SDL2.dll`, `cores/pcsx_rearmed_libretro.dll` and a real `system/scph5501.bin`. The launcher uses the PCSX ReARMed core directly. Leave RetroArch closed for this game. No pip packages are needed for play.

1. Choose **Code → Download ZIP** on GitHub and extract the entire folder on each PC. Double-click **Start Co-op.cmd**. If asked, enter the full CUE path and the portable RetroArch folder. The launcher checks the disc before booting.
2. Choose **H** on one PC. Share the printed session key privately with the other player. Choose **J** on their PC, enter the host's reachable IPv4 address and paste the key at the hidden prompt. For two copies on one PC, use `127.0.0.1` and give the window you want to control keyboard focus.
3. Answer **Y** on both PCs to test shared damage. Answer **N** for movement only. Use a trusted LAN or private VPN with UDP port 31940 reachable on the host. The link authenticates packets with a session key. It does not encrypt traffic or include a relay.
4. Start **New Game** on both sides. Press Start to skip the opening scenes. Wait until both windows report **Together** in room 9/0. Move away from the identical spawn point to see each other. Turn one camera with Q or W. Each player must go through each door independently.
5. For a quick combat check, keep the starting camera orientation and hold Down + Left through the first two doorways. Wait for the other player in 9/3. Have one player attack the Bat while the other watches. Incoming damage waits until free movement resumes. Esc closes the window. Save in the game before quitting.

The host and guest have separate cards in `local/host/vagrant-story.mcr` and `local/guest/vagrant-story.mcr`. Keep the same role to continue a save. Do not use important saves for this experiment. The original disc, BIOS and RetroArch settings stay in place.

| Keyboard | PlayStation |
| --- | --- |
| Arrows | D-pad |
| Z / X | Cross / Circle |
| A / S | Square / Triangle |
| Enter / Right Shift | Start / Select |
| Q / W | L1 / R1 |
| 1 / 2 | L2 / R2 |

The first SDL-compatible controller uses standard button positions. Its left stick also acts as a D-pad.

## Current limits

- The partner is a visual copy using local assets. It has no collision, independent equipment, enemy targeting or direct interaction with switches. It hides during loading, most menus, different rooms, stale connections and at long distances.
- Shared damage covers the Bat in 9/3 and the two combatants in 9/5. Enemy movement, targeting, healing and attack timing run locally. Damage can arrive after the action ends. Combat in other rooms, drops, inventory, puzzles, cutscenes, flags, revives and saves remain independent.
- Matching room and story progression is up to both players. Join before engaging enemies. Reconnecting starts a new exchange and cannot recover missed fights. The first Wine Cellar rooms were tested on one PC over loopback. Internet latency, separate physical PCs and later chapters still need testing.
- If the window says **Waiting for partner**, check the address, key and UDP reachability. For a disc mismatch, check for a single MODE2/2352 track with BIN SHA-256 `25221d7f8fdb2c4490af12d9e82f0e58bdd6acb43387f9082b3c5e79dfe090c0`. Unsupported memory layouts stop the session before installing a draw hook.

## Command line

Run these commands from the extracted folder, one per PC. Replace the example address with the host's address. Both commands accept `--cue "path to.cue"`, `--retroarch "folder"`, `--port 31940`, `--bind 127.0.0.1` and `--mute`. Use a loopback bind only for local testing. To use an existing private key set `VS_COOP_KEY` in both processes.

```powershell
python play.py --host --shared-damage --cue "D:\Games\Vagrant Story (USA).cue" --retroarch "D:\RetroArch"
python play.py --join 192.168.1.20 --shared-damage --cue "D:\Games\Vagrant Story (USA).cue" --retroarch "D:\RetroArch"
```

Run `python -m tools.smoke` for a headless two-process test on one PC. It starts from temporary blank cards, drives both players, checks room separation and reunion and tests the Bat's defeat. Add `--screens` with Pillow installed to save private PNGs under `local/`. No BIOS, emulator, game data, save or decompilation is included in the kit.
