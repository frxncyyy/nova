#!/usr/bin/env python3
"""Build the G80 `loader6` package: official G80 firmware + project key + the SD-loader (flash 2).

Analogue of the GX80 loader6 (targets.json recipe ['loader_json','pubkey']). Applies, to the decrypted `program`
component: the 288-byte SD-loader blob at blob_addr-0x20000, the one hook bl at hook_addr-0x20000, and the 64-byte
project public key at 0x67e2ce; then bumps the header version (0x0160->0x0161) and signs with the project P-256 key.

The loader definition is dist/g80/loader_v6_g80.json (blob + hook, branches relocated to G80). The AES-5 content key
is a CLI argument and is never stored. The finished package is a modified Panasonic firmware -> gitignored only.

usage:  python installer/project/g80_build_loader6.py <official_fw.bin> <MODEL> <aes5_key_hex> <out.bin>
"""
import sys, os, struct, zlib, hashlib, json
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,os.path.join(HERE,"..")); sys.path.insert(0,HERE)
from gx80inst import rebuild
import gx80_sign as gs
from g80_build_key import _official_key_offset, VERS_OFFS, VERS_OLD, VERS_NEW
LINK=0x20000

def build(fw,model,aes_key,d):
    ld=json.load(open(os.path.join(HERE,"dist","g80","loader_v6_g80.json")))
    blob=bytes.fromhex(ld["blob"]); blob_off=ld["blob_addr"]-LINK
    hk=ld["hooks"][0]; hook_off=int(hk["addr"],16)-LINK; hook_new=bytes.fromhex(hk["new"]); hook_old=bytes.fromhex(hk["old"])
    pub=gs.pub_le(d)
    recs=rebuild.records(fw,expected_model=model)
    pr=next(r for r in recs if r["name"]=="program")
    plain=rebuild._decrypt_cached(fw[pr["file_offset"]:pr["file_offset"]+pr["bytes"]],pr["field16"],aes_key)
    # guards: hook holds the old bytes, blob region is free (0xff), official key unique at its offset
    if plain[hook_off:hook_off+4]!=hook_old:
        raise SystemExit(f"hook site {hook_off+LINK:#x} holds {plain[hook_off:hook_off+4].hex()}, expected {hook_old.hex()}")
    if any(b!=0xff for b in plain[blob_off:blob_off+len(blob)] if True) and set(plain[blob_off:blob_off+len(blob)])-{0xff,*blob}:
        # allow: region must be 0xff before we write (the blob itself may contain 0xff)
        if any(plain[blob_off+i]!=0xff for i in range(len(blob))):
            raise SystemExit(f"blob region {blob_off+LINK:#x} not free (0xff) in official firmware")
    key_off=_official_key_offset(plain)
    if pub in plain: raise SystemExit("program already keyed — refusing")

    patches={"program":[(blob_off,blob),(hook_off,hook_new),(key_off,pub)]}
    rb=bytearray(rebuild.rebuild(fw,patches,key=aes_key,model=model))
    for o in VERS_OFFS:
        if rb[o]!=VERS_OLD or rb[o+1]!=0x01: raise SystemExit(f"version word at {o:#x} unexpected")
        rb[o]=VERS_NEW
    if rb[:0x40]!=rb[0x2a0:0x2e0]: raise SystemExit("header mirror broke")
    ext=gs.extent(rb); sig=gs.sign(d,ext)
    if not gs.verify(pub,ext,sig): raise SystemExit("signature did not verify")
    rb[0x220:0x260]=sig
    struct.pack_into("<I",rb,0x40,zlib.crc32(bytes(rb[0x200:]))&0xFFFFFFFF)
    out=bytes(rb)
    # validate
    recs2=rebuild.records(out,expected_model=model)
    assert gs.verify(pub,gs.extent(out),out[0x220:0x260])
    pr2=next(r for r in recs2 if r["name"]=="program")
    pp=rebuild._decrypt_cached(out[pr2["file_offset"]:pr2["file_offset"]+pr2["bytes"]],pr2["field16"],aes_key)
    assert pp[blob_off:blob_off+len(blob)]==blob, "blob not placed"
    assert pp[hook_off:hook_off+4]==hook_new, "hook not applied"
    assert pp[key_off:key_off+64]==pub, "key not placed"
    idx=next(i for i,r in enumerate(recs2) if r["name"]=="program"); rec_at=0x2ec+idx*0x5c
    assert out[rec_at+0x1c:rec_at+0x3c]==hashlib.sha256(pp).digest()
    # report diff ranges in the program component (sanity vs GX80 shape)
    official_plain=plain
    runs=[]; i=0
    while i<len(pp):
        if pp[i]!=official_plain[i]:
            s=i
            while i<len(pp) and pp[i]!=official_plain[i]: i+=1
            runs.append((s+LINK,i-1+LINK))
        else: i+=1
    print("program diff runs:", ", ".join(f"{a:#x}-{b:#x}" for a,b in runs[:8]))
    return out

def main():
    if len(sys.argv)!=5: print(__doc__); return 2
    fw=open(sys.argv[1],"rb").read()
    d=gs.keyfile(os.path.join(HERE,"keys","gx80_custom_p256.json"))
    out=build(fw,sys.argv[2].encode(),bytes.fromhex(sys.argv[3]),d)
    open(sys.argv[4],"wb").write(out)
    print(f"size {len(out)}  sha256 {hashlib.sha256(out).hexdigest()}")
    print("wrote",sys.argv[4])
    return 0
if __name__=="__main__": raise SystemExit(main())
