#!/bin/bash
# LX100 II menu: NOVA2_MENU.BIN (goes on the card as NOVA2.BIN) and the simulator host/sim_lx.exe. LLVM in PATH or LLVM=.
set -e
cd "$(dirname "$0")"
PATH="$PATH:${LLVM:-/c/Program Files/LLVM/bin}"
O=out/lx100ii; mkdir -p $O out/sim
SRC="lx100ii_ui lx100ii_hud lx100ii_cfg lx100ii_films lut3d cube gfx ui can filmdb looks assets lutc menu i18n"
DEF="-DNOVA_LX100II -DNOVA_NO_S9 -DI18N_ARENA_END=0x84BCF000u -Isrc -w"
CF="--target=armv7a-none-eabi -mthumb -mcpu=cortex-a7 -mfloat-abi=soft -O2 -ffreestanding -fno-builtin -nostdlib -fno-unwind-tables -fno-asynchronous-unwind-tables -fno-pic -mno-unaligned-access -ffunction-sections -fdata-sections"
# -Oz / -Os where speed does not matter: the menu zone is small; gfx and ui (drawing) stay at -O2
# cube and i18n stay at -Os (-Oz needs a 64-bit helper for cube; i18n looks up a translation for every text), can as well
# legibility: the menu's small fonts are one step larger (13 -> 16 px, 16 -> 20 px), not those of the films (can.c)
big() { case $1 in lx100ii_films) echo "-Oz -fno-jump-tables";; lx100ii_hw|lx100ii_cfg|lx100ii_hud|lutc) echo "-Oz";; can|cube|i18n) echo "-Os";; menu) echo "-Oz -DF_XS=F_SMALL -DF_SM=F_BODY";; ui) echo "-DF_XS=F_SMALL -DF_SM=F_BODY";; esac; }
OBJ=
for f in lx100ii_hw $SRC; do clang $CF $DEF $(big $f) -c src/$f.c -o $O/$f.o; OBJ="$OBJ $O/$f.o"; done
ld.lld -T lx100ii.ld --gc-sections -Map=$O/menu.map -o $O/menu.elf $OBJ
llvm-objcopy -O binary --only-section=.text --only-section=.data $O/menu.elf $O/menu.bin
llvm-nm -n $O/menu.elf > $O/menu.sym
python test/lx100ii/check_image.py
H=
for f in $SRC; do clang -O2 $DEF -DCUBE_HOST $(big $f) -c src/$f.c -o $O/host_$f.o; H="$H $O/host_$f.o"; done
clang -O2 $DEF -D_CRT_SECURE_NO_WARNINGS -o host/sim_lx.exe host/sim_lx.c $H
