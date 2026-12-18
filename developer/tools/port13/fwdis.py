"""fwdis.py -- side-by-side Thumb disassembly of GX80 v1.2/v1.3 and G80 program images (base 0x20000), with ldr-literal values.
   usage: python fwdis.py v12:2df15e g80:1e74da [N]"""
import sys, struct, capstone
import os
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "firmware", "preserved") + "/"
IMG = {"v12": R+"decrypted_v12/program.plaintext.bin", "v13": R+"decrypted_v13/program.plaintext.bin",
       "g80": R+"g80_decrypted/program.plaintext.bin", "g80ram": R+"g80_ram.bin",
       "v12pb1": R+"decrypted_v12/postboot1.plaintext.bin", "g80pb1": R+"g80_decrypted/postboot1.plaintext.bin",
       "g80pblive": R+"g80_postboot_live.bin", "g80pbram": R+"g80_postboot_ram.bin",
       "v12pb2": R+"decrypted_v12/postboot2.plaintext.bin", "g80pb2": R+"g80_decrypted/postboot2.plaintext.bin",
       "v12pb5": R+"decrypted_v12/postboot5.plaintext.bin", "g80pb5": R+"g80_decrypted/postboot5.plaintext.bin"}
BASE = {"v12":0x20000, "v13":0x20000, "g80":0x20000, "g80ram":0x20000, "v12pb1":0x920000, "g80pb1":0x920000, "g80pblive":0x920000, "g80pbram":0x920000,
        "v12pb2":0xd20000, "g80pb2":0xd20000, "v12pb5":0x1360000, "g80pb5":0x1360000}
_c = {}
def img(k):
    if k not in _c: _c[k] = open(IMG[k], "rb").read()
    return _c[k]
def rd(k, a, n): b = BASE[k]; return img(k)[a-b:a-b+n]
def w32(k, a): return struct.unpack("<I", rd(k, a, 4))[0]
md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB); md.detail = False
mda = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
def dis(k, a, n=24, arm=False):
    a &= ~1; out = []
    m = mda if arm else md
    for i in m.disasm(rd(k, a, n*4+8), a):
        s = "%08x  %-8s %s" % (i.address, i.mnemonic, i.op_str)
        if i.mnemonic.startswith("ldr") and "[pc," in i.op_str:
            try:
                off = int(i.op_str.split("#")[-1].rstrip("]"), 16 if "0x" in i.op_str.split("#")[-1] else 10)
                la = ((i.address + 4) & ~3) + off; s += "    ; =%08x" % w32(k, la)
            except Exception: pass
        out.append(s)
        if len(out) >= n: break
    return out
if __name__ == "__main__":
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    pairs = sys.argv[1:3]
    cols = [dis(p.split(":")[0], int(p.split(":")[1], 16), n) for p in pairs]
    for row in zip(*cols): print("  |  ".join("%-60s" % r for r in row))
