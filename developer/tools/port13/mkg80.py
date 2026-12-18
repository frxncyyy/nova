#!/usr/bin/env python3
"""mkg80.py -- generic model-port relocator: map NOVA's firmware addresses to G80 and report the gap.

The G80 analogue of mkv13.py. NOVA source carries GX80 v1.2 addresses; g80_portmap.tsv is keyed on GX80
v1.3. PortReloc composes the two legs in one call:

    v12 addr --[fwreloc, must be 'high']--> v13 addr --[g80_portmap.tsv]--> g80 addr

A NOVA address is RESOLVED iff both legs succeed. Anything else is UNRESOLVED (the v12->v13 leg refused,
or there is no v13->g80 portmap entry). This is the honest gap for a buildable G80 NOVA.BIN.

Modes:
  (default)  gap report: collect every firmware-address literal in the tree (extract_addrs), run PortReloc,
             tally resolved / unresolved by region, and write g80_gap.tsv (every address, leg that failed).
  --write DST  additionally rewrite the tree to DST with g80 addresses (like mkv13), refusing unless every
             address resolves (or --force). Only useful once the toolchain is present to compile it.

PortReloc is the reusable "generic RelocPort" the porting design calls for: cameras 2-4 only swap the
portmap + per-model images.
"""
from __future__ import annotations
import os, sys, argparse
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import extract_addrs as X                                           # noqa: E402
from fwreloc import Reloc                                           # noqa: E402

PORTMAP = os.path.join(HERE, "g80_portmap.tsv")


def load_portmap(path=PORTMAP):
    m = {}
    with open(path) as fh:
        for ln in fh.read().splitlines()[1:]:
            f = ln.split("\t")
            if len(f) < 2:
                continue
            try:
                m[int(f[0], 16) & ~1] = int(f[1], 16)
            except ValueError:
                continue
    return m


