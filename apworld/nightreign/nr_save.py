# nr_save.py: read/write Elden Ring Nightreign .sl2 saves (BND4 + per-entry AES-128-CBC), and remove the copy of the
# player's normal character that the game puts into slot 0 of every new Archipelago save.
#
# Portions ported from "EonaCat Elden Ring Nightreign Save Transfer" by EonaCat
#   https://github.com/EonaCat/NightReign (FileEngine.cs, Models/Bnd4Entry.cs, Helpers/SL2Helper.cs,
#   Helpers/SteamIdHelper.cs, Helpers/BytesHelper.cs)
#   Copyright 2025 EonaCat
#   Licensed under the Apache License, Version 2.0 (the "License"); you may not use this file except in
#   compliance with the License. You may obtain a copy of the License at
#       http://www.apache.org/licenses/LICENSE-2.0
#   Unless required by applicable law or agreed to in writing, software distributed under the License is
#   distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#   See the License for the specific language governing permissions and limitations under the License.
#
# Modifications (2026-11-28, Nightreign Archipelago project): rewritten in Python; in-memory only (no temp folder of
# decrypted files); checksum verification; container validation; slot bookkeeping (active flags, profile summaries,
# last slot: our own findings, see staging/save-format/FORMAT.md); clean_vanilla_slot with path guard, game-running
# refusal, verification and restore; pluggable AES backend (cryptography, pycryptodome, or OpenSSL libcrypto via
# ctypes, which the frozen Archipelago build ships).
# Addition (0.0.123, from staging/save-hero-field, live PASS 2026-11-28: Recluse shown in the Hold after Continue):
# set_current_hero, which makes a seed save start as the seed's starting Nightfarer (CharaInitParam row and the
# equipped default kit in the saved PlayerGameData; the project's own finding).
# Addition (0.0.123, from staging/shippable-template, live PASS 2026-11-28: the rebound template loaded as
# "Nightfarer" in the Hold): the shippable base template (SteamID placeholder, neutral name) and rebind(),
# which writes the player's SteamID64 into every location, as EonaCat's transfer does.
#
# SAFETY: this module never opens a file whose name starts with NR0000 (the vanilla save). clean_vanilla_slot only
# edits NR_AP*.sl2 / NR_AP*.sl2.bak files directly inside the folders it is given, and never while the game runs.
"""Nightreign .sl2 save container (library; the Archipelago companion calls clean_vanilla_slot)."""
from __future__ import annotations

import hashlib
import os
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, List, Optional

KEY = bytes([0x18, 0xF6, 0x32, 0x66, 0x05, 0xBD, 0x17, 0x8A, 0x55, 0x24, 0x52, 0x3A, 0xC0, 0xA0, 0xC6, 0x09])
IV_SIZE = 16
CHECKSUM_TAIL = 28          # MD5 sits at plain[len-28 : len-12]; EonaCat's PADDING_LENGTH
MD5_START = 4               # MD5 covers plain[4 : len-28]
ENTRY_COUNT = 14            # USER_DATA000..013
CHAR_SLOTS = range(0, 10)   # USER_DATA000..009
USER_DATA_INDEX = 10        # USER_DATA010: account/profile data, holds the SteamID at +0x08
SLOT_PLAIN_SIZE = 1048608   # decrypted size of a character slot (stored size 1048624 = IV + this)
# Slot bookkeeping in the decrypted USER_DATA010 (and the copy in USER_DATA011), for the active character.
ACTIVE_OFF = 0x1958         # 10 bytes, 1 = slot occupied
SUMMARY_OFF = 0x1962        # 10 profile-summary records (start with a UTF-16 name)
SUMMARY_STRIDE = 0x290
LAST_SLOT_OFF = 0x1338      # last loaded slot (what Continue loads)
BACKUP_SUFFIX = ".pre-clean"


class SaveError(Exception):
    """The file is not a save this module understands, or an edit could not be verified."""


def is_vanilla_name(name: str) -> bool:
    return name.upper().startswith("NR0000")


def _refuse_vanilla(path) -> Path:
    p = Path(path)
    if is_vanilla_name(p.name):
        raise PermissionError(f"refusing to touch the vanilla save {p.name}")
    return p


# ---------------------------------------------------------------- AES backends (CBC, no padding)
def _backend_cryptography():
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    def run(enc, iv, data):
        c = Cipher(algorithms.AES(KEY), modes.CBC(iv))
        x = c.encryptor() if enc else c.decryptor()
        return x.update(data) + x.finalize()
    return run


def _backend_pycryptodome():
    from Crypto.Cipher import AES

    def run(enc, iv, data):
        c = AES.new(KEY, AES.MODE_CBC, iv)
        return c.encrypt(data) if enc else c.decrypt(data)
    return run


def _libcrypto_dirs() -> List[str]:
    base = os.path.dirname(sys.executable)
    dirs = [base, os.path.join(base, "lib"), os.path.join(base, "DLLs")]
    try:
        import _ssl  # libcrypto ships beside the _ssl extension (CPython DLLs\, frozen Archipelago lib\)
        dirs.insert(0, os.path.dirname(_ssl.__file__))
    except (ImportError, AttributeError):
        pass
    return dirs


def _find_libcrypto() -> Optional[str]:
    names = ["libcrypto-3-x64.dll", "libcrypto-3.dll", "libcrypto-1_1-x64.dll", "libcrypto-1_1.dll"] \
        if os.name == "nt" else ["libcrypto.so.3", "libcrypto.so"]
    for d in _libcrypto_dirs():
        for n in names:
            cand = os.path.join(d, n)
            if os.path.exists(cand):
                return cand
    return None


def _load_libcrypto():
    import ctypes
    import ctypes.util
    cand = _find_libcrypto()
    if cand:
        return ctypes.CDLL(cand), cand
    found = ctypes.util.find_library("crypto") or ctypes.util.find_library("libcrypto-3")
    if not found:
        raise SaveError("no AES backend: need cryptography, pycryptodome or OpenSSL libcrypto")
    return ctypes.CDLL(found), found


def _backend_libcrypto():
    import ctypes
    lib, _ = _load_libcrypto()
    lib.EVP_CIPHER_CTX_new.restype = ctypes.c_void_p
    lib.EVP_aes_128_cbc.restype = ctypes.c_void_p
    lib.EVP_CIPHER_CTX_free.argtypes = [ctypes.c_void_p]
    lib.EVP_CipherInit_ex.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p,
                                      ctypes.c_char_p, ctypes.c_int]
    lib.EVP_CIPHER_CTX_set_padding.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.EVP_CipherUpdate.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int),
                                     ctypes.c_char_p, ctypes.c_int]

    def run(enc, iv, data):
        ctx = lib.EVP_CIPHER_CTX_new()
        if not ctx:
            raise SaveError("EVP_CIPHER_CTX_new failed")
        try:
            if not lib.EVP_CipherInit_ex(ctx, lib.EVP_aes_128_cbc(), None, KEY, bytes(iv), 1 if enc else 0):
                raise SaveError("EVP_CipherInit_ex failed")
            lib.EVP_CIPHER_CTX_set_padding(ctx, 0)
            out = ctypes.create_string_buffer(len(data) + 32)
            n = ctypes.c_int(0)
            if not lib.EVP_CipherUpdate(ctx, out, ctypes.byref(n), bytes(data), len(data)):
                raise SaveError("EVP_CipherUpdate failed")
            if n.value != len(data):
                raise SaveError("EVP_CipherUpdate returned a short block")
            return out.raw[:n.value]
        finally:
            lib.EVP_CIPHER_CTX_free(ctx)
    return run


BACKENDS = {"cryptography": _backend_cryptography, "pycryptodome": _backend_pycryptodome,
            "libcrypto-ctypes": _backend_libcrypto}
_aes_impl = None
BACKEND_NAME = None


def use_backend(name: Optional[str] = None) -> str:
    """Pick the AES backend: the named one, NIGHTREIGN_AP_AES_BACKEND, or the first that imports. The frozen
    Archipelago has neither Python package, so it uses libcrypto through ctypes."""
    global _aes_impl, BACKEND_NAME
    name = name or os.environ.get("NIGHTREIGN_AP_AES_BACKEND") or None
    order = [name] if name else list(BACKENDS)
    errors = []
    for n in order:
        try:
            _aes_impl, BACKEND_NAME = BACKENDS[n](), n
            return n
        except KeyError:
            errors.append(f"{n}: unknown backend")
        except Exception as e:  # ImportError, OSError from ctypes, SaveError
            errors.append(f"{n}: {e}")
    raise SaveError("no AES backend (" + "; ".join(errors) + ")")


def _aes(enc: bool, iv: bytes, data: bytes) -> bytes:
    if _aes_impl is None:
        use_backend()
    return _aes_impl(enc, iv, data)


