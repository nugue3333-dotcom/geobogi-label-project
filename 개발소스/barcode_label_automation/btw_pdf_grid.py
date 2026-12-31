"""PDF417 level 5 on subpixel BarTender previews.

Match the two row indicators and visible codeword runs first. Candidate
fields may narrow ambiguous cells. A payload is accepted only if every
visible cell and all 64 parity checks agree, and ZXing decodes it.
"""

import re
import struct
from itertools import islice, product
import numpy as np
import zxingcpp as zx
from .btw_matrix import _WORDS as pats, _bits as bits
from . import btw_fields
from .btw_fields import _value


def strings(d):
    for m in islice(re.finditer(b"\xff\xfe\xff", d), 16000):
        try:
            s, _ = _value(d, m.start())
        except (IndexError, ValueError, struct.error):
            continue
        yield m.start(), s


def getnamed(d):
    """Use only matching name pairs with bounded literal caches."""
    ss = list(strings(d))
    vals = {}
    for j, (pos, k) in enumerate(ss[:-1]):
        if ss[j + 1][1] != k or not re.fullmatch("[a-zA-Z0-9]{2,32}", k):
            continue
        off = d.find(btw_fields.VALUE, pos, pos + 1700)
        if off < 0:
            continue
        try:
            v = btw_fields._candidate(d, off + len(btw_fields.VALUE), 88634)
        except (IndexError, ValueError, struct.error):
            continue
        if v:
            vals[k] = v
    return vals


UP = "ABCDEFGHIJKLMNOPQRSTUVWXYZ "
LO = UP.lower()
MX = "0123456789&\r\t,:#-.$/+%*=^"
PN = ";<>@[\\]_`~!\r\t,:\n-.$/\"|*()?{}'"


def step(md, v):
    s = ""
    mode, shift = md
    for c in divmod(v, 30):
        m = shift or mode
        shift = ""
        if m in "UL":
            if c < 27:
                s += (UP if m == "U" else LO)[c]
            elif c == 27:
                if m == "U":
                    mode = "L"
                else:
                    shift = "U"
            elif c == 28:
                mode = "M"
            else:
                shift = "P"
        elif m == "M":
            if c < 25:
                s += MX[c]
            elif c == 25:
                mode = "P"
            elif c == 26:
                s += " "
            elif c == 27:
                mode = "L"
            elif c == 28:
                mode = "U"
            else:
                shift = "P"
        else:
            if c < 29:
                s += PN[c]
            else:
                mode = "U"
    return s, (mode, shift)


def wanted(f, rec):

    ls = []
    for k, s in islice(strings(rec), 1600):
        if s in f:
            ls.append(f[s])
        elif s.startswith("«") or s in ("[(>", "+", "/"):
            ls.append(s.replace("«GS»", "\x1d").replace("«RS»", "\x1e").replace("«EOT»", "\x04"))
        elif s == "DateShipped":
            ls.append("????")
    return "".join(ls)[:1600].replace("[(>[(>", "[(>").replace("++", "+").replace("//", "/")


def walk(opts, want, pos=0, j0=1, mode="U"):
    paths = [((mode, ""), pos, [])]
    for j in range(j0, len(opts) - 64):
        new = []
        for md, ix, seq in paths:
            for v in opts[j]:
                if md[0] == "B":
                    if v < 256:
                        t, st = chr(v), md
                    elif v == 900:
                        t, st = "", ("U", "")
                    else:
                        continue
                elif md[0] == "S":
                    if v >= 256:
                        continue
                    t, st = chr(v), (md[1], "")
                elif v < 900:
                    t, st = step(md, v)
                elif v == 913:
                    t, st = "", ("S", md[0])
                elif v == 900:
                    t, st = "", ("U", "")
                elif v == 901:
                    t, st = "", ("B", "")
                else:
                    continue
                if ix + len(t) <= len(want) and all(c == d or d == "?" for c, d in zip(t, want[ix:])):
                    new.append((st, ix + len(t), seq + [v]))
        if not new:
            break
        paths = new[:30]
    return paths