class PortReloc:
    """Reloc-compatible (reloc/bytes12/bytes13/region) but target = G80 via v12->v13->g80."""

    def __init__(self, portmap=None):
        self.R = Reloc()
        self.pm = portmap if portmap is not None else load_portmap()
        # supplementary v13->g80 maps merged on top of the program portmap:
        #   ram_map.tsv   RAM addresses from literal-pair voting
        #   g80_extra.tsv program refs from the full BSim matcher (resolve_more.py)
        for fn in ("ram_map.tsv", "ram_interp.tsv", "g80_extra.tsv", "g80_postboot.tsv"):
            p = os.path.join(HERE, fn)
            if not os.path.exists(p):
                continue
            for ln in open(p).read().splitlines()[1:]:
                f = ln.split("\t")
                if len(f) >= 2:
                    try:
                        self.pm.setdefault(int(f[0], 16) & ~1, int(f[1], 16))
                    except ValueError:
                        pass
        # g80_override.tsv: hand-verified v13->g80 entries that REPLACE a wrong portmap/extra entry (setdefault above
        # never overrides). Each row is proven on hardware or by an exact structural twin; source column says which.
        p = os.path.join(HERE, "g80_override.tsv"); self.verified = set(); self.exact = {}
        ODD_CODE_OK = set()   # (none) odd override keys that are Thumb code pointers would go here
        if os.path.exists(p):
            for ln in open(p).read().splitlines()[1:]:
                f = ln.split("\t")
                if len(f) >= 2:
                    try:
                        k, v = int(f[0], 16), int(f[1], 16)
                        if k & 1 and not v & 1 and k not in ODD_CODE_OK:   # odd data byte whose G80 twin is even: exact, no low-bit carry
                            self.exact[k] = v
                        else:
                            self.pm[k & ~1] = v
                        self.verified.add(v & ~1)
                    except ValueError:
                        pass
        # G80 program image, for enc (original-byte) replacement at the g80-relocated site
        import glob
        g80 = None
        for c in ("firmware/preserved/g80_decrypted", "firmware/g80_decrypted"):
            p = os.path.join(self.R_root(), c, "program.plaintext.bin")
            if os.path.exists(p):
                g80 = open(p, "rb").read(); break
        self.g80img = g80
        self.BASE = 0x20000
        # postboot1 RAM dump (based 0x920000): postboot code is not in the program image, so its original bytes come from here
        pb = os.path.join(self.R_root(), "firmware", "preserved", "g80_postboot_ram.bin")
        self.g80pb = open(pb, "rb").read() if os.path.exists(pb) else None
        # live RAM dump of 0x920000.. read over service USB (12 Dec 2026): the postboot dump above differs from live RAM
        # in most blocks (str_ptr is 14 B off, menu_value 4 B), so the bytes the camera really runs win where we have them
        live = os.path.join(self.R_root(), "firmware", "preserved", "g80_postboot_live.bin")
        if self.g80pb is not None and os.path.exists(live):
            lb = open(live, "rb").read()
            self.g80pb = lb + self.g80pb[len(lb):]
        self.PB_BASE = 0x920000

    def R_root(self):
        return os.path.abspath(os.path.join(HERE, "..", "..", ".."))

    def region(self, a):
        return self.R.region(a)

    def reloc(self, a):
        v13 = self.R.reloc(a)
        if v13["new"] is None or v13["conf"] != "high":
            return dict(addr=a, region=v13["region"], new=None, conf="REFUSE",
                        evidence=f"v12->v13 {v13['conf']}: {v13['evidence']}", leg="v12->v13")
        if v13["new"] in self.exact:                       # exact byte override (odd data address, see g80_override.tsv)
            g = self.exact[v13["new"]]
            return dict(addr=a, region=v13["region"], new=g, conf="high",
                        evidence=f"v12 {a:#x} -> v13 {v13['new']:#x} -> g80 {g:#x} (exact override)", leg="ok")
        g = self.pm.get(v13["new"] & ~1)
        if g is None:
            return dict(addr=a, region=v13["region"], new=None, conf="REFUSE",
                        evidence=f"no g80 portmap entry for v13 {v13['new']:#x}", leg="v13->g80")
        return dict(addr=a, region=v13["region"], new=(g | (a & 1)), conf="high",
                    evidence=f"v12 {a:#x} -> v13 {v13['new']:#x} -> g80 {g:#x}", leg="ok")

    def bytes12(self, a, n):
        return self.R.bytes12(a, n)

    def bytes13(self, g80addr, n):
        """bytes at the g80-relocated site (enc replacement). g80addr is already a G80 address."""
        a = g80addr & ~1
        # Only for VERIFIED (override) sites: guard bytes taken at an unverified site would make the guard pass at the
        # wrong address and the patch land there. A wrong site keeps its v1.2 bytes, so the guard refuses.
        if a >= self.PB_BASE and self.g80pb is not None and a in self.verified:
            o = a - self.PB_BASE
            return self.g80pb[o:o + n] if o + n <= len(self.g80pb) else None
        if a >= self.PB_BASE or self.g80img is None:
            return None
        o = a - self.BASE
        if o < 0 or o + n > len(self.g80img):
            return None
        return self.g80img[o:o + n]


def gap_report(src):
    pr = PortReloc()
    rows, texts, files = X.collect(src)
    resolved = Counter(); unresolved = Counter(); legfail = Counter()
    seen = {}                                   # addr -> status (dedup for the summary count of distinct addrs)
    lines = ["addr\tkind\tfile\tline\tstatus\tg80\tregion\tleg\tevidence"]
    for r in rows:
        k = r["kind"]
        if not k.startswith("addr:"):
            continue
        a = r["value"]
        rr = pr.reloc(a)
        reg = rr["region"] or "unknown"
        if rr["new"] is not None:
            resolved[reg] += 1; seen[a] = "resolved"
            g = f"{rr['new']:#x}"; status = "resolved"
        else:
            unresolved[reg] += 1; legfail[rr["leg"]] += 1
            seen.setdefault(a, "unresolved")
            g = "-"; status = "UNRESOLVED"
        lines.append(f"{a:#x}\t{k}\t{os.path.basename(r['file'])}\t{r['line']}\t{status}\t{g}\t{reg}\t{rr['leg']}\t{rr['evidence'][:80]}")
    out = os.path.join(HERE, "g80_gap.tsv")
    open(out, "w").write("\n".join(lines) + "\n")

    tot_r = sum(resolved.values()); tot_u = sum(unresolved.values())
    dR = sum(1 for v in seen.values() if v == "resolved")
    dU = sum(1 for v in seen.values() if v == "unresolved")
    print(f"NOVA firmware-address literals (occurrences): {tot_r + tot_u}")
    print(f"  resolved to g80 : {tot_r}")
    print(f"  UNRESOLVED      : {tot_u}")
    print(f"distinct addresses: {len(seen)}  (resolved {dR}, unresolved {dU})")
    print("by region (occurrences resolved / unresolved):")
    for reg in sorted(set(resolved) | set(unresolved)):
        print(f"  {reg:<16} {resolved.get(reg,0):>5} / {unresolved.get(reg,0):<5}")
    print("unresolved by failing leg:")
    for leg, c in legfail.most_common():
        print(f"  {leg:<10} {c}")
    print(f"wrote {out}")