# ---------------------------------------------------------------- container
@dataclass
class Entry:
    index: int
    name: str
    header_off: int
    size: int
    data_off: int
    iv: bytes = b""
    plain: bytearray = field(default_factory=bytearray)

    def stored_md5(self) -> bytes:
        e = len(self.plain) - CHECKSUM_TAIL
        return bytes(self.plain[e:e + 16])

    def computed_md5(self) -> bytes:
        e = len(self.plain) - CHECKSUM_TAIL
        return hashlib.md5(bytes(self.plain[MD5_START:e])).digest()

    def checksum_ok(self) -> bool:
        return self.stored_md5() == self.computed_md5()

    def patch_checksum(self):
        e = len(self.plain) - CHECKSUM_TAIL
        self.plain[e:e + 16] = self.computed_md5()

    def encrypt(self) -> bytes:
        return self.iv + _aes(True, self.iv, bytes(self.plain))


class Save:
    def __init__(self, raw: bytes, label: str = "?"):
        if raw[:4] != b"BND4":
            raise SaveError(f"{label}: not a BND4 container")
        self.raw = bytes(raw)
        self.label = label
        count = struct.unpack_from("<i", raw, 0x0C)[0]
        hsize = struct.unpack_from("<q", raw, 0x20)[0]
        if count != ENTRY_COUNT or hsize != 0x20:
            raise SaveError(f"{label}: unexpected layout ({count} entries, header size {hsize:#x})")
        self.entries: List[Entry] = []
        for i in range(count):
            off = 0x40 + i * hsize
            size = struct.unpack_from("<q", raw, off + 8)[0]
            doff = struct.unpack_from("<i", raw, off + 0x10)[0]
            noff = struct.unpack_from("<i", raw, off + 0x14)[0]
            if not (0 < doff and doff + size <= len(raw) and (size - IV_SIZE) % 16 == 0 and 0 < noff < len(raw)):
                raise SaveError(f"{label}: entry {i} is out of bounds")
            end = noff
            while end < len(raw) - 1 and raw[end:end + 2] != b"\0\0":
                end += 2
            name = raw[noff:end].decode("utf-16le", "replace")
            if name != f"USER_DATA{i:03d}":
                raise SaveError(f"{label}: entry {i} is named {name!r}")
            blob = raw[doff:doff + size]
            e = Entry(i, name, off, size, doff, iv=blob[:IV_SIZE])
            e.plain = bytearray(_aes(False, e.iv, blob[IV_SIZE:]))
            self.entries.append(e)

    @classmethod
    def load(cls, path) -> "Save":
        p = _refuse_vanilla(path)
        return cls(p.read_bytes(), p.name)

    def validate(self) -> None:
        """Every entry decrypts to the known plaintext shape with a valid MD5; slots have the 1 MiB size."""
        for e in self.entries:
            n = len(e.plain)
            if struct.unpack_from("<I", e.plain, 0)[0] != n - 16 or bytes(e.plain[n - 12:]) != b"\x0c" * 12:
                raise SaveError(f"{self.label}: {e.name} did not decrypt to a save entry")
            if not e.checksum_ok():
                raise SaveError(f"{self.label}: {e.name} checksum mismatch")
            if e.index in CHAR_SLOTS and n != SLOT_PLAIN_SIZE:
                raise SaveError(f"{self.label}: {e.name} has size {n}")
        if len(self.entries[USER_DATA_INDEX].plain) < SUMMARY_OFF + 10 * SUMMARY_STRIDE:
            raise SaveError(f"{self.label}: profile entry too small")

    def build(self, patch_checksums: bool = True) -> bytes:
        out = bytearray(self.raw)
        for e in self.entries:
            if patch_checksums:
                e.patch_checksum()
            enc = e.encrypt()
            if len(enc) != e.size:
                raise SaveError(f"{e.name}: re-encrypted size {len(enc)} != {e.size}")
            out[e.data_off:e.data_off + e.size] = enc
        return bytes(out)

    # ------------------------------------------------------------ SteamID
    def steamid(self) -> int:
        return struct.unpack_from("<Q", self.entries[USER_DATA_INDEX].plain, 0x08)[0]

    def steamid_locations(self, sid: Optional[int] = None):
        """Every (entry, offset) where the 8-byte little-endian SteamID occurs in plaintext."""
        sid = self.steamid() if sid is None else sid
        needle = struct.pack("<Q", sid)
        hits = []
        for e in self.entries:
            buf = bytes(e.plain)
            i = buf.find(needle)
            while i >= 0:
                hits.append((e.index, i))
                i = buf.find(needle, i + 1)
        return hits

    # ------------------------------------------------------------ slots
    def slot_is_empty(self, i: int) -> bool:
        return bytes(self.entries[i].plain) == empty_plain(len(self.entries[i].plain))

    def occupancy(self) -> List[int]:
        return [0 if self.slot_is_empty(i) else 1 for i in CHAR_SLOTS]

    def _ud(self, idx):
        return self.entries[idx].plain

    def _ud11_has_profile(self) -> bool:
        u = self._ud(11)
        return all(b in (0, 1) for b in u[ACTIVE_OFF:ACTIVE_OFF + 10])

    def active_slots(self, idx: int = USER_DATA_INDEX) -> List[int]:
        return list(self._ud(idx)[ACTIVE_OFF:ACTIVE_OFF + 10])

    def last_slot(self, idx: int = USER_DATA_INDEX) -> int:
        return self._ud(idx)[LAST_SLOT_OFF]

    def summary(self, i: int, idx: int = USER_DATA_INDEX) -> bytes:
        o = SUMMARY_OFF + i * SUMMARY_STRIDE
        return bytes(self._ud(idx)[o:o + SUMMARY_STRIDE])

    def _default_summary(self) -> bytes:
        for j in range(9, 1, -1):
            if not self.active_slots()[j] and self.slot_is_empty(j):
                return self.summary(j)
        raise SaveError("no inactive slot 2-9 to take a default profile summary from")

    def clear_slot(self, i: int, new_last: Optional[int] = None) -> dict:
        """Make slot i look never-used: zero payload, active flag 0, default summary (UD10 and UD11 copy)."""
        if i not in CHAR_SLOTS:
            raise ValueError("character slots are 0-9")
        default = self._default_summary()
        e = self.entries[i]
        e.plain[:] = empty_plain(len(e.plain))
        touched = [USER_DATA_INDEX] + ([11] if self._ud11_has_profile() else [])
        for idx in touched:
            u = self._ud(idx)
            u[ACTIVE_OFF + i] = 0
            o = SUMMARY_OFF + i * SUMMARY_STRIDE
            u[o:o + SUMMARY_STRIDE] = default
            if new_last is not None:
                u[LAST_SLOT_OFF] = new_last
        return {"slot": i, "profile_copies": touched, "last_slot": new_last}


def empty_plain(length: int) -> bytes:
    """Plaintext of a never-used entry: u32 (len-16) | zero payload | MD5(payload) | 12 x 0x0C padding."""
    payload = bytes(length - 32)
    return struct.pack("<I", length - 16) + payload + hashlib.md5(payload).digest() + b"\x0c" * 12


def describe(s: Save) -> str:
    occ = "".join("C" if o else "." for o in s.occupancy())
    return f"{s.label}: slots={occ} active={s.active_slots()} last={s.last_slot()}"


# ---------------------------------------------------------------- Option A: remove the copied character
def ap_slot(s: Save) -> int:
    """The Archipelago character's slot in a save whose slot 0 holds the game's copy of the normal character.
    Refuses (SaveError) when the save is not in that shape, so nothing is edited on a guess."""
    occ = s.occupancy()
    if s.active_slots() != occ:
        raise SaveError(f"active flags {s.active_slots()} don't match the slots {occ}")
    if not occ[0]:
        raise SaveError("slot 0 is already empty")
    others = [i for i in CHAR_SLOTS if i and occ[i]]
    if not others:
        raise SaveError("slot 0 holds the only character (no Archipelago character yet)")
    last = s.last_slot()
    if last in others:
        return last
    if len(others) == 1:
        return others[0]
    raise SaveError(f"several characters ({others}) and Continue points at slot {last}")