def narrow(opts, w):
    """Match long text segments to allowed word sequences, starting at field separators."""
    anchors = []
    for j, c in islice(((j, c) for j, c in enumerate(w) if j == 0 or c == "\x1d"), 48):
        best = []
        for k in (
            [1]
            if j == 0
            else [k for k in range(1, len(opts) - 64) if 913 in opts[k] or 901 in opts[k]][:48]
        ):
            for m in ("U", "M", "L"):
                p = walk(opts, w, j, k, m)
                size = len(p[0][2])
                if size >= 8:
                    best.append((size, j, k, m, p))
        if best:
            anchors.append(max(best, key=lambda v: v[0]))
    covered = set()
    for size, j, k, m, p in sorted(anchors, key=lambda v: -v[0]):
        if k in covered:
            continue
        for t, letters in enumerate(zip(*(z[2] for z in p)), k):
            if t not in covered:
                opts[t] = sorted(set(letters))
                covered.add(t)


def complete(options, ncheck=64):
    # PDF417 parity equations for the missing barcode codewords.
    if any(not s for s in options):
        return
    positions = sorted((i for i, x in enumerate(options) if len(x) != 1), key=lambda j: -len(options[j]))
    u = min(ncheck, len(positions))
    if len(positions) > ncheck + 14:
        return
    uncertain = positions[u:]
    positions = positions[:u]
    count = 1
    for j in uncertain:
        count *= len(options[j])
    if count > 16384:
        return
    seq = np.array([o[0] if len(o) == 1 else 0 for o in options], int)
    v = np.array([pow(3, j, 929) for j in reversed(range(len(seq)))], int)
    cols = np.empty((ncheck, len(seq)), int)
    cols[0] = v
    for j in range(1, ncheck):
        cols[j] = (cols[j - 1] * v) % 929
    mat = np.column_stack([cols[:, positions], -cols[:, uncertain], (-cols @ seq) % 929])
    for j in range(u):
        mat[j] = (mat[j] * pow(int(mat[j, j]), -1, 929)) % 929
        factors = mat[:, j].copy()
        factors[j] = 0
        mat = (mat - factors[:, None] * mat[j]) % 929
    possible = np.array(list(product(*(options[k] for k in uncertain))), int)
    for j, k in enumerate(positions):
        values = (possible @ mat[j, u:-1] + mat[j, -1]) % 929
        possible = possible[np.isin(values, options[k])]
        if not len(possible):
            return
    if len(possible) != 1:
        return
    seq[uncertain] = possible[0]
    seq[positions] = (mat[:u, u:-1] @ possible[0] + mat[:u, -1]) % 929
    if not (cols @ seq % 929).any() and all(v in opt for v, opt in zip(seq, options)):
        return seq