import re as _re, shutil as _shutil


def _fmt(old, new):
    m = _re.fullmatch(r'(0[xX])([0-9a-fA-F]+)([uUlL]*)', old)
    pre, dig, suf = m.groups(); w = len(dig)
    s = f'{new:0{w}x}'
    if dig.isupper() or (any(c.isalpha() for c in dig) and dig == dig.upper()):
        s = s.upper()
    return pre + s + suf


# G80 memory layout (image ends 0x82160c). Build the main image at BASE 0x822000 with -Os
# (NOVA has its own memcpy; -Oz would need __aeabi_* helpers): main(948K)+journal+stub fit the
# trusted free gap 0x822000..0x920000 (verified free in service mode AND the GX80-equivalent region).
# FAR (theme2's 137K NOLOAD pool) moves to 0xc90000..0xce0000: a 320K band with ZERO references in
# the 9MB program (Ghidra dump_ramconsts) and empty in a live service-mode RAM sweep. The warm-restart
# journal + dispatcher stub lift from 0x90a800/0x90ff00 to 0x918000/0x91d700 (still in the gap) so the
# main image keeps ~58K of growth room below them. Camera flash + theme2+shoot test is the final
# confirmation of the FAR band; everything else is static/service-mode evidence.
# Initial-test G80 layout: theme2 image pool is switched off (T2_POOL_BYTES=16u) so .far
# shrinks to ~17 KiB. The whole image then fits the only provably-free normal-mode region,
# the low gap 0x822000..0x920000 (below postboot1): main .text, then .far just under the
# journal at 0x913000, then the journal/stub at 0x918000 — all below 0x920000. -Oz plus the
# injected aeabi_rt.c (EABI helpers the -Oz codegen needs) give the size headroom.
# NOTE: high-RAM FAR (0xc90000 etc.) is UNSAFE — it is live postboot1 image in normal mode.
# Full theme2 (120 KiB pool) needs its own FAR home and is deferred until the base build is
# camera-proven. See g80_aeabi_rt.c, copied into the tree by write_tree().
G80_LAYOUT = [
    ("build.sh", ' g9_folder i18n evfont"', ' g9_folder i18n evfont g80_s1orig"', 1),
    # natstub (nm_language) only without S9; with S9=1 natmenu provides it (its firmware calls are behind fw_ok())
    ("build.sh", 'if [ "$S9" = 1 ]; then LIST="$LIST s9menu natmenu"; fi', 'if [ "$S9" = 1 ]; then LIST="$LIST s9menu natmenu"; else LIST="$LIST natstub"; fi', 1),
    # the GX80 NOVA.BIN (nova.ld, linked at $BASE) is not used on G80 and overflows its GX80 slot with S9: link it anyway
    ("build.sh", 'ld.lld -T nova.ld --defsym=NOVA_BASE=$BASE --gc-sections $LU $T/*.o -o $T/nova.elf', 'ld.lld -T nova.ld --defsym=NOVA_BASE=$BASE --gc-sections --noinhibit-exec $LU $T/*.o -o $T/nova.elf 2>/dev/null', 1),
    ("build.sh", '$FWDEF"\n', '$FWDEF -DNOVA_G80"\n', 1),
    # natmenu str_ptr signature: G80 str_ptr starts movw r1,#0x2062 (live RAM), the v1.2 word is movw r1,#0x1fd6 (the
    # word rewrite only swaps words of the same instruction)
    ("src/natmenu.c", "{0x00a0a380u, 0x71d6f641u}", "{0x00a0a380u, 0x0162f242u}", 1),
    ("build.sh", "-O3 ", "-Oz -DT2_POOL_BYTES=16u ", 1),
    ("build.sh", 'LIST="fw ', 'LIST="fw aeabi_rt ', 1),
    ("nova.ld", ".far 0x7dd300 ", ".far 0x913000 ", 1),
    ("nova.ld", "__far_end <= 0x800000", "__far_end <= 0x918000", 1),
    ("nova.ld", "_end <= 0x910000", "_end <= 0x920000", 1),
    ("nova.ld", "_end <= 0x90a800", "_end <= 0x918000", 1),
    ("nova_payload.ld", ".far 0x7dd300 ", ".far 0x913000 ", 1),
    ("nova_payload.ld", "__far_end <= 0x800000", "__far_end <= 0x918000", 1),
    ("nova_payload.ld", "_end <= 0x90a800", "_end <= 0x918000", 1),
    ("nova_payload.ld", "_end <= 0x90ff00", "_end <= 0x91d700", 1),
    ("src/unhook.h", "0x0090a800u", "0x00918000u", 1),
    ("src/unhook.h", "0x0090ff00u", "0x0091d700u", 1),
    ("src/fwdisp.c", "0x0090ff00u", "0x0091d700u", 1),
    ("src/plat.h", "(0x7dd300..0x800000", "(0x913000..0x918000", None),
]