def verify_cleaned(before: Save, after: Save, keep: int) -> None:
    """The edit removed slot 0 and nothing else: checks run on a fresh decrypt of the written bytes."""
    after.validate()
    if len(after.raw) != len(before.raw):
        raise SaveError("file size changed")
    if not after.slot_is_empty(0):
        raise SaveError("slot 0 is not empty after the edit")
    if bytes(after.entries[keep].plain) != bytes(before.entries[keep].plain):
        raise SaveError(f"the Archipelago character (slot {keep}) changed")
    for e in before.entries:
        if e.index not in (0, USER_DATA_INDEX, 11) and bytes(after.entries[e.index].plain) != bytes(e.plain):
            raise SaveError(f"{e.name} changed")
    if after.steamid() != before.steamid():
        raise SaveError("SteamID changed")
    if [h for h in before.steamid_locations() if h[0]] != [h for h in after.steamid_locations() if h[0]]:
        raise SaveError("SteamID records outside slot 0 changed")
    expected = before.occupancy()
    expected[0] = 0
    if after.occupancy() != expected or after.active_slots() != expected:
        raise SaveError(f"slots after the edit {after.occupancy()} / flags {after.active_slots()}, expected {expected}")
    if after.last_slot() != keep:
        raise SaveError(f"Continue points at slot {after.last_slot()}, expected {keep}")


def guard_save_path(path, roots: Iterable, exts: Iterable[str] = ("sl2",)) -> Path:
    """Only NR_AP*.<ext> / NR_AP*.<ext>.bak directly inside one of roots (the game's save folder, the AP template
    folder), ext from `exts` (default sl2; a co-op launch passes Seamless's extension, e.g. co2). Never NR0000*, never
    anything else."""
    p = _refuse_vanilla(path)
    name = p.name
    exts = [e.lower() for e in exts if isinstance(e, str) and 1 <= len(e) <= 120 and e.isalnum() and e.isascii()]
    low = name.lower()
    if not name.upper().startswith("NR_AP") or not any(low.endswith(f".{e}") or low.endswith(f".{e}.bak")
                                                        for e in exts):
        raise PermissionError(f"refusing to edit {name}: only NR_AP*.{'/'.join(exts) or 'sl2'} saves")
    parent = os.path.normcase(str(p.resolve().parent))
    allowed = [os.path.normcase(str(Path(r).resolve())) for r in roots if r]
    if parent not in allowed:
        raise PermissionError(f"refusing to edit {p}: not in the save or template folder")
    return p


@dataclass
class CleanResult:
    status: str                      # cleaned | already_clean | refused | failed | restored
    detail: str = ""
    keep: Optional[int] = None
    files: List[str] = field(default_factory=list)
    backups: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status in ("cleaned", "already_clean")


def _signature(p: Path):
    st = p.stat()
    return st.st_size, st.st_mtime_ns


def _rotate_backups(p: Path, keep: int, suffix: str = BACKUP_SUFFIX) -> Path:
    first = p.with_name(p.name + suffix)
    names = [first] + [p.with_name(f"{p.name}{suffix}.{n}") for n in range(1, keep)]
    for older, newer in zip(reversed(names[1:]), reversed(names[:-1])):
        if newer.exists():
            os.replace(newer, older)
    return first


def _write_atomic(p: Path, data: bytes) -> None:
    tmp = p.with_name(p.name + ".clean.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def clean_vanilla_slot(path, roots: Iterable, game_running: Callable[[], bool], backups: int = 3,
                       include_bak: bool = True, exts: Iterable[str] = ("sl2",)) -> CleanResult:
    """Remove the game's copy of the normal character (slot 0) from an AP save and its .bak, so Continue loads the AP
    character. All or nothing: each edit is verified from a fresh decrypt of the file on disk; on any failure every
    file is put back byte for byte. The untouched original is kept beside it as <name>.pre-clean (rotated)."""
    roots = list(roots)
    try:
        main = guard_save_path(path, roots, exts)
    except PermissionError as e:
        return CleanResult("refused", str(e))
    files = [main]
    bak = main.with_name(main.name + ".bak")
    if include_bak and not main.name.lower().endswith(".bak") and bak.is_file():
        try:
            files.append(guard_save_path(bak, roots, exts))
        except PermissionError as e:
            return CleanResult("refused", str(e))
    if game_running():
        return CleanResult("refused", "Nightreign is running")
    if not main.is_file():
        return CleanResult("refused", f"{main.name} does not exist")
    plans = []
    keep_main = None
    try:
        for f in files:
            sig = _signature(f)
            raw = f.read_bytes()
            before = Save(raw, f.name)
            before.validate()
            if before.slot_is_empty(0):
                plans.append((f, sig, raw, before, None))
                continue
            keep = ap_slot(before)
            keep_main = keep if keep_main is None else keep_main
            edited = Save(raw, f.name)
            edited.clear_slot(0, new_last=keep)
            new = edited.build()
            verify_cleaned(before, Save(new, f.name), keep)
            plans.append((f, sig, raw, before, (keep, new)))
    except (SaveError, OSError, ValueError, struct.error) as e:
        return CleanResult("refused", str(e))
    if all(p[4] is None for p in plans):
        return CleanResult("already_clean", "slot 0 is already empty", files=[str(f) for f in files])
    if game_running():
        return CleanResult("refused", "Nightreign is running")
    written, made = [], []
    try:
        for f, sig, raw, before, edit in plans:
            if edit is None:
                continue
            if _signature(f) != sig:
                raise SaveError(f"{f.name} changed while it was being prepared")
            backup = _rotate_backups(f, max(1, backups))
            _write_atomic(backup, raw)
            if backup.read_bytes() != raw:
                raise SaveError(f"backup {backup.name} could not be verified")
            made.append(str(backup))
            written.append((f, raw))
            _write_atomic(f, edit[1])
            verify_cleaned(before, Save(f.read_bytes(), f.name), edit[0])
    except Exception as e:  # restore every file already replaced, byte for byte
        problems = []
        for f, raw in written:
            try:
                _write_atomic(f, raw)
                if f.read_bytes() != raw:
                    problems.append(f.name)
            except OSError as err:
                problems.append(f"{f.name} ({err})")
        if problems:
            return CleanResult("failed", f"{e}; could not restore {', '.join(problems)} (copies: {', '.join(made)})",
                               backups=made)
        return CleanResult("restored", f"{e}; the save was put back unchanged", backups=made)
    return CleanResult("cleaned", f"slot 0 cleared, Continue loads slot {keep_main}", keep=keep_main,
                       files=[str(f) for f, *_ in plans if _[-1] is not None], backups=made)


# ---------------------------------------------------------------- current Nightfarer (0.0.123, save-hero-field)
# The saved Nightfarer selection lives in the slot's serialized PlayerGameData, which keeps the live struct's offsets
# for its first 0x198 bytes (compared with the 2026-11-21 live dumps in run-data/hero). The Hold initializer
# (Reset_forEnterLobby, RVA 0x201040) takes the CharaInitParam row from +0x868 (override: -1 in every live dump and
# not part of the saved block) or else +0xE8, then rewrites +0xC7 from that row's heroId. So +0xE8 is the field that
# decides the Hold model; +0xC7, +0xBE and the profile-summary copies are kept consistent with it.
# Found by diffing 45 copied AP saves (6 different heroes, all agreeing with the companion logs): see NOTES.md.
PGD_NAME_OFF = 0x9C          # UTF-16 character name, same string as the profile summary's first 0x22 bytes
PGD_BODY_OFF = 0xBE          # u8 body type: 0 for Duchess and Revenant, 1 for the others seen
PGD_HERO_OFF = 0xC7          # u8 heroId 1..10 (HeroParam order), a cache of CharaInitParam[row].heroId
PGD_ROW_OFF = 0xE8           # s32 CharaInitParam row: 50000 + (hero-1)*100 + garb*10
SUMMARY_BODY_OFF = 0x286     # u8 in the slot's profile summary (UD10): body type
SUMMARY_HERO_OFF = 0x28A     # u8 in the slot's profile summary: heroId (follows +0xC7)
NAME_LEN = 0x22
HERO_NAMES = ["Wylder", "Guardian", "Ironeye", "Duchess", "Raider", "Revenant", "Recluse", "Executor", "Scholar",
              "Undertaker"]
# Body type per hero. Seen in saves for 1, 3, 4, 5, 6, 8, 9; 2, 7, 10 are inferred from the characters (unverified).
BODY_TYPE = {1: 1, 2: 1, 3: 1, 4: 0, 5: 1, 6: 0, 7: 0, 8: 1, 9: 1, 10: 0}
BODY_TYPE_VERIFIED = frozenset({1, 3, 4, 5, 6, 8, 9})
HERO_BACKUP_SUFFIX = ".pre-hero"


def default_row(hero: int) -> int:
    """Stock HeroMenuParam -> CharaInitParam default row (all ten checked against vanilla PARAM, HANDOFF 4327)."""
    if not 1 <= hero <= len(HERO_NAMES):
        raise ValueError(f"hero must be 1..{len(HERO_NAMES)}")
    return 50000 + (hero - 1) * 100


def row_hero(row: int) -> Optional[int]:
    """heroId of a stock player CharaInitParam row (50000..50990 in steps of 10), else None."""
    if 50000 <= row < 50000 + 100 * len(HERO_NAMES) and row % 10 == 0:
        return (row - 50000) // 100 + 1
    return None


