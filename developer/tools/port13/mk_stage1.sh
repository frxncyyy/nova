#!/bin/sh
# mk_stage1.sh -- build the G80 stage 1 (a:\GX80LDR.BIN) from src/g80_stage1.S.
# usage: sh tools/port13/mk_stage1.sh <out.bin>   (LLVM on PATH; run from developer/)
# It must stay within the S1_MAX bytes that NOVA's entry restores (mkg80.py passes the same length to mk_s1orig.py).
set -e
out=${1:?out.bin}
tmp=$(mktemp -d)
clang --target=armv7a-none-eabi -mcpu=cortex-a9 -mthumb -c src/g80_stage1.S -o "$tmp/s1.o"
ld.lld -Ttext=0x800000 "$tmp/s1.o" -o "$tmp/s1.elf" 2>/dev/null
llvm-objcopy -O binary "$tmp/s1.elf" "$out"
n=$(wc -c < "$out")
rm -rf "$tmp"
S1_MAX=512   # 0x200 (was 0x190; 17 Dec: + the alive check)
[ "$n" -le $S1_MAX ] || { echo "stage 1 is $n bytes: over the $S1_MAX that NOVA restores" >&2; exit 1; }
echo "stage 1: $n bytes -> $out"