def write_tree(src, dst, force=False):
    pr = PortReloc()
    rows, texts, files = X.collect(src)
    enc = X.find_encodings([r for r in rows if not r["file"].endswith(".py")], texts, pr)
    encpos = {(e["file"], e["start"]) for e in enc}
    edits = {}; log = []; errors = []
    for r in rows:
        if (r["file"], r["start"]) in encpos and r["kind"] != "addr:patch":
            continue
        k = r["kind"]
        if k == "noaddr" or not k.startswith("addr:"):
            if k == "UNDECIDED":
                errors.append(f"UNDECIDED {r['text']} {r['file']}:{r['line']}")
            continue
        rr = pr.reloc(r["value"])
        if rr["new"] is None or rr["conf"] != "high":
            errors.append(f"{rr['conf']} {r['text']} {r['file']}:{r['line']} ({k}): {rr['evidence']}")
            continue
        if rr["new"] != r["value"]:
            new = _fmt(r["text"], rr["new"])
            edits.setdefault(r["file"], []).append((r["start"], r["end"], new))
            log.append((r["file"], r["line"], r["text"], new, k, rr["conf"], rr["evidence"]))
    for e in enc:
        rr = pr.reloc(e["site"])
        if rr["new"] is None:
            errors.append(f"enc {e['file']}:{e['line']} site {e['site']:#x} not relocatable"); continue
        if e["width"] == "bytes":
            b_src = bytes.fromhex(e["value"]); b_tgt = pr.bytes13(rr["new"], len(b_src))
            if b_tgt is None or b_tgt == b_src:
                continue
            body = texts[e["file"]][e["start"]:e["end"]]
            hexstyle = "0x" in body; sep = ", " if ", " in body else ","
            lead = body[:len(body) - len(body.lstrip())]; trail = body[len(body.rstrip()):]
            new = sep.join((f"0x{x:02x}" if hexstyle else str(x)) for x in b_tgt)
            edits.setdefault(e["file"], []).append((e["start"], e["end"], lead + new + trail))
            log.append((e["file"], e["line"], " ".join(body.split()), new, f"enc:bytes@{e['site']:#x}", "g80 bytes", f"{b_src.hex()}->{b_tgt.hex()}"))
        else:
            w = e["width"]; b = pr.bytes13(rr["new"], w)
            if b is None:
                continue
            v = int.from_bytes(b, "little")
            if v == e["value"]:
                continue
            new = _fmt(e["text"], v)
            edits.setdefault(e["file"], []).append((e["start"], e["end"], new))
            log.append((e["file"], e["line"], e["text"], new, f"enc:{w}@{e['site']:#x}", "g80 bytes", f"word at {rr['new']:#x}"))

    if errors and not force:
        for x in errors[:40]:
            print("ERROR " + x, file=sys.stderr)
        print(f"{len(errors)} unresolved literal(s): refusing (use --force to write the resolved ones and list the rest)", file=sys.stderr)
        return 2

    if os.path.exists(dst):
        _shutil.rmtree(dst)
    _shutil.copytree(src, dst, ignore=_shutil.ignore_patterns("out", "tmp.*", "__pycache__"))
    os.makedirs(os.path.join(dst, "sdk_g80"), exist_ok=True)
    # EABI runtime helpers the -Oz codegen emits out-of-line (freestanding build has no libgcc)
    _shutil.copy(os.path.join(HERE, "g80_aeabi_rt.c"), os.path.join(dst, "src", "aeabi_rt.c"))
    # G80 SD boot (11 Dec 2026): payload linked at 0x822000 behind the 148-byte stage 1 (src/g80_stage1.S); S9=0 stub;
    # g80_s1orig.c (the G80 program bytes stage 1 overwrites at 0x800000, restored by nova_entry) is generated from the
    # image and never committed
    _shutil.copy(os.path.join(HERE, "g80_payload.ld"), os.path.join(dst, "nova_payload.ld"))
    _shutil.copy(os.path.join(HERE, "g80_natstub.c"), os.path.join(dst, "src", "natstub.c"))
    img = os.path.join(pr.R_root(), "firmware", "preserved", "g80_decrypted", "program.plaintext.bin")
    if os.path.exists(img):
        import subprocess
        subprocess.check_call([sys.executable, os.path.join(HERE, "mk_s1orig.py"), img, os.path.join(dst, "src", "g80_s1orig.c"), "0x200"])   # = mk_stage1.sh S1_MAX (17 Dec: stage 1 grew with the alive check)
    else:
        print("WARN no G80 image: src/g80_s1orig.c not generated (the build will fail at link)", file=sys.stderr)
    for path, rel in files:
        t = texts[rel]
        for s, e, new in sorted(edits.get(rel, []), key=lambda x: -x[0]):
            t = t[:s] + new + t[e:]
        out = os.path.join(dst, "sdk_g80", "gx80.h") if rel == "sdk/gx80.h" else os.path.join(dst, rel)
        if rel in edits or rel == "sdk/gx80.h":
            open(out, "w", encoding="utf-8", newline="").write(t)
    for rel, old, newt, want in G80_LAYOUT:
        p = os.path.join(dst, rel)
        if not os.path.exists(p):
            continue
        t = open(p, encoding="utf-8", errors="replace").read(); c = t.count(old)
        if want is not None and c != want:
            print(f"WARN layout pattern {old!r} x{c} in {rel} (expected {want})", file=sys.stderr)
        if c:
            open(p, "w", encoding="utf-8", newline="").write(t.replace(old, newt))
            log.append((rel, "", old, newt, "layout", "g80 image size", "G80 free 0x822000.."))
    nsoff = g80_settings_offsets(dst, log)
    print(f"settings struct S: {nsoff} field offsets -> G80 (field_twin)")
    nsid = g80_natmenu_sids(dst, log)
    if nsid is not None:
        print(f"natmenu_table.inc: {nsid} firmware string ids -> G80 (sid_twin)")
    with open(os.path.join(dst, "G80_REWRITE.tsv"), "w", encoding="utf-8", newline="") as fh:
        fh.write("file\tline\told\tnew\tkind\tconf\tevidence\n")
        for l in log:
            fh.write("\t".join(str(x) for x in l) + "\n")
        for x in errors:
            fh.write("UNRESOLVED\t\t\t\t\t\t" + x + "\n")
    na = sum(1 for l in log if l[4].startswith("addr"))
    ne = sum(1 for l in log if l[4].startswith("enc"))
    print(f"mkg80 --write: {na} address literals, {ne} encodings rewritten in {len(edits)} files; "
          f"{len(errors)} UNRESOLVED{' (left unchanged: --force)' if force else ''} -> {dst}")
    print(f"log: {os.path.join(dst, 'G80_REWRITE.tsv')}  "
          f"(build with SDK=sdk_g80, NOVA_BASE in the free region 0x822000..0x910000, e.g. ./build.sh 0x840000)")
    return 0 if not errors else (0 if force else 2)