def _summary_off(slot: int) -> int:
    return SUMMARY_OFF + slot * SUMMARY_STRIDE


def slot_name(s: Save, slot: int) -> bytes:
    """UTF-16LE character name from the slot's profile summary (without the terminator)."""
    raw = bytes(s._ud(USER_DATA_INDEX)[_summary_off(slot):_summary_off(slot) + NAME_LEN])
    for k in range(0, NAME_LEN, 2):
        if raw[k:k + 2] == b"\0\0":
            return raw[:k]
    return raw


def find_pgd(s: Save, slot: int) -> List[int]:
    """Offsets (into the slot plaintext) of the serialized PlayerGameData: where the summary's name sits at +0x9C,
    +0xE8 holds a player CharaInitParam row and +0xC7 a heroId."""
    name = slot_name(s, slot)
    if not name:
        raise SaveError(f"slot {slot} has no character name in its profile summary")
    buf = bytes(s.entries[slot].plain)
    needle = name + b"\0\0"
    hits, i = [], buf.find(needle)
    while i >= 0:
        pgd = i - PGD_NAME_OFF
        if pgd >= 0 and pgd + PGD_ROW_OFF + 4 <= len(buf):
            row = struct.unpack_from("<i", buf, pgd + PGD_ROW_OFF)[0]
            if row_hero(row) and 1 <= buf[pgd + PGD_HERO_OFF] <= len(HERO_NAMES):
                hits.append(pgd)
        i = buf.find(needle, i + 1)
    return hits


def hero_slot(s: Save) -> int:
    """The slot Continue loads (the Archipelago character), refusing anything ambiguous."""
    occ = s.occupancy()
    if s.active_slots() != occ:
        raise SaveError(f"active flags {s.active_slots()} don't match the slots {occ}")
    last = s.last_slot()
    if last in CHAR_SLOTS and occ[last]:
        return last
    used = [i for i in CHAR_SLOTS if occ[i]]
    if len(used) == 1:
        return used[0]
    raise SaveError(f"no unambiguous character slot (occupied {used}, Continue points at {last})")


def current_hero(s: Save, slot: Optional[int] = None) -> dict:
    """What the save says about the slot's Nightfarer. 'hero' is the one the Hold uses (from the row)."""
    slot = hero_slot(s) if slot is None else slot
    pgds = find_pgd(s, slot)
    if not pgds:
        raise SaveError(f"slot {slot}: PlayerGameData not found")
    buf = s.entries[slot].plain
    p = pgds[0]
    row = struct.unpack_from("<i", buf, p + PGD_ROW_OFF)[0]
    summ = _summary_off(slot)
    ud = s._ud(USER_DATA_INDEX)
    return {"slot": slot, "pgd": pgds, "row": row, "hero": row_hero(row), "garb": (row % 100) // 10,
            "hero_byte": buf[p + PGD_HERO_OFF], "body": buf[p + PGD_BODY_OFF],
            "summary_hero": ud[summ + SUMMARY_HERO_OFF], "summary_body": ud[summ + SUMMARY_BODY_OFF]}


# Equipped kit (live 2026-11-28: with only the fields above edited, the Hold showed the saved Wylder armour and weapons
# on the new hero's skeleton, so the saved equipment must follow). ChrAsm in the saved PlayerGameData: 32 s32 item ids
# at PGD+0x554 (= row+0x46C) and 32 u32 gaitem handles at PGD+0x5D4 (= row+0x4EC), same slot order. Each non-empty
# handle has one record in the slot's gaitem map before the PGD: <handle u32><item id u32 with type bits> (weapon
# handles 0x808xxxxx -> raw weapon id; protector handles 0x908xxxxx -> 0x10000000 | protector id). An empty slot is
# id -1 / handle 0; an empty hand is the unarmed weapon 110000 with a real record. Found by diffing 45 saves.
CHRASM_IDS_OFF = PGD_ROW_OFF + 0x46C
CHRASM_HANDLES_OFF = PGD_ROW_OFF + 0x4EC
UNARMED = 110000
# ChrAsm slot -> vanilla CharaInitParam field: 0 L1, 1 R1, 2 L2, 3 R2, 4 L3, 5 R3, 6 characterSkillWeapon,
# 7 ultimateArtWeapon, 8 extraHelperWeapon, 10 Arrow, 11 Bolt, 12 SubArrow, 13 SubBolt, 16 Helm, 17 Armer, 18 Gaunt,
# 19 Leg. Values from gamedata/regulation (vanilla) CharaInitParam rows 50000 + (hero-1)*100.
KIT_SLOTS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 16, 17, 18, 19)
_KIT = {
    1: (30750000, 3750000, -1, -1, -1, -1, 60000000, 60010000, -1, 50000000, 52000000, 51000000, 53000000, 5000000, 5000100, 5000200, 5000300),
    2: (32750000, 18750000, -1, -1, -1, -1, 60100000, 60120000, -1, 50000000, 52000000, 51000000, 53000000, 5001000, 5001100, 5001200, 5001300),
    3: (-1, 41750000, -1, -1, -1, -1, 60230000, 60210000, 60220000, 50030000, 52000000, 51000000, 53000000, 5002000, 5002100, 5002200, 5002300),
    4: (-1, 1750000, -1, -1, -1, -1, 60300000, 60310000, -1, 50000000, 52000000, 51000000, 53000000, 5003000, 5003100, 5003200, 5003300),
    5: (-1, 23750000, -1, -1, -1, -1, 60400000, 60410000, -1, 50000000, 52000000, 51000000, 53000000, 5004000, 5004100, 5004200, 5004300),
    6: (34750000, 21750000, -1, -1, -1, -1, 60500000, 60510000, 60520000, 50000000, 52000000, 51000000, 53000000, 5005000, 5005100, 5005200, 5005300),
    7: (-1, 33750000, -1, -1, -1, -1, 60600000, 60610000, -1, 50000000, 52000000, 51000000, 53000000, 5006000, 5006100, 5006200, 5006300),
    8: (-1, 9750000, -1, -1, -1, -1, 60700000, -1, -1, 50000000, 52000000, 51000000, 53000000, 5007000, 5007100, 5007200, 5007300),
    9: (-1, 5750000, -1, -1, -1, -1, 60800000, 60810000, -1, 50000000, 52000000, 51000000, 53000000, 5008000, 5008100, 5008200, 5008300),
    10: (-1, 11750000, -1, -1, -1, -1, 60900000, 60950000, -1, 50000000, 52000000, 51000000, 53000000, 5009000, 5009100, 5009200, 5009300),
}


def default_kit(hero: int) -> dict:
    """{ChrAsm slot: item id} the game equips for the hero's default row (-1 hands become unarmed 110000)."""
    kit = dict(zip(KIT_SLOTS, _KIT[hero]))
    for k in range(6):
        if kit[k] == -1:
            kit[k] = UNARMED
    return kit


def _gaitem_type_bits(handle: int) -> int:
    return {0x8: 0x00000000, 0x9: 0x10000000}.get(handle >> 28, -1)


_INVENTORY_ROW = struct.Struct("<IIIBB")
_CHRASM_INDICES = 0x4B8
_INVENTORY_START = 0x658
_INVENTORY_BASE_INDEX = 384


