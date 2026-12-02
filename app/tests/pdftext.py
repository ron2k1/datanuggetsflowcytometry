"""The pages of a PDF matplotlib wrote, read with the standard library: each page's MediaBox and
its text, one string per BT..ET block in the order drawn (matplotlib draws each text in a block of
its own). matplotlib 3.11 shows TrueType text (fonttype 42) as two-byte codes of a font subset,
and a block can switch subsets with Tf, so every string is decoded through its font's ToUnicode
CMap; a font without one is read as UTF-16BE, as matplotlib before 3.11 wrote it. The spacing
numbers of TJ are dropped. Neither poppler nor pypdf is needed, which matters because the app's
lock has neither. tests/test_report_pdf.py checks the reader on a PDF of known text, so a change
in how matplotlib writes text fails there instead of making the report's checks pass vacuously."""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field

OBJ = re.compile(rb"(\d+) 0 obj\s*(.*?)\s*endobj", re.DOTALL)
STREAM = re.compile(rb">>\s*stream\r?\n")
REF = re.compile(rb"(\d+) 0 R")
NAMED_REF = re.compile(rb"/([^\s/<>\[\]()]+)\s+(\d+) 0 R")
WS = b" \t\r\n\f\x00"
DELIM = b"()<>[]{}/%"
ESCAPES = {ord("n"): b"\n", ord("r"): b"\r", ord("t"): b"\t", ord("b"): b"\b", ord("f"): b"\f"}
SHOW = {b"Tj", b"TJ", b"'", b'"'}


@dataclass
class Page:
    box: list[float]
    texts: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.texts)


@dataclass
class CMap:
    width: int  # bytes per code
    chars: dict[int, str]

    def decode(self, s: bytes) -> str:
        w = self.width
        return "".join(
            self.chars.get(int.from_bytes(s[k : k + w], "big"), "�") for k in range(0, len(s), w)
        )  # fmt: skip


def objects(pdf: bytes) -> dict[int, tuple[bytes, bytes | None]]:
    """Every object: its dictionary (or value), and its stream inflated (None without one).
    A stream's length is its /Length, direct or a reference to an object holding it."""
    raw = {int(m.group(1)): m.group(2) for m in OBJ.finditer(pdf)}
    out = {}
    for num, body in raw.items():
        s = STREAM.search(body)
        if s is None or not body.lstrip().startswith(b"<<"):
            out[num] = (body, None)
            continue
        head = body[: s.start() + 2]
        m = re.search(rb"/Length\s+(\d+)(\s+0\s+R)?", head)
        length = int(raw[int(m.group(1))].strip()) if m.group(2) else int(m.group(1))
        data = body[s.end() : s.end() + length]
        if b"/FlateDecode" in head:
            data = zlib.decompress(data)
        out[num] = (head, data)
    return out


def _literal(data: bytes, i: int) -> tuple[bytes, int]:
    """The literal string starting at data[i] == '(' and the index past its ')'."""
    out, depth, i = bytearray(), 1, i + 1
    while True:
        c = data[i]
        if c == 0x5C:  # backslash
            n = data[i + 1]
            if n in ESCAPES:
                out += ESCAPES[n]
                i += 2
            elif 0x30 <= n <= 0x37:
                j = i + 1
                while j < i + 4 and 0x30 <= data[j] <= 0x37:
                    j += 1
                out.append(int(data[i + 1 : j], 8) & 0xFF)
                i = j
            elif n in (0x0A, 0x0D):  # a line continued
                i += 2 + (n == 0x0D and data[i + 2] == 0x0A)
            else:
                out.append(n)
                i += 2
            continue
        if c == 0x28:
            depth += 1
        elif c == 0x29:
            depth -= 1
            if depth == 0:
                return bytes(out), i + 1
        out.append(c)
        i += 1


def _hex(h: bytes) -> bytes:
    h = re.sub(rb"\s", b"", h)
    return bytes.fromhex((h + b"0" * (len(h) % 2)).decode())


def tokens(data: bytes):
    """(kind, value) of a content stream or CMap: 'str' (bytes), 'name', 'num', 'op'."""
    i, n = 0, len(data)
    while i < n:
        c = data[i]
        if c in WS:
            i += 1
        elif c == 0x25:  # a comment, to the end of its line
            j = data.find(b"\n", i)
            i = n if j < 0 else j
        elif c == 0x28:
            s, i = _literal(data, i)
            yield "str", s
        elif data.startswith(b"<<", i) or data.startswith(b">>", i):
            yield "op", data[i : i + 2]
            i += 2
        elif c == 0x3C:
            j = data.index(b">", i)
            yield "str", _hex(data[i + 1 : j])
            i = j + 1
        elif c in b"[]{}":
            yield "op", data[i : i + 1]
            i += 1
        else:
            j = i + 1
            while j < n and data[j] not in WS and data[j] not in DELIM:
                j += 1
            word = data[i:j]
            if c == 0x2F:
                yield "name", word[1:]
            elif re.fullmatch(rb"[+-]?(\d+\.?\d*|\.\d+)", word):
                yield "num", float(word)
            else:
                yield "op", word
            i = j