# settings working copy S (v1.2 0x1f600c8, G80 0x1f8af28): fields moved inside the struct (G80 inserted ~0x9c bytes
# before +0x142). v1.2 offset -> G80 offset from field_twin (code twins: votes), checked on a live RAM snapshot
# 12 Dec 2026 (rec format 5 = MP4 as set, WB 3200 K, Tv/Av apex plausible).
G80_S_OFF = {
    0x0fc: 0x18c,   # burst rate (3 votes; live 1)
    0x0fe: 0x18d,   # AF area (3 votes; live 2)
    0x142: 0x1da,   # WB kelvin (7; live 3200)
    0x152: 0x1ee,   # ISO index (10)
    0x153: 0x1ef,   # (15)
    0x158: 0x1f4,   # metering (2; next to 0x15c)
    0x15c: 0x1f8,   # rec format (8; live 5 = MP4)
    0x160: 0x1fc,   # self-timer (3)
    0x161: 0x1fd,   # photo style (4)
    0x170: 0x20c,   # (77)
    0x197: 0x237,   # DISP mode (35)
    0x1b0: 0x24e, 0x1b2: 0x250, 0x1b4: 0x252,   # AF scope (7, 7, 12)
    0x1d7: 0x272,   # movie quality (1 vote; live 16)
    0x1db: 0x276,   # (2)
    0x2b6: 0x355,   # exposure comp index (5)
    0x2ba: 0x358,   # Av apex*256 (twin of 0x2bc)
    0x2bc: 0x35a,   # Tv apex*256 (11)
}