def _wylder_special_slot(buf, pgd, slot, k, dst):
    """Plan the one extra/missing ability weapon on a clean default Wylder kit.

    Use a dormant native weapon record already present in the template. An equipped
    weapon has an inventory row as well as its ChrAsm index, ID and gaitem handle.
    Only use the dense inventory layout observed in the two starter templates.
    """
    count, = struct.unpack_from("<I", buf, pgd + _INVENTORY_START - 4)
    last, serial = struct.unpack_from("<II", buf, pgd + 0xAE5C)
    if not 1 <= count < 384 or last != _INVENTORY_BASE_INDEX + count - 1:
        return []
    start = pgd + _INVENTORY_START
    end = start + count * _INVENTORY_ROW.size
    rows = list(_INVENTORY_ROW.iter_unpack(buf[start:end]))
    if (not all(row[0] and row[1] for row in rows) or
            len({row[0] for row in rows}) != count or any(buf[end:pgd + 0xAE58]) or
            not max(row[2] for row in rows) < serial < 0xFFFFFFFF):
        return []
    indices = struct.unpack_from("<32i", buf, pgd + _CHRASM_INDICES)
    handles = struct.unpack_from("<32I", buf, pgd + CHRASM_HANDLES_OFF)
    for index, handle in zip(indices, handles):
        if handle == 0 and index == -1:
            continue
        pos = index - _INVENTORY_BASE_INDEX
        if not handle or not 0 <= pos < count or rows[pos][0] != handle:
            return []
    if k == 8:
        if handles[k] or indices[k] != -1:
            return []
        # Native weapon records in a default kit are contiguous 0x58-byte
        # records. Identify the helper by both adjacent weapons and handles.
        needle = struct.pack("<I", dst[k])
        candidates = []
        i = buf.find(needle, 0, pgd)
        while i >= 0:
            rec = i - 4
            if rec >= 0xB0 and rec % 4 == 0 and rec + 0x60 <= pgd:
                handle, = struct.unpack_from("<I", buf, rec)
                if (handle >> 20 == 0x808 and
                        all(struct.unpack_from("<II", buf, rec + delta * 0x58) == (handle + delta, item)
                            for delta, item in ((-2, dst[6]), (-1, dst[7]), (1, 65000000))) and
                        buf.count(struct.pack("<I", handle)) == 1):
                    candidates.append(handle)
            i = buf.find(needle, i + 1, pgd)
        if len(candidates) != 1:
            return []
        handle = candidates[0]
        index = last + 1
        changes = [(end, _INVENTORY_ROW.pack(handle, 1, serial, 0, 0)),
                   (pgd + 0xAE5C, struct.pack("<II", index, serial + 1))]
        count += 1
    else:
        old = handles[k]
        pos = indices[k] - _INVENTORY_BASE_INDEX
        if (not old or buf.count(struct.pack("<I", old)) != 3 or
                rows[pos][1] != 1 or rows[pos][3:] != (0, 0) or
                buf.count(struct.pack("<II", old, default_kit(1)[k]), 0, pgd) != 1):
            return []
        handle, index = 0, -1
        # Native inventories permit holes. Other equipped rows keep their indices.
        changes = [(start + pos * _INVENTORY_ROW.size, bytes(_INVENTORY_ROW.size))]
        count -= 1
    changes.extend([(start - 4, struct.pack("<I", count)),
                    (pgd + _CHRASM_INDICES + 4 * k, struct.pack("<i", index)),
                    (pgd + CHRASM_IDS_OFF + 4 * k, struct.pack("<i", dst[k])),
                    (pgd + CHRASM_HANDLES_OFF + 4 * k, struct.pack("<I", handle))])
    return [(slot, offset, data) for offset, data in changes]


def _kit_edits(s: Save, slot: int, pgd: int, src_hero: int, hero: int):
    """([(slot, offset, bytes)], note) replacing src_hero's default kit with hero's, in place: the ChrAsm ids and the
    item id of each equipped gaitem record. The supported default Wylder templates can also equip a dormant helper
    weapon or clear the extra ultimate slot. Unsupported inventory shapes produce no edits."""
    buf = bytes(s.entries[slot].plain)
    src, dst = default_kit(src_hero), default_kit(hero)
    edits = []
    for k in KIT_SLOTS:
        cur_id = struct.unpack_from("<i", buf, pgd + CHRASM_IDS_OFF + 4 * k)[0]
        handle = struct.unpack_from("<I", buf, pgd + CHRASM_HANDLES_OFF + 4 * k)[0]
        if cur_id != src[k]:
            return [], f"kit left as is: slot {k} holds {cur_id}, not {HERO_NAMES[src_hero - 1]}'s default {src[k]}"
        if (src[k] == -1) != (dst[k] == -1):
            special = []
            if src_hero == 1 and (hero, k) in ((3, 8), (6, 8), (8, 7)):
                special = _wylder_special_slot(buf, pgd, slot, k, dst)
            if not special:
                return [], f"kit left as is: slot {k} is empty in only one of the two kits"
            edits.extend(special)
            continue
        if src[k] == -1:
            if handle != 0:
                return [], f"kit left as is: empty slot {k} has handle {handle:#x}"
            continue
        bits = _gaitem_type_bits(handle)
        if bits < 0:
            return [], f"kit left as is: slot {k} handle {handle:#x} is not a weapon/protector handle"
        rec = struct.pack("<I", handle) + struct.pack("<I", (bits | cur_id) & 0xFFFFFFFF)
        hits, i = [], buf.find(rec, 0, pgd)
        while i >= 0:
            hits.append(i)
            i = buf.find(rec, i + 1, pgd)
        if len(hits) != 1:
            return [], f"kit left as is: slot {k} gaitem record found {len(hits)} times"
        if dst[k] != src[k]:
            edits += [(slot, hits[0] + 4, struct.pack("<I", (bits | dst[k]) & 0xFFFFFFFF)),
                      (slot, pgd + CHRASM_IDS_OFF + 4 * k, struct.pack("<i", dst[k]))]
    changed = sum(src[k] != dst[k] for k in KIT_SLOTS)
    return edits, f"kit set to {HERO_NAMES[hero - 1]}'s default ({changed} slots changed)"


def _finale_default_art(s, slot, cur, borrowers):
    """Restore only the stock art slot of a saved borrower with a retained Finale prop."""
    row = cur["row"]
    actor = cur["hero"]
    if not actor or actor == 4 or HERO_NAMES[actor - 1] not in borrowers:
        return row, [], "character has no borrowed Finale to restore"
    pgd = cur["pgd"][0]
    buf = bytes(s.entries[slot].plain)
    item_offset = pgd + CHRASM_IDS_OFF + 7 * 4
    old_item, = struct.unpack_from("<i", buf, item_offset)
    if old_item != default_kit(4)[7]:
        return row, [], "art slot has no Finale prop"
    # Confirmed against CharaInitParam for every playable stock garb, including Revenant's extra row.
    garb_offset = row - default_row(actor)
    if garb_offset not in (0, 10, 20, 30, 50, 60) and (actor, garb_offset) != (6, 70):
        raise SaveError(f"unverified stock art for character row {row}")
    if len(cur["pgd"]) != 1 or cur["hero_byte"] != actor or cur["summary_hero"] != actor:
        raise SaveError("saved character identity is ambiguous")
    handles = struct.unpack_from("<32I", buf, pgd + CHRASM_HANDLES_OFF)
    handle = handles[7]
    index, = struct.unpack_from("<i", buf, pgd + _CHRASM_INDICES + 7 * 4)
    count, = struct.unpack_from("<I", buf, pgd + _INVENTORY_START - 4)
    pos = index - _INVENTORY_BASE_INDEX
    if not (0 <= pos < count <= 384 and _gaitem_type_bits(handle) == 0 and handles.count(handle) == 1):
        raise SaveError("equipped Finale inventory slot is ambiguous")
    inv = pgd + _INVENTORY_START + pos * _INVENTORY_ROW.size
    if _INVENTORY_ROW.unpack_from(buf, inv)[:2] != (handle, 1):
        raise SaveError("equipped Finale inventory handle does not match")
    record = struct.pack("<II", handle, old_item)
    offset = buf.find(record, 0, pgd)
    if offset < 0 or offset % 4 or buf.count(struct.pack("<I", handle), 0, pgd) != 1:
        raise SaveError("equipped Finale weapon record is ambiguous")
    stock_item = default_kit(actor)[7]
    if stock_item == -1:
        # Executor's stock art slot is empty. Remove its single inventory entry using the
        # same hole-preserving representation as _wylder_special_slot. Keep the dormant record.
        if (buf.count(struct.pack("<I", handle)) != 3 or
                _INVENTORY_ROW.unpack_from(buf, inv)[3:] != (0, 0)):
            raise SaveError("cannot safely detach the equipped Finale inventory entry")
        changes = [(inv, bytes(_INVENTORY_ROW.size)), (pgd + _INVENTORY_START - 4, struct.pack("<I", count - 1)),
                   (pgd + _CHRASM_INDICES + 28, struct.pack("<i", -1)), (item_offset, struct.pack("<i", -1)),
                   (pgd + CHRASM_HANDLES_OFF + 28, bytes(4))]
        return row, [(slot, off, data) for off, data in changes], "restored empty ultimate art slot"
    native = struct.pack("<I", stock_item)
    return row, [(slot, item_offset, native), (slot, offset + 4, native)], "restored stock ultimate art prop"