def cmap(data: bytes) -> CMap:
    """A ToUnicode CMap's codes: its bfchar pairs and bfrange runs, either form of range."""
    width, chars = 2, {}
    toks = list(tokens(data))
    k = 0
    while k < len(toks):
        kind, v = toks[k]
        if (kind, v) == ("op", b"begincodespacerange"):
            width = len(toks[k + 1][1])
        elif (kind, v) == ("op", b"beginbfchar"):
            k += 1
            while toks[k] != ("op", b"endbfchar"):
                chars[int.from_bytes(toks[k][1], "big")] = toks[k + 1][1].decode("utf-16-be")
                k += 2
        elif (kind, v) == ("op", b"beginbfrange"):
            k += 1
            while toks[k] != ("op", b"endbfrange"):
                lo, hi = (int.from_bytes(toks[k + j][1], "big") for j in (0, 1))
                if toks[k + 2] == ("op", b"["):
                    k += 3
                    for code in range(lo, hi + 1):
                        chars[code] = toks[k][1].decode("utf-16-be")
                        k += 1
                    k += 1  # the ]
                else:
                    first = toks[k + 2][1].decode("utf-16-be")
                    for code in range(lo, hi + 1):
                        chars[code] = first[:-1] + chr(ord(first[-1]) + code - lo)
                    k += 3
            continue
        k += 1
    return CMap(width, chars)


def fonts(objs: dict) -> dict[bytes, CMap | None]:
    """Each font resource name with its ToUnicode CMap (None without one)."""
    out = {}
    for d, _ in objs.values():
        for name, num in NAMED_REF.findall(d):
            target = objs.get(int(num), (b"", None))[0]
            if not re.search(rb"/Type\s*/Font\b", target):
                continue
            m = re.search(rb"/ToUnicode\s+(\d+) 0 R", target)
            out[name] = cmap(objs[int(m.group(1))][1]) if m else None
    return out


def texts(content: bytes, faces: dict[bytes, CMap | None]) -> list[str]:
    """The text of each BT..ET block of a content stream, each string decoded by its font."""
    out, run, font, args = [], None, None, []
    for kind, v in tokens(content):
        if kind != "op" or v in (b"[", b"]"):
            args.append((kind, v))
            continue
        if v == b"BT":
            run = []
        elif v == b"ET":
            if run is not None:
                out.append("".join(run))
            run = None
        elif v == b"Tf":
            font = faces.get(next(x for k, x in args if k == "name"))
        elif v in SHOW and run is not None:
            for k, x in args:
                if k == "str":
                    run.append(font.decode(x) if font else x.decode("utf-16-be", "replace"))
        args = []
    return out


def read(pdf: bytes) -> list[Page]:
    """The pages in order, each with its MediaBox and text."""
    objs = objects(pdf)
    faces = fonts(objs)
    root = next(
        num for num, (d, _) in objs.items()
        if re.search(rb"/Type\s*/Pages\b", d) and b"/Parent" not in d
    )  # fmt: skip

    def leaves(num: int) -> list[int]:
        d = objs[num][0]
        if not re.search(rb"/Type\s*/Pages\b", d):
            return [num]
        kids = re.search(rb"/Kids\s*\[(.*?)\]", d, re.DOTALL).group(1)
        return [p for k in REF.findall(kids) for p in leaves(int(k))]

    def box(num: int) -> list[float]:
        d = objs[num][0]
        m = re.search(rb"/MediaBox\s*\[(.*?)\]", d, re.DOTALL)
        if m is None:
            return box(int(re.search(rb"/Parent\s+(\d+) 0 R", d).group(1)))
        return [float(x) for x in m.group(1).split()]

    pages = []
    for num in leaves(root):
        d = objs[num][0]
        m = re.search(rb"/Contents\s*(\[.*?\]|\d+ 0 R)", d, re.DOTALL)
        refs = [int(r) for r in REF.findall(m.group(1))] if m else []
        content = b"\n".join(objs[r][1] or b"" for r in refs)
        pages.append(Page(box(num), texts(content, faces)))
    return pages
