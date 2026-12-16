"""
Adds gml_release_mode(flag) to the runner as a real registered native
function - a genuine no-op, not a placeholder standing in for future work.

The real GameMaker manual: "gml_release_mode(flag) ... switches off [this
compiler's own] internal error-checking code [range/parameter checks
GameMaker's compiler injects] ... Returns: N/A". This custom compiler
(GMLCompile.cs) never injects that kind of internal safety-check code in
the first place, so there is nothing for the flag to actually toggle
either way - unlike texture_set_interpolation_ext()/texture_set_repeat_ext()
(genuinely shader-sampler functions with no shader pipeline to hook into
yet), this one has no "someday" ceiling. A no-op is the permanently correct
implementation, not a stand-in.

Body is the same two-instruction shape as the runner's own pre-existing
draw_getpixel() stub (FUN_000cef94: jr ra / nop) - the flag argument is
never read, and nothing needs to be written to the return slot, since
"Returns: N/A" means no caller ever reads it. The calling convention's
return slot is caller-zeroed before the call, so - exactly like
draw_getpixel() - any GML that does read the (unspecified) return value
gets a reliable 0.

Registration reuses the existing math/random/string routine's exit hook
(see patch_math_functions.py's module docstring for why exit, not entry)
rather than adding a second hook site: a small new trampoline registers
gml_release_mode, restores $ra to the value it had on entry, then tail-
jumps into the already-installed clamp/lerp/dot_product trampoline, which
does its own three registrations and performs the real return. The
previous trampoline is left in place and unreferenced only by the old
hook word, which this script overwrites - it stays reachable via the new
trampoline's tail-jump, so no functionality is lost or duplicated.
"""

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mips_asm import (  # noqa: E402
    addiu, sw, lw, li0, nop, jr, jal_abs, j_abs,
    li32_pair, words_to_bytes, check_same_256mb_region,
)

LOAD_BASE = 0x08804000

FUN_000045bc = 0x000045bc          # register_native_function(name, funcPtr, argCount, flag)
FUN_000352a8_JR_RA = 0x00035998    # math/random/string registration routine's real "jr ra"
OLD_TRAMPOLINE = 0x0015ddc8        # clamp/lerp/dot_product trampoline, installed by patch_math_functions.py.
                                     # Don't hand-transcribe this: derive it from the live hook word and confirm
                                     # the target's first instruction is 0x03e0c025 (or t8,ra,zero - the `move
                                     # t8,ra` that build_trampoline always opens with). main() asserts exactly
                                     # that below, so a stale value fails loudly instead of tail-jumping into
                                     # the middle of some unrelated function.

SEG1_VADDR = 0x0015da20
SEG1_FILEOFF = 0x0015db40
SEG1_MEMSZ = 0x002ba6b9
SEG0_FILEOFF = 0x00000100

# Current high-water mark: draw_self() + clamp/lerp/dot_product's combined
# injected content ends here (0x15da20 + 0x6ec).
INJECT_VADDR = 0x0015e058


def live(static_addr):
    return static_addr + LOAD_BASE


def build_stub():
    """gml_release_mode(flag) body - never reads flag, never writes the
    return slot. Identical shape to the runner's own draw_getpixel() stub."""
    return words_to_bytes([jr("ra"), nop()])


def build_trampoline(addr, name_addr, func_addr, old_trampoline_addr):
    check_same_256mb_region(live(addr), live(FUN_000045bc))
    check_same_256mb_region(live(addr), live(old_trampoline_addr))

    FRAME = 0x10
    w = []
    w.append(addiu("sp", "sp", -FRAME))
    w.append(sw("ra", 0x08, "sp"))          # stash the caller's real return address

    w += li32_pair("a0", live(name_addr))
    w += li32_pair("a1", live(func_addr))
    w.append(addiu("a2", "zero", 1))         # argCount = 1 (flag)
    w.append(li0("a3"))                       # flag = 0, plain function - matches draw_self()/math functions
    w.append(jal_abs(live(FUN_000045bc)))
    w.append(nop())

    w.append(lw("ra", 0x08, "sp"))
    w.append(addiu("sp", "sp", FRAME))
    # Tail-jump (not call) into the existing trampoline with $ra restored to
    # exactly what it was on entry here - from its perspective this is
    # indistinguishable from being reached directly off FUN_000352a8's own
    # exit, so it registers clamp/lerp/dot_product and performs the real
    # return exactly as before.
    w.append(j_abs(live(old_trampoline_addr)))
    w.append(nop())

    return words_to_bytes(w)