def _hero_edits(s: Save, slot: int, hero: int, row: Optional[int], equipment: bool = True):
    """(row, [(entry index, offset, bytes)], kit note) that make the slot's Nightfarer `hero`. Nothing is applied."""
    pgds = find_pgd(s, slot)
    if not pgds:
        raise SaveError(f"slot {slot}: PlayerGameData not found")
    buf = s.entries[slot].plain
    cur = struct.unpack_from("<i", buf, pgds[0] + PGD_ROW_OFF)[0]
    if row is None:
        row = cur if row_hero(cur) == hero else default_row(hero)  # keep the garb when the hero already matches
    if row_hero(row) != hero:
        raise ValueError(f"row {row} is not a {HERO_NAMES[hero - 1]} row")
    body = BODY_TYPE[hero]
    edits, note = [], "kit unchanged"
    src = row_hero(cur)
    if equipment and src and src != hero:
        if len(pgds) == 1:
            kit, note = _kit_edits(s, slot, pgds[0], src, hero)
            edits += kit
        else:
            note = "kit left as is: several PlayerGameData copies"
    for p in pgds:
        edits += [(slot, p + PGD_ROW_OFF, struct.pack("<i", row)), (slot, p + PGD_HERO_OFF, bytes([hero])),
                  (slot, p + PGD_BODY_OFF, bytes([body]))]
    # UD10's summary only: the UD11 copy is often stale there (other heroes, even values like 62) and the title
    # menu reads UD10 (save-format/FORMAT.md), so UD11 is left as the game wrote it.
    o = _summary_off(slot)
    edits += [(USER_DATA_INDEX, o + SUMMARY_HERO_OFF, bytes([hero])),
              (USER_DATA_INDEX, o + SUMMARY_BODY_OFF, bytes([body]))]
    return row, edits, note


def set_hero(s: Save, hero: int, slot: Optional[int] = None, row: Optional[int] = None,
             equipment: bool = True) -> dict:
    """Make the save's current Nightfarer `hero` (1..10) in memory. Returns the plan; call s.build() to write."""
    slot = hero_slot(s) if slot is None else slot
    row, edits, note = _hero_edits(s, slot, hero, row, equipment)
    for idx, off, data in edits:
        s.entries[idx].plain[off:off + len(data)] = data
    return {"slot": slot, "hero": hero, "row": row, "kit": note, "edits": [(i, o, d.hex()) for i, o, d in edits]}


def current_kit(s: Save, slot: Optional[int] = None) -> dict:
    """{ChrAsm slot: (item id, handle, gaitem item id or None)} for the kit slots."""
    slot = hero_slot(s) if slot is None else slot
    pgd = find_pgd(s, slot)[0]
    buf = bytes(s.entries[slot].plain)
    out = {}
    for k in KIT_SLOTS:
        i = struct.unpack_from("<i", buf, pgd + CHRASM_IDS_OFF + 4 * k)[0]
        h = struct.unpack_from("<I", buf, pgd + CHRASM_HANDLES_OFF + 4 * k)[0]
        g = None
        if h:
            j = buf.find(struct.pack("<I", h), 0, pgd)
            while j >= 0 and j % 4:
                j = buf.find(struct.pack("<I", h), j + 1, pgd)
            if j >= 0:
                g = struct.unpack_from("<I", buf, j + 4)[0] & 0x0FFFFFFF
        out[k] = (i, h, g)
    return out


def verify_hero(before: Save, after: Save, slot: int, hero: int, row: int, edits) -> None:
    """Fresh decrypt of the written bytes: the hero fields hold the target and no other plaintext byte changed
    (apart from the recomputed MD5s)."""
    after.validate()
    if len(after.raw) != len(before.raw):
        raise SaveError("file size changed")
    allowed = {}
    for idx, off, data in edits:
        allowed.setdefault(idx, []).append((off, data))
    for e in before.entries:
        a = bytes(after.entries[e.index].plain)
        expect = bytearray(e.plain)
        for off, data in allowed.get(e.index, []):
            if a[off:off + len(data)] != data:
                raise SaveError(f"{e.name}+{off:#x} is {a[off:off + len(data)].hex()}, expected {data.hex()}")
            expect[off:off + len(data)] = data
        n = len(expect)
        expect[n - CHECKSUM_TAIL:n - CHECKSUM_TAIL + 16] = a[n - CHECKSUM_TAIL:n - CHECKSUM_TAIL + 16]
        if bytes(expect) != a:
            raise SaveError(f"{e.name} changed outside the Nightfarer fields")
    cur = current_hero(after, slot)
    if cur["row"] != row or cur["hero"] != hero or cur["hero_byte"] != hero or cur["summary_hero"] != hero:
        raise SaveError(f"after the edit the save reads {cur}")
    if after.occupancy() != before.occupancy() or after.last_slot() != before.last_slot():
        raise SaveError("slot bookkeeping changed")
    if after.steamid() != before.steamid():
        raise SaveError("SteamID changed")


@dataclass
class HeroResult:
    status: str                      # set | already_set | unsupported | refused | failed | restored
    detail: str = ""
    hero: Optional[int] = None
    row: Optional[int] = None
    previous: Optional[int] = None
    files: List[str] = field(default_factory=list)
    backups: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status in ("set", "already_set")


def set_current_hero(path, roots: Iterable, game_running: Callable[[], bool], hero: int, backups: int = 1,
                     include_bak: bool = True, equipment: bool = True, require_kit: bool = False,
                     exts: Iterable[str] = ("sl2",)) -> HeroResult:
    """Make an AP save (and its .bak) start as Nightfarer `hero` (1..10): CharaInitParam row (+0xE8, default garb
    unless the save already has that hero), heroId (+0xC7), body type (+0xBE), the profile-summary copies and, with
    equipment (default), the equipped kit: the old hero's default kit becomes the new hero's (_kit_edits).
    require_kit (the companion, 0.0.123): when the kit can't follow, change nothing and return "unsupported", so the new
    hero's body never wears the old hero's gear.
    Game closed only; same all-or-nothing, verify-from-disk and restore rules as clean_vanilla_slot. The untouched
    file is kept as <name>.pre-hero. exts: the save extensions allowed (default sl2; co-op passes Seamless's)."""
    try:
        hero = int(hero)
    except (TypeError, ValueError):
        return HeroResult("refused", f"hero must be 1..{len(HERO_NAMES)}")
    if not 1 <= hero <= len(HERO_NAMES):
        return HeroResult("refused", f"hero must be 1..{len(HERO_NAMES)}")
    return _update_hero_save(path, roots, game_running, hero, backups, include_bak, equipment, require_kit, exts)


def restore_finale_props(path, roots, game_running, borrowers) -> HeroResult:
    """Reconcile Return to defaults with the current actor in each solo AP save."""
    return _update_hero_save(path, roots, game_running, None, 1, True, False, False, ("sl2",),
                             frozenset(borrowers))


def _update_hero_save(path, roots, game_running, hero, backups, include_bak, equipment, require_kit, exts,
                      borrowers=None):
    roots = list(roots)
    try:
        main = guard_save_path(path, roots, exts)
        files = [main]
        bak = main.with_name(main.name + ".bak")
        if include_bak and not main.name.lower().endswith(".bak") and bak.is_file():
            files.append(guard_save_path(bak, roots, exts))
    except PermissionError as e:
        return HeroResult("refused", str(e))
    if game_running():
        return HeroResult("refused", "Nightreign is running")
    if not main.is_file():
        return HeroResult("refused", f"{main.name} does not exist")
    plans, previous, row_main, kit_main = [], None, None, None
    try:
        for f in files:
            sig = _signature(f)
            raw = f.read_bytes()
            before = Save(raw, f.name)
            before.validate()
            slot = hero_slot(before)
            cur = current_hero(before, slot)
            previous = cur["hero"] if previous is None else previous
            edited = Save(raw, f.name)
            if borrowers is not None:
                row, edits, kit_note = _finale_default_art(edited, slot, cur, borrowers)
            else:
                row, edits, kit_note = _hero_edits(edited, slot, hero, None, equipment)
            if require_kit and kit_note.startswith("kit left as is"):
                return HeroResult("unsupported", f"{HERO_NAMES[hero - 1]}: {kit_note}", hero=hero,
                                  previous=cur["hero"])
            row_main = row if row_main is None else row_main
            kit_main = kit_note if kit_main is None else kit_main
            if all(bytes(edited.entries[i].plain[o:o + len(d)]) == d for i, o, d in edits):
                plans.append((f, sig, raw, None))
                continue
            for idx, off, data in edits:
                edited.entries[idx].plain[off:off + len(data)] = data
            new = edited.build()
            verify_hero(before, Save(new, f.name), slot, row_hero(row), row, edits)
            plans.append((f, sig, raw, (before, slot, row, edits, new)))
    except (SaveError, OSError, ValueError, struct.error) as e:
        return HeroResult("refused", str(e))
    name = HERO_NAMES[hero - 1] if hero is not None else "stock ultimate art"
    if all(p[3] is None for p in plans):
        return HeroResult("already_set", f"already {name}", hero=hero, row=row_main, previous=previous,
                          files=[str(f) for f, *_ in plans])
    if game_running():
        return HeroResult("refused", "Nightreign is running")
    written, made = [], []
    try:
        for f, sig, raw, edit in plans:
            if edit is None:
                continue
            if _signature(f) != sig:
                raise SaveError(f"{f.name} changed while it was being prepared")
            backup = _rotate_backups(f, max(1, backups), HERO_BACKUP_SUFFIX)
            _write_atomic(backup, raw)
            if backup.read_bytes() != raw:
                raise SaveError(f"backup {backup.name} could not be verified")
            made.append(str(backup))
            written.append((f, raw))
            before, slot, row, edits, new = edit
            _write_atomic(f, new)
            verify_hero(before, Save(f.read_bytes(), f.name), slot, row_hero(row), row, edits)
    except Exception as e:  # put every file already replaced back, byte for byte
        problems = []
        for f, raw in written:
            try:
                _write_atomic(f, raw)
                if f.read_bytes() != raw:
                    problems.append(f.name)
            except OSError as err:
                problems.append(f"{f.name} ({err})")
        if problems:
            return HeroResult("failed", f"{e}; could not restore {', '.join(problems)} (copies: {', '.join(made)})",
                              backups=made)
        return HeroResult("restored", f"{e}; the save was put back unchanged", backups=made)
    return HeroResult("set", f"current Nightfarer {name} (CharaInitParam {row_main}); {kit_main}", hero=hero, row=row_main,
                      previous=previous, files=[str(f) for f, _s, _r, e in plans if e is not None], backups=made)


