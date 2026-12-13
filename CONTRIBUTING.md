# Help test or improve Vagrant Story co-op

## Test with a partner

Follow [Play together](README.md#play-together) with two fresh cards. The initial Windows test used two PCSX ReARMed processes on one PC. Separate PCs, latency, controller compatibility and reconnects need reports.

1. Move one player and rotate only their camera. Check both views for the blue partner.
2. Cross a Wine Cellar doorway at different times. Confirm the partner disappears and returns when you meet.
3. With shared damage enabled on both PCs, have only one player hit the Bat in 9/3. Wait for both players to leave targeting mode and compare outcomes. In 9/5, check that only the intended enemy loses HP.
4. Leave and rejoin. Check for a duplicate partner or repeated damage.

[Open an issue](https://github.com/cooptheclassics/vagrant-story-playstation-toolkit/issues/new) with the commit, Windows and Python versions, emulator core version, LAN or VPN, room number, shared damage setting, steps, expected result and what each player saw. Omit session keys, IP addresses, paths and private logs. Never upload games, BIOS files, saves, screenshots, memory dumps, disassembly or decompiled code.

## Send an improvement

Fork the repo and work on a topic branch. Useful tasks include testing packet delay, improving gamepad handling and documenting reproducible problems. Keep original source and synthetic fixtures separate from private inputs. Run the unit tests from the repository root with Python 3.10 or newer. They use loopback UDP and require no disc.

```powershell
python -m unittest discover -s tests -v
```

For the optional two-process integration test use your own files outside the checkout. Adjust both paths.

```powershell
python -m tools.smoke --cue "D:\Games\Vagrant Story (USA).cue" --retroarch "D:\RetroArch"
```

Review the staged files and branch history. Open a pull request describing the player benefit, test results, limitations, provenance and any AI assistance. Keep game content and private research out of the entire branch.