def g80_settings_offsets(dst, log):
    """rewrite "S_BASE + 0xNNN", "ST_S + 0xNNN" and "<S literal> + 0xNNN" to the G80 field offset; an offset with no
    G80 twin is left as is and reported (the feature reading it is wrong on G80)."""
    import re as _re
    pat = _re.compile(r"((?:\bS_BASE|\bST_S|0x0?1f8af28u?)\s*\+\s*)0x([0-9a-f]+)\b")
    n = 0; miss = set()
    for root, _, fs in os.walk(os.path.join(dst, "src")):
        for f in fs:
            if not f.endswith((".c", ".h", ".inc")): continue
            p = os.path.join(root, f); t = open(p, encoding="utf-8", errors="replace").read()
            def rep(mo):
                nonlocal n
                o = int(mo.group(2), 16)
                if o not in G80_S_OFF: miss.add((f, o)); return mo.group(0)
                n += 1; return f"{mo.group(1)}{G80_S_OFF[o]:#x}"
            t2 = pat.sub(rep, t)
            if t2 != t:
                open(p, "w", encoding="utf-8", newline="").write(t2)
                log.append((os.path.relpath(p, dst), "", "S+v1.2 offsets", "S+G80 offsets", "soff", "field_twin", ""))
    for f, o in sorted(miss):
        print(f"WARN settings offset S+{o:#x} in {f}: no G80 twin (left v1.2)", file=sys.stderr)
    return n


def g80_natmenu_sids(dst, log):
    """natmenu_table.inc names firmware strings by v1.2 string id (item title/help, value label/help); the G80 inserted
    ids (0x2063 vs 0x1fd7), so map each through sid_twin (text alignment of the two osdover string arrays). An id
    without a G80 twin becomes 0xffff (none). The value glyph (first code of the label) is the same in every mapped
    label (checked 12 Dec 2026)."""
    import re as _re
    p = os.path.join(dst, "src", "natmenu_table.inc")
    if not os.path.exists(p):
        return None
    sys.path.insert(0, HERE)
    import sid_twin
    m = sid_twin.sid_map()[0]
    def tw(h):
        x = int(h, 16)
        return "0x%04x" % (0xffff if x == 0xffff else m.get(x, 0xffff))
    t = open(p, encoding="utf-8").read(); n = [0]
    def item(mo):
        n[0] += 2; return f"{mo.group(1)}{tw(mo.group(2))}, {tw(mo.group(3))},"
    t = _re.sub(r"(\{0x[0-9a-f]{3}, NM_K_\w+, NM_C_\w+, 0x[0-9a-f]+, NM_G_\w+, \d, )0x([0-9a-f]{4}), 0x([0-9a-f]{4}),", item, t)
    def val(mo):
        n[0] += 2; return f"{{0x{mo.group(1)}, {tw(mo.group(2))}, 0x{mo.group(3)}, {tw(mo.group(4))}, "
    t = _re.sub(r"\{0x([0-9a-f]{4}), 0x([0-9a-f]{4}), 0x([0-9a-f]{4}), 0x([0-9a-f]{4}), (?=0x[0-9a-f]{4}, )", val, t)
    open(p, "w", encoding="utf-8", newline="").write(t)
    log.append(("src/natmenu_table.inc", "", "v1.2 string ids", "G80 string ids", "sid", "sid_twin", f"{n[0]} ids"))
    return n[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?", default=os.path.abspath(os.path.join(HERE, "..", "..")))
    ap.add_argument("--write", metavar="DST")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.write:
        return write_tree(a.src, os.path.abspath(a.write), a.force)
    gap_report(a.src)
    return 0


if __name__ == "__main__":
    sys.exit(main())
