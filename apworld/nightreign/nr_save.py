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
# ctypes, which the frozen Archipelago build ships). The SteamID rebind of the original is not included.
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
# Slot bookkeeping in the decrypted USER_DATA010 (and the copy in USER_DATA011), found by diffing JP's AP saves.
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


def guard_save_path(path, roots: Iterable) -> Path:
    """Only NR_AP*.sl2 / NR_AP*.sl2.bak directly inside one of roots (the game's save folder, the AP template
    folder). Never NR0000*, never anything else."""
    p = _refuse_vanilla(path)
    name = p.name
    if not name.upper().startswith("NR_AP") or not (name.lower().endswith(".sl2") or name.lower().endswith(".sl2.bak")):
        raise PermissionError(f"refusing to edit {name}: only NR_AP*.sl2 saves")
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


def _rotate_backups(p: Path, keep: int) -> Path:
    first = p.with_name(p.name + BACKUP_SUFFIX)
    names = [first] + [p.with_name(f"{p.name}{BACKUP_SUFFIX}.{n}") for n in range(1, keep)]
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
                       include_bak: bool = True) -> CleanResult:
    """Remove the game's copy of the normal character (slot 0) from an AP save and its .bak, so Continue loads the AP
    character. All or nothing: each edit is verified from a fresh decrypt of the file on disk; on any failure every
    file is put back byte for byte. The untouched original is kept beside it as <name>.pre-clean (rotated)."""
    roots = list(roots)
    try:
        main = guard_save_path(path, roots)
    except PermissionError as e:
        return CleanResult("refused", str(e))
    files = [main]
    bak = main.with_name(main.name + ".bak")
    if include_bak and not main.name.lower().endswith(".bak") and bak.is_file():
        try:
            files.append(guard_save_path(bak, roots))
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