def main():
    # Deliberately hardcoded to the GMS1.4-patched file only - never
    # karoshi_decrypted.elf (the stock GM8.1 decrypt) or its staged
    # KAROSHI.BIN copy, which this script never even opens. The two are
    # confirmed-distinct files on disk (different hashes), and ChovyUI/
    # Program.cs stage them unconditionally by target (see CLAUDE.md's
    # "Wired into the build pipeline" section) - GM8.1 builds never see
    # this file regardless of what it contains.
    elf_path = Path(r"C:\Users\Owner\Documents\Chevo GM\tools\decrypted\karoshi_decrypted_gms14patched.elf")
    bin_path = Path(r"C:\Users\Owner\Documents\Chevo GM\chovy-gm\bin\Release\RUNNER_DECRYPTED\KAROSHI_GMS14PATCHED.BIN")
    assert "gms14" in elf_path.name.lower() and "gms14" in bin_path.name.lower()

    data = bytearray(elf_path.read_bytes())

    (p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align) = struct.unpack_from(
        "<IIIIIIII", data, 0x34 + 1 * 32
    )
    assert p_type == 1, "expected PT_LOAD"
    assert p_vaddr == SEG1_VADDR
    assert p_offset == SEG1_FILEOFF
    assert p_memsz == SEG1_MEMSZ
    current_filesz = p_filesz
    expected_content_end = INJECT_VADDR - SEG1_VADDR
    assert current_filesz == expected_content_end, (
        f"expected current filesz {hex(expected_content_end)} (post math-functions patch), "
        f"got {hex(current_filesz)} - INJECT_VADDR needs updating"
    )

    hook_word = struct.unpack_from("<I", data, SEG0_FILEOFF + FUN_000352a8_JR_RA)[0]
    expected_hook = j_abs(live(OLD_TRAMPOLINE))
    assert hook_word == expected_hook, (
        f"expected hook word {hex(expected_hook)} (j to the math-functions trampoline), "
        f"got {hex(hook_word)} - wrong file or already patched"
    )

    # Independently confirm OLD_TRAMPOLINE points at a real trampoline entry and
    # not into the middle of some other function. build_trampoline always opens
    # with `move t8,ra` (or t8,ra,zero = 0x03e0c025); tail-jumping anywhere else
    # corrupts $sp/$ra and crashes the runner at boot with a Bad Execution
    # Address, which is exactly what an off-by-0x20 value did once. Note this
    # address lives in segment 1, so it needs SEG1's file-offset mapping, NOT
    # SEG0_FILEOFF + addr (mixing those up is what produced the bad value).
    tramp_off = SEG1_FILEOFF + (OLD_TRAMPOLINE - SEG1_VADDR)
    tramp_first = struct.unpack_from("<I", data, tramp_off)[0]
    assert tramp_first == 0x03e0c025, (
        f"OLD_TRAMPOLINE {hex(OLD_TRAMPOLINE)} does not start with `move t8,ra` "
        f"(got {hex(tramp_first)}) - it is not a trampoline entry point"
    )

    trampoline_addr = INJECT_VADDR
    stub_bytes = build_stub()
    stub_addr = None  # resolved after we know trampoline size

    trampoline_probe = build_trampoline(trampoline_addr, trampoline_addr, trampoline_addr, OLD_TRAMPOLINE)
    trampoline_size = len(trampoline_probe)

    stub_addr = trampoline_addr + trampoline_size

    name_addr = stub_addr + len(stub_bytes)
    name_bytes = b"gml_release_mode\x00"
    if len(name_bytes) % 4 != 0:
        name_bytes += b"\x00" * (4 - (len(name_bytes) % 4))

    trampoline_bytes = build_trampoline(trampoline_addr, name_addr, stub_addr, OLD_TRAMPOLINE)
    assert len(trampoline_bytes) == trampoline_size

    blob = trampoline_bytes + stub_bytes + name_bytes
    print(f"trampoline:       {hex(trampoline_addr)}  ({len(trampoline_bytes)} bytes)")
    print(f"gml_release_mode: {hex(stub_addr)}  ({len(stub_bytes)} bytes)")
    print(f"name:             {hex(name_addr)}  ({len(name_bytes)} bytes)")
    print(f"total injected this patch: {len(blob)} bytes")

    total_used_so_far = (INJECT_VADDR - SEG1_VADDR) + len(blob)
    assert total_used_so_far <= SEG1_MEMSZ, "ran out of the runner's free region"

    file_off = SEG1_FILEOFF + (INJECT_VADDR - SEG1_VADDR)
    if file_off + len(blob) > len(data):
        data.extend(b"\x00" * (file_off + len(blob) - len(data)))
    data[file_off:file_off + len(blob)] = blob

    new_filesz = (INJECT_VADDR - SEG1_VADDR) + len(blob)
    struct.pack_into("<I", data, 0x34 + 1 * 32 + 16, new_filesz)

    hook_word = j_abs(live(trampoline_addr))
    struct.pack_into("<I", data, SEG0_FILEOFF + FUN_000352a8_JR_RA, hook_word)

    elf_path.write_bytes(bytes(data))
    print(f"\nwrote {elf_path}")
    bin_path.write_bytes(bytes(data))
    print(f"synced to {bin_path}")
    print(f"hook: FUN_000352a8's jr ra @ live {hex(live(FUN_000352a8_JR_RA))} -> j {hex(live(trampoline_addr))}")
    print(f"registered: gml_release_mode @ {hex(live(stub_addr))} (tail-jumps into old trampoline @ {hex(live(OLD_TRAMPOLINE))})")


if __name__ == "__main__":
    main()