# ---------------------------------------------------------------- shippable template + rebind (0.0.123, shippable-template)
# The base template is a game-created save from a never-used Steam account (one fresh character in slot 0, tutorial
# skipped, quit in the Roundtable Hold). Its account SteamID64 is replaced by PLACEHOLDER_SID everywhere (UD10+0x08
# and one record inside the character slot), and rebind() writes the player's own SteamID64 there. The placeholder is
# the individual-account SteamID64 with account number 0, which no Steam account has.
PLACEHOLDER_SID = 0x0110000100000000          # individual account number 0, which no Steam account has
STEAM_BASE = PLACEHOLDER_SID
TEMPLATE_NAME = "Nightfarer"
REBIND_BACKUP_SUFFIX = ".pre-rebind"


def is_individual_sid(sid: int) -> bool:
    return PLACEHOLDER_SID < int(sid) < 0x0110000200000000


def set_name(s: Save, slot: int, name: str) -> list:
    """Rename slot's character: the profile-summary name (UD10) and the name at PGD+0x9C of every PlayerGameData copy.
    Returns the edited (entry, offset) list. Max 16 UTF-16 characters (0x22-byte field with terminator)."""
    enc = name.encode("utf-16le")
    if not name or len(enc) > NAME_LEN - 2:
        raise ValueError(f"name must be 1..{(NAME_LEN - 2) // 2} characters")
    field_bytes = enc + bytes(NAME_LEN - len(enc))
    pgds = find_pgd(s, slot)
    if not pgds:
        raise SaveError(f"slot {slot}: PlayerGameData not found")
    edits = []
    for p in pgds:
        o = p + PGD_NAME_OFF
        s.entries[slot].plain[o:o + NAME_LEN] = field_bytes
        edits.append((slot, o))
    o = _summary_off(slot)
    s._ud(USER_DATA_INDEX)[o:o + NAME_LEN] = field_bytes
    edits.append((USER_DATA_INDEX, o))
    return edits


def replace_sid(s: Save, old: int, new: int) -> list:
    """Byte-replace every 8-byte LE occurrence of old with new in every decrypted entry (EonaCat's rebind)."""
    hits = s.steamid_locations(old)
    nb = struct.pack("<Q", new)
    for idx, off in hits:
        s.entries[idx].plain[off:off + 8] = nb
    return hits


def check_template_shape(s: Save) -> int:
    """A base template: valid MD5s, exactly one character (active flags agree, Continue points at it), the placeholder
    SteamID at UD10+0x08 and inside that slot, no other SteamID64. Returns the character's slot."""
    s.validate()
    occ = s.occupancy()
    used = [i for i in CHAR_SLOTS if occ[i]]
    if len(used) != 1 or s.active_slots() != occ or s.last_slot() != used[0]:
        raise SaveError(f"not a one-character template (slots {occ}, flags {s.active_slots()}, last {s.last_slot()})")
    slot = used[0]
    if s.steamid() != PLACEHOLDER_SID:
        raise SaveError(f"template SteamID is {s.steamid()}, not the placeholder")
    locs = s.steamid_locations(PLACEHOLDER_SID)
    if (USER_DATA_INDEX, 0x08) not in locs or not any(i == slot for i, _ in locs):
        raise SaveError(f"placeholder locations {locs} lack UD10+0x08 or the character slot")
    for e in s.entries:
        buf = bytes(e.plain)
        i = buf.find(b"\x01\x00\x10\x01")
        while i >= 0:
            if i >= 4 and is_individual_sid(struct.unpack_from("<Q", buf, i - 4)[0]):
                raise SaveError(f"{e.name}+{i - 4:#x} holds a real-looking SteamID64")
            i = buf.find(b"\x01\x00\x10\x01", i + 1)
    return slot


def make_base_template(raw: bytes, name: Optional[str] = TEMPLATE_NAME, label: str = "source") -> bytes:
    """From a fresh one-character save (any account): placeholder SteamID everywhere, neutral name. Pure function."""
    s = Save(raw, label)
    s.validate()
    occ = s.occupancy()
    used = [i for i in CHAR_SLOTS if occ[i]]
    if len(used) != 1 or s.active_slots() != occ or s.last_slot() != used[0]:
        raise SaveError(f"source must hold exactly one character that Continue loads ({describe(s)})")
    old = s.steamid()
    if not is_individual_sid(old):
        raise SaveError(f"source SteamID {old} is not an individual account")
    hits = replace_sid(s, old, PLACEHOLDER_SID)
    if name:
        set_name(s, used[0], name)
    out = s.build()
    t = Save(out, "template")
    check_template_shape(t)
    if t.steamid_locations(PLACEHOLDER_SID) != hits:
        raise SaveError("placeholder locations differ from the source SteamID locations")
    return out


def rebind_bytes(template_raw: bytes, sid: int, label: str = "template") -> bytes:
    """Template bytes -> the same save bound to SteamID64 sid. Only the placeholder's 8-byte records and the MD5s
    change; verified from a fresh decrypt."""
    sid = int(sid)
    if not is_individual_sid(sid):
        raise SaveError(f"{sid} is not an individual-account SteamID64")
    s = Save(template_raw, label)
    slot = check_template_shape(s)
    before = Save(template_raw, label)
    hits = replace_sid(s, PLACEHOLDER_SID, sid)
    out = s.build()
    a = Save(out, "rebound")
    a.validate()
    if a.steamid() != sid or a.steamid_locations(sid) != hits or a.steamid_locations(PLACEHOLDER_SID):
        raise SaveError("rebind verification failed")
    for e in before.entries:  # nothing but the 8-byte records (and MD5) may differ
        x, y = bytearray(e.plain), bytearray(a.entries[e.index].plain)
        for idx, off in hits:
            if idx == e.index:
                y[off:off + 8] = x[off:off + 8]
        n = len(x)
        if x[:n - CHECKSUM_TAIL] != y[:n - CHECKSUM_TAIL] or x[n - 12:] != y[n - 12:]:
            raise SaveError(f"{e.name} changed outside the SteamID records")
    if a.occupancy() != before.occupancy() or a.last_slot() != slot or slot_name(a, slot) != slot_name(before, slot):
        raise SaveError("slot bookkeeping changed")
    return out


def unbind_bytes(raw: bytes, label: str = "save") -> bytes:
    """Inverse of rebind_bytes (tests and template maintenance): SteamID at UD10+0x08 -> placeholder everywhere."""
    s = Save(raw, label)
    s.validate()
    replace_sid(s, s.steamid(), PLACEHOLDER_SID)
    out = s.build()
    check_template_shape(Save(out, label))
    return out


@dataclass
class RebindResult:
    status: str                      # written | exists | refused | failed
    detail: str = ""
    steamid: Optional[int] = None
    files: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status in ("written", "exists")


