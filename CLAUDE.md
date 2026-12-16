# CLAUDE.md

Guidance for working in this repository.

## What this is

`chovy-gm` is a decompiled, patched build of GameMaker Asset Compiler v1.0.98 targeting the Sony PSP. It compiles a GameMaker 8/8.1 `.exe` or a GameMaker: Studio 1.4 `.project.gmx` project into `game.psp` and packages it (as `_iso_temp\` or a `.ISO` via `umdgenc.exe`) around YoYoGames' PSP runner (`KAROSHI.BIN` or `GREENTECHPLUS.BIN`).

This is Windows-only C#/.NET Framework WinForms software (registry settings, WinForms UI, x86 native dependencies).

## Build

NuGet packages are vendored under `packages/`, so no `nuget restore` is needed. Build from VS2022 or VS2013 MSBuild:

```
MSBuild.exe GMAssetCompiler.sln /p:Configuration=Release /p:Platform=x86
```

- Only `Debug|x86` and `Release|x86` configurations exist (`CHOVY-GM.exe` in `bin\Release\`). There is no test project, CI, or linter config.
- `TargetFrameworkVersion` is `v4.7.2` (bumped from `v4.6.1`, whose VS2022 targeting pack can lack reference DLLs and fail with `MSB3644`).

## Running & Runtime Layout

`CHOVY-GM.exe` expects these gitignored runtime directories/tools in `Application.StartupPath` (`bin\Release\`):

- `RUNNER\` — PSP template (`PSP_GAME\SYSDIR\{KAROSHI,GREENTECHPLUS}.BIN`, `PARAM.SFO`, etc.). Required alongside `IMG\ICON0.PNG` (144×80) and `IMG\PIC0.PNG` for the GUI **Build** button to enable.
- `RUNNER_DECRYPTED\` — opt-in decrypted runners for PPSSPP/CFW testing (`KAROSHI_GMS14PATCHED.BIN`, `KAROSHI_GM81PATCHED.BIN`, `KAROSHI.BIN`, `GREENTECHPLUS.BIN`). Missing files warn and fall back cleanly.
- Native DLLs & external tools: `squish.dll`, `PVRTexLib.dll`, `msvcr90.dll` (DXT texture compression), `umdgenc.exe` (packs `.ISO`; optional, skips `.ISO` cleanly if absent), `at3tool.exe` (WAV → `.at3`), `fluidsynth.exe` + `gm.sf2` + GLib/FluidSynth DLLs (MIDI → WAV).

**GUI mode** opens `ChovyUI` (settings persisted in `HKCU\Software\CHOVYProject\Chovy-GM`) plus a "CHOVY-GM Build Log" console (`AllocConsole()`):
- **Use patched decrypted runner** (`checked` by default): overwrites staged `EBOOT.BIN` via `ChovyUI.StageDecryptedEbootForTesting` (`KAROSHI_GMS14PATCHED.BIN` for GMS1.4, `KAROSHI_GM81PATCHED.BIN` fallback `KAROSHI.BIN` for GM8.1, unpatched `GREENTECHPLUS.BIN` if GreenTechPlus is selected). Untick for Sony-encrypted retail/Chovy-Sign builds.
- **Build as PSP .ISO file (requires umdgenc.exe)** (`unchecked` by default): prompts with Save As / folder picker; when checked, `umdgenc.exe` packs `<name>.ISO` and removes `_iso_temp\`.

**Headless CLI mode** (skips WinForms and end-of-run `ReadKey`):

```
CHOVY-GM.exe --headless <gm81.exe|project.gmx> <output dir> <RUNNER template dir> [titleID] [gm81|gms14] [--decrypt-eboot] [--iso]
```

Default `titleID` is `TEST00000`. `--decrypt-eboot` stages the target-appropriate decrypted runner; `--iso` packs `.ISO` via `umdgenc.exe` (omitting `--iso` leaves `_iso_temp\` for PPSSPP directory testing).

## Architecture

1. **`Loader`** (`GMAssetCompiler/Loader.cs`) — decrypts/parses GM8.1 `.exe` blobs (`LoadGMK`) or GMS1.4 `.gmx` XML trees (`LoadGMS14Project`) into `GMAssets`.
2. **GML compiler** (`GMLCompile`/`Lex`/`GML2VM`) — compiles GML actions/scripts to VM bytecode (`eVM_Instruction`). (`GML2JavaScript` / `YYObfuscate` / non-PSP `Machines/*` are unused leftovers; `Program.SetMachineType` forces `"psp"`.)
3. **Texture packing & output** (`TexturePage`/`Squish`/`DDS.cs`, `IFFSaver.cs`) — packs DXT textures, converts audio, writes `_iso_temp\PSP_GAME\USRDIR\games\game.psp`, and optionally calls `UmdGen.UMDGEN.CreateISO`.
4. **UI & legacy baseline**: `ChovyUI.cs` is the PSP front-end; `GMAssetCompiler/Form1` is the legacy asset compiler UI; `GMAC1098/` is an excluded pre-patch reference copy. Logging goes to `TraceGMA.log` (gzip-rotated past 200 KB).

## PSP Runner Reverse-Engineering & Patching

- **Decryption**: Sony-signed `~PSP` runners decrypt offline with [`pspdecrypt`](https://github.com/John-K/pspdecrypt) (tag `D9160BF0`) into 32-bit MIPS Allegrex PRX ELFs.
- **PPSSPP testing rules**:
  - Boot the `_iso_temp\` **directory** (or packed `.ISO`), never bare `EBOOT.BIN` (direct EBOOT skips `disc0:` mounting and exits silently).
  - Set `CPUCore = 0` (Interpreter) in `ppsspp.ini` — PPSSPP JIT segfaults (`0xc0000005`) during PSP SDK init on this binary.
- **Ghidra & addresses**: Load ELF with `kotcrab/ghidra-allegrex` (`Allegrex:LE:32:default`); resolve NIDs via Java port of `SonyPSPResolveNIDs`. Static Ghidra address + `0x08804000` = live PPSSPP RAM address (`e_entry` `0x000d6ea8` → live `0x088daea8`).
- **Runner ABI** (`FUN_000045bc` / `FUN_000138c8` / `FUN_00013bc4`):
  - Built-ins register via `FUN_000045bc(name, fnPtr, argCount, flag)` into `DAT_00123a18` (`0x50`-byte structs).
  - Native call signature: `returnSlot` in `$a0`, `self` in `$a1`, `argsPtr` in **`$t0`** (not o32 stack). `Variable` is 16 bytes `{ int32 tag (0=real, 1=string); int32 strPtr; double value; }`.
  - Unbox/rebox floats: `FUN_000fd8dc(lo, hi) -> $f0`, `FUN_000fcbc4($f12) -> {v0, v1}` (`max()` checks `arg+4` as a string pointer even when `tag==0`, so zero `+4` on constructed args).
- **ELF patch space**: After `patch_gml_release_mode.py`, `PH[1]` ends at `0x15e1cc` — only **92 bytes** before `e_shoff` (`0x15e228`) and `SHT_PRXRELOC` (`0x15edb8`). Do not append further to `PH[1]`; `patch_save_functions.py` converts unused `PH[2]` (`PT_NULL`) into a `PT_LOAD` segment at EOF (`p_offset=0x1c5500`, `p_vaddr=0x00420000`, live `0x08c24000`, R|W|X + `0x2000` `.bss`).

### Applied Runner Patches (`tools/runner_patch/`)

See [tools/runner_patch/README.md](tools/runner_patch/README.md) and [docs/runner-function-ledger.html](docs/runner-function-ledger.html) for details. Summary:

- `patch_draw_self.py` — adds `draw_self()` (GMS1.4) by calling the 8 instance getters (`x`+0x3c, `y`+0x40, `sprite_index`+0x14, `image_index`+0x18, `image_xscale`+0x20, `image_yscale`+0x24, `image_angle`+0x28, `image_alpha`+0x2c) and tail-calling `FUN_000417e4` (`draw_sprite_ext`).
- `patch_math_functions.py` — adds `clamp()`, `lerp()`, `dot_product()` (GMS1.4), hooked on `FUN_000352a8`'s **exit** (`0x35994`–`0x3599c`; hooking entry corrupts `string()`).
- `patch_gml_release_mode.py` — adds `gml_release_mode(flag)` no-op (GMS1.4), chained on `FUN_000352a8` exit.
- `patch_color_swap_fix.py` / `patch_get_color_fix.py` — fixes R/B channel swap in `FUN_00071ff0` / `FUN_00072030` (`draw_set_color` / `draw_get_color`).
- `patch_hsv_minmax_fix.py` — fixes `FUN_000bf1e8` (block B computed `min` instead of `max`; saturation scaled by `2550.0` instead of `255.0`). Verified 45/45 in PPSSPP (`FUN_000bf100`'s R/B repack is intentional for `FUN_000bf1e8`).
- `patch_save_functions.py` (+ `ChovyUI.cs`/`Program.cs` packaging fixes) — fixes `game.ini` (`ICON = games/ICON0.PNG`), `ICON0.PNG` copy, NUL-padded `PARAM.SFO`, `--headless` metadata, and `-ww` flag; clears conflicting `SHT_PRXRELOC` entries on hook delay slots; fixes `FUN_000e41e0` `'a'`/`'w'` modes (`0x000e420c` `ori a3,v0,0x200` to avoid newlib `__SSTR` `0x200` in `$v0`) and `FUN_0005adec` (`file_read_string()` EOF `0xFF` bug at `0x0005ae78`); fixes `DAT_0018BD00` `int[32]` 4-byte stride and IEEE `-1.0` returns; routes writes & per-filename `.ini` files to `ms0:/PSP/SAVEDATA/<TITLEID>DATA00/` with `disc0:` fallback and `_` subfolder flattening. Verified `FAILS=0` across 2 boots in PPSSPP (`KAROSHI_GMS14PATCHED.BIN`); `--gm81` builds `KAROSHI_GM81PATCHED.BIN` with color/HSV + saving fixes only.

#### Tasks — Remaining Saving, File I/O & Testing Follow-ups
- [ ] **Live-test `KAROSHI_GM81PATCHED.BIN` & hardware/ISO paths**: run `KAROSHI_GM81PATCHED.BIN` on a real GM8.1 build in PPSSPP (previous attempt hit a host display-sleep `Failed graphics backends: DIRECT3D11,OPENGL,ALL` before ELF boot), and verify patched `.ISO` builds (`Sample.ISO` / `SaveTest`) on physical PSP CFW hardware.
- [ ] **Full-game quicksave snapshots**: implement `game_save()` and `game_load()` (currently stock empty stubs in Karoshi).
- [ ] **Directory file scanning**: implement `file_find_first()`, `file_find_next()`, and `file_find_close()` (currently stock empty stubs; `sceIoDopen`/`sceIoDread`/`sceIoDclose` are not imported in the ELF).
- [ ] **GMS 1.4-only save & buffer APIs**: add `file_text_open_from_string`, `ini_open_from_string`, `ds_map_secure_save` / `ds_map_secure_load`, `buffer_save*` / `buffer_load*` (and core `buffer_*` functions), `game_save_buffer` / `game_load_buffer`, and `game_save_id` to `KAROSHI_GMS14PATCHED.BIN` and `GMLFunctionValidator.Gms14PatchedAdditions`.
- [ ] **Highscore file saving (`gamemaker.hiscore`)**: route `gamemaker.hiscore` reads/writes to `ms0:/PSP/SAVEDATA/<TITLEID>DATA00/` (currently fails with `NOCWD=sceIoOpen(gamemaker.hiscore, 1, 420)` in PPSSPP logs).
- [ ] **Misc / PC-specific file helpers**: evaluate or handle `file_attributes`, `export_include_file`, `export_include_file_location`, `discard_include_file`, `registry_*`, and file-picker dialogs (`get_open_filename`, `get_save_filename`, `get_directory`, `get_directory_alt`).

### Known Unpatched Runner Quirks

- **Silent compile failures**: an unsupported function/syntax aborts `PrepareGame` (`FUN_000c6304`) cleanly via `sceKernelExitGame()`, logging only to the hidden logger `FUN_00014e3c` (live `0x08818e3c`, breakpoint and inspect `$a0`).
- **`var` placement**: on-device GML compiler rejects `var` anywhere after other statements in a code block (`unexpected symbol in expression`); declare all `var` locals at the very top.
- **Math/Display quirks**: `arctan()`/`arctan2()` return radians; `logn(a,b)` computes log base `b` of `a`; `random_range(x,x)` returns garbage when `min == max`; `draw_getpixel()` (`FUN_000cef94`) is a `0` stub.

## Compile-Time Validation & GMS 1.4 Loader Notes

- **Supported function surface** (`RunnerSupportedFunctions.cs`, 1,191 functions + `Gms14PatchedAdditions` in `GMLFunctionValidator.cs`): Karoshi implements the GM8.0/8.1 subset only (no post-GM8.1 GMS1.4 APIs unless patched). `GMLFunctionValidator` warns at compile time on unsupported calls and missing resource names across scripts, object events, timelines, room creation code, and instance creation code (skipping comments, strings, dynamic expressions, and locally-assigned handles).
- **GM8.1 vs GMS1.4 loader (`Loader.LoadGMS14Project`)**:
  - `.gmx` resources are loose XML/PNG/WAV files referenced by name (`<undefined>` → `-1`), mapped to sequential IDs (synthesized `100000+` for instances; 256-slot character-indexed array for font glyphs).
  - Draw sub-events (`enumb="64"` GUI etc.) are forced to `0`; non-code DND actions (`kind != 7`) are skipped with a warning.
  - Background `istileset` and `TagBackgroundTilesets` both tag tilesets; room `<tiles>` crop via `xo`/`yo`.
  - **Not yet implemented**: `.gmx` extensions (calls to extension functions trigger benign unsupported-function validator warnings).