def header(n, h, level):
    a = np.arange(h)
    flags = np.array([(h - 1) // 3, 3 * level + (h - 1) % 3, n - 4])
    return np.c_[a // 3 * 30 + flags[a % 3], a // 3 * 30 + flags[(a + 2) % 3]]


def starts(words):
    pts = np.where(np.diff(np.pad(words.reshape(-1, 17), ((0, 0), (1, 1))), axis=1) != 0)[1].reshape(
        -1, 8
    )
    return pts[:, ::2], pts[:, 1::2] - pts[:, ::2]


start, width = starts(pats)


def scan(a, n):
    """Reconstruct independently rounded run starts and widths at 0.8–0.91 pixels per module."""
    h, w = a.shape
    header_pairs = header(n, h, 5)
    cache = {}

    def match(j, x0):
        s = x0[start] - x0[0]
        lens = np.array([0, 1, 2, 2, 3, 4, 5])[width]
        words = np.bitwise_or.reduce((((1 << lens) - 1) << s), axis=1).reshape(3, 929) & (
            (1 << (x0[-1] - x0[0])) - 1
        )
        observed = a[:, x0[0] : x0[-1]].astype(int) @ (1 << np.arange(x0[-1] - x0[0]))
        if j in (1, n - 1):
            score = int((words[np.arange(h) % 3, header_pairs[:, 0 if j == 1 else 1]] != observed).sum())
            return score, []
        res = [np.flatnonzero(words[k % 3] == v).tolist() for k, v in enumerate(observed)]
        return sum(not o for o in res), res

    best = 0
    out = {}
    for startph in np.arange(-0.12, 0.121, 0.015):
        for endph in np.arange(-0.5, 0.49, 0.015):
            p = np.rint(np.arange(n * 17 + 1) * (w + endph - startph) / n / 17 + startph).astype(int)
            err = 0
            opts = []
            for j in [1, n - 1] + list(range(2, n - 1)):
                x0 = p[j * 17 : j * 17 + 18]
                key = x0.tobytes()
                if key not in cache:
                    cache[key] = match(j, x0)
                e, o = cache[key]
                err += e
                if o:
                    opts.append(o)
                if err > best:
                    break
            else:
                if len(out) > 24:
                    return 1, []
                out[p.tobytes()] = (startph, endph, [v for row in zip(*opts) for v in row])
    return best, list(out.values())


def assemble(idx):
    h = len(idx)
    groups = np.arange(h) % 3
    return np.column_stack(
        [
            np.tile(bits(0x1FEA8, 17), (h, 1)),
            pats[groups[:, None], idx].reshape(h, -1),
            np.tile(bits(0x3FA29, 18), (h, 1)),
        ]
    )


def _consistent(opts, suggestion):
    opts = [list(o) for o in opts]
    size = len(opts) - 64
    if size < 18 or size not in opts[0]:
        return
    opts[0] = [size]
    if suggestion and suggestion.startswith("[(>"):
        narrow(opts, suggestion)
    else:
        # ISO 15434 envelope. The prefix and separators must be among
        # observed alternatives, not substituted for missing cells.
        for j, k in enumerate([874, 894, 872, 901, 30, 48, 54, 29, 900], 1):
            if k not in opts[j]:
                return
            opts[j] = [k]
        for j in range(10, size - 1):
            if 913 in opts[j] and 29 in opts[j + 1]:
                opts[j] = [913]
                opts[j + 1] = [29]
        for j in range(size - 1, size - 4, -1):
            if 900 not in opts[j]:
                break
            opts[j] = [900]
    return complete(opts)


def recover_grid(gray, hint, x, y):
    from .btw_codes import _stacked_regions

    results = {}
    tries = 0
    for box, w, modules in _stacked_regions(gray, sparse=True):
        l, t, r, b = box
        if (
            abs(l + (r - l) * (hint["anchor"] % 3) / 2 - x) > 3
            or abs(t + (b - t) * (hint["anchor"] // 3) / 2 - y) > 3
        ):
            continue
        a = gray[t:b, l : l + w] < 128
        a = a[np.r_[0, 1 + np.flatnonzero((a[:-1] != a[1:]).any(1))]]
        n = modules // 17
        if not 10 <= len(a) <= 60 or not 82 <= (n - 3) * len(a) <= 700:
            continue
        tries += 1
        if tries > 3:
            break
        error, grids = scan(a, n)
        if error:
            continue
        for _, _, options in grids:
            seq = _consistent(options, hint.get("pdf_suggestion", ""))
            if seq is None:
                continue
            left, right = header(n, len(a), 5).T
            cells = seq.reshape(-1, n - 3)
            grid = assemble(np.column_stack([left, cells, right]))
            raster = (
                np.pad((1 - grid.astype(np.uint8)).repeat(4, 1).repeat(12, 0), 32, constant_values=1)
                * 255
            )
            hits = zx.read_barcodes(
                raster,
                formats=zx.BarcodeFormat.PDF417,
                try_rotate=False,
                try_downscale=False,
                try_invert=False,
            )
            if len(hits) == 1 and hits[0].valid and hits[0].bytes.startswith((b"[)>\x1e", b"[(>\x1e")):
                results[bytes(hits[0].bytes)] = (hits[0], box)
    if len(results) == 1:
        return next(iter(results.values()))