def rebind(template, steamid64: int, out, overwrite: bool = False, with_bak: bool = True,
           exts: Iterable[str] = ("sl2",)) -> RebindResult:
    """Write out (and out.bak, as the game keeps both) = template bound to steamid64. Refuses NR0000* names, names
    that are not NR_AP*.<ext> (exts: default sl2; co-op passes Seamless's), and an existing out unless overwrite (then
    the old file is kept as .pre-rebind). Each written file is re-read and verified; on failure both are removed or
    restored."""
    try:
        src = _refuse_vanilla(template)
        dst = _refuse_vanilla(out)
        exts = [e.lower() for e in exts if isinstance(e, str) and 1 <= len(e) <= 120 and e.isalnum() and e.isascii()]
        if not dst.name.upper().startswith("NR_AP") or not any(dst.name.lower().endswith("." + e) for e in exts):
            raise PermissionError(f"refusing to write {dst.name}: only NR_AP*.{'/'.join(exts) or 'sl2'}")
        new = rebind_bytes(src.read_bytes(), steamid64, src.name)
    except (PermissionError, SaveError, OSError, ValueError, struct.error) as e:
        return RebindResult("refused", str(e))
    targets = [dst] + ([dst.with_name(dst.name + ".bak")] if with_bak else [])
    if not overwrite and any(t.exists() for t in targets):
        if dst.exists() and dst.read_bytes() == new:
            return RebindResult("exists", "already bound", int(steamid64), [str(t) for t in targets])
        return RebindResult("refused", f"{dst.name} already exists")
    previous = {t: t.read_bytes() for t in targets if t.exists()}
    written = []
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        for t, old in previous.items():
            _write_atomic(t.with_name(t.name + REBIND_BACKUP_SUFFIX), old)
        for t in targets:
            _write_atomic(t, new)
            written.append(t)
            if t.read_bytes() != new:
                raise SaveError(f"{t.name} could not be verified")
            chk = Save(t.read_bytes(), t.name)
            chk.validate()
            if chk.steamid() != int(steamid64):
                raise SaveError(f"{t.name} reads SteamID {chk.steamid()}")
    except Exception as e:
        for t in written:
            try:
                if t in previous:
                    _write_atomic(t, previous[t])
                else:
                    t.unlink()
            except OSError:
                pass
        return RebindResult("failed", str(e))
    return RebindResult("written", f"bound to {steamid64}", int(steamid64), [str(t) for t in targets])


def rebind_save(path, roots: Iterable, game_running: Callable[[], bool], steamid64: int,
                exts: Iterable[str] = ("sl2",)) -> RebindResult:
    """A player's own AP save (not the placeholder template) bound in place to steamid64, with its .bak: every 8-byte
    record of its current SteamID becomes the new one (replace_sid). Only NR_AP_*.<ext> names
    in roots (guard_save_path), never while the game runs. Each changed file is kept as <name>.pre-rebind, rebuilt,
    re-read and verified (same slots, no old SteamID left); on failure every file is put back."""
    try:
        p = guard_save_path(path, roots, exts)
        sid = int(steamid64)
        if not is_individual_sid(sid):
            raise SaveError(f"{sid} is not an individual-account SteamID64")
        if game_running():
            raise SaveError("the game is running")
        targets = [p] + [b for b in (p.with_name(p.name + ".bak"),) if b.is_file()]
        planned = {}
        for t in targets:
            raw = t.read_bytes()
            s = Save(raw, t.name)
            s.validate()
            old = s.steamid()
            if old == sid:
                continue
            if not is_individual_sid(old):
                raise SaveError(f"{t.name} holds SteamID {old}, not an individual account")
            before = Save(raw, t.name)
            hits = replace_sid(s, old, sid)
            out = s.build()
            a = Save(out, "rebound")
            a.validate()
            if (a.steamid() != sid or a.steamid_locations(old) or a.steamid_locations(sid) != hits
                    or a.occupancy() != before.occupancy() or a.last_slot() != before.last_slot()):
                raise SaveError(f"{t.name}: rebind verification failed")
            planned[t] = (raw, out)
    except (PermissionError, SaveError, OSError, ValueError, struct.error) as e:
        return RebindResult("refused", str(e))
    if not planned:
        return RebindResult("exists", "already bound", sid, [str(t) for t in targets])
    written = []
    try:
        for t, (raw, out) in planned.items():
            _write_atomic(t.with_name(t.name + REBIND_BACKUP_SUFFIX), raw)
            _write_atomic(t, out)
            written.append(t)
            if t.read_bytes() != out or Save(t.read_bytes(), t.name).steamid() != sid:
                raise SaveError(f"{t.name} could not be verified")
    except Exception as e:
        for t in written:
            try:
                _write_atomic(t, planned[t][0])
            except OSError:
                pass
        return RebindResult("failed", str(e))
    return RebindResult("written", f"bound to {sid}", sid, [str(t) for t in planned])


class AmbiguousSteamID(SaveError):
    def __init__(self, msg, candidates):
        super().__init__(msg)
        self.candidates = candidates


def _loginusers(path=None) -> dict:
    """SteamID64 -> {key: value} from Steam's config/loginusers.vdf (flat parse of the users block)."""
    import re
    cands = [path] if path else []
    for env in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(env):
            cands.append(os.path.join(os.environ[env], "Steam", "config", "loginusers.vdf"))
    for c in cands:
        if c and os.path.isfile(c):
            txt = Path(c).read_text(encoding="utf-8", errors="replace")
            return {int(m.group(1)): dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', m.group(2)))
                    for m in re.finditer(r'"(7656\d{13})"\s*\{(.*?)\}', txt, re.S)}
    return {}


def _steam_active_user() -> Optional[int]:
    """SteamID64 of the account logged into the running Steam client (HKCU ActiveProcess\\ActiveUser), else None."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as k:
            acc = int(winreg.QueryValueEx(k, "ActiveUser")[0])
        return STEAM_BASE + acc if acc else None
    except (ImportError, OSError, ValueError):
        return None


def detect_steamid(appdata: Optional[str] = None, loginusers: Optional[str] = None,
                   active_user: Optional[Callable[[], Optional[int]]] = None) -> int:
    """The player's SteamID64 = the name of their %APPDATA%\\Nightreign\\<steamid64> folder. One folder: that one.
    Several: the one loginusers.vdf marks MostRecent=1, else the account the running Steam client is logged into.
    Otherwise raises AmbiguousSteamID (candidates attached, newest loginusers timestamp first) so the caller asks."""
    import re
    root = Path(appdata or os.environ.get("APPDATA", "")) / "Nightreign"
    folders = sorted(int(p.name) for p in root.iterdir() if p.is_dir() and re.fullmatch(r"7656\d{13}", p.name)
                     and is_individual_sid(int(p.name))) if root.is_dir() else []
    if not folders:
        raise SaveError(f"no SteamID folder in {root} (start Nightreign once from Steam first)")
    if len(folders) == 1:
        return folders[0]
    users = _loginusers(loginusers)
    recent = [sid for sid in folders if users.get(sid, {}).get("MostRecent") == "1"]
    if len(recent) == 1:
        return recent[0]
    active = (active_user or _steam_active_user)()
    if active in folders:
        return active
    order = sorted(folders, key=lambda sid: -int(users.get(sid, {}).get("timestamp", "0") or 0))
    raise AmbiguousSteamID(f"several Nightreign save folders ({', '.join(map(str, order))}); "
                           "choose the account you play on", order)



def is_rebound_base(raw: bytes, base_raw: bytes) -> bool:
    """True if raw is exactly base_raw bound to raw's own SteamID (a template installed from the shipped base and
    never played): unbinding it gives the base back byte for byte."""
    try:
        return unbind_bytes(raw) == base_raw
    except (SaveError, ValueError, struct.error):
        return False


def _game_running_tasklist() -> bool:
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq nightreign.exe"], capture_output=True, text=True)
    except Exception:
        return True
    return out.returncode != 0 or "nightreign.exe" in (out.stdout or "").lower()


def _main(argv) -> int:
    """python -I nr_save.py show <save>
    python -I nr_save.py sethero <NR_AP_*.sl2> <1..10>   (game closed; edits that file and its .bak, keeps .pre-hero)
    python -I nr_save.py rebind <base_template.sl2> <out NR_AP_*.sl2> [steamid64|auto]   (writes out and out.bak)
    python -I nr_save.py whoami                           (the SteamID64 rebind would use)"""
    if len(argv) == 2 and argv[0] == "show":
        s = Save.load(argv[1])
        s.validate()
        print(describe(s))
        cur = current_hero(s)
        cur["pgd"] = [hex(p) for p in cur["pgd"]]
        print(cur, HERO_NAMES[cur["hero"] - 1] if cur["hero"] else "?")
        kit = current_kit(s, cur["slot"])
        print("kit (ChrAsm slot: id / gaitem id):",
              " ".join(f"{k}:{i}" + ("" if g in (None, i & 0x0FFFFFFF) else f"/{g}!") for k, (i, h, g) in kit.items()))
        return 0
    if len(argv) == 3 and argv[0] == "sethero":
        p = Path(argv[1]).resolve()
        r = set_current_hero(p, [p.parent], _game_running_tasklist, int(argv[2]))
        print(r)
        return 0 if r.ok else 1
    if len(argv) in (3, 4) and argv[0] == "rebind":
        sid = int(argv[3]) if len(argv) == 4 and argv[3] != "auto" else detect_steamid()
        r = rebind(argv[1], sid, argv[2])
        print(r)
        return 0 if r.ok else 1
    if len(argv) == 1 and argv[0] == "whoami":
        print(detect_steamid())
        return 0
    print(_main.__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
