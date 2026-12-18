@ g80_stage1.S -- port13 G80 stage 1 (a:\GX80LDR.BIN).
@
@ The flashed loader v6 copies a:\GX80LDR.BIN to 0x800000 and calls 0x800009 (r0 = its status block 0x3f100). On GX80
@ 0x800000.. is free; on G80 the firmware's program data runs to 0x8215f6, so NOVA cannot live there. This stub is the
@ only thing at 0x800000: it reads a:\NOVAG80.BIN (NOVA linked at 0x822000, the first free address) to 0x822000 with
@ the loader's own file calls, checks the GXLD magic, makes it executable with the loader's own cache calls, and
@ tail-jumps into NOVA's entry (0x822009) with the loader's r0 and return address. NOVA's entry first puts back the
@ firmware bytes this stub overwrote (g80_s1orig.c, generated from the G80 image by tools/port13/mk_s1orig.py).
@ If NOVAG80.BIN is missing or bad, the stub returns -2/-3 to the loader and those bytes stay overwritten until the next
@ power-on (a firmware data table; no crash seen): keep the two files together.
    .syntax unified
    .thumb
    .section .text.s1, "ax"
    .global s1_hdr
s1_hdr:
    .word 0x444c5847                @ 'GXLD' (the loader checks it)
    .word s1_end - s1_hdr           @ size, informative
    .thumb_func
s1_entry:                           @ 0x800008 (called at 0x800009)
    push {r4, r5, r6, lr}
    sub sp, #0x20                   @ fs_file (0x20 bytes)
    mov r4, r0                      @ the loader's status block, passed on to NOVA
    bl s1_alive                     @ a NOVA task from this power-on already runs (second card mount)?
    cbz r0, s1_load
    add sp, #0x20                   @ yes: no unhook, no load over the running copy. Its own entry (intact at 0x822009)
    mov r0, r4                      @ puts back the bytes this stub overwrote at 0x800000, sees its task alive and returns
    ldr r3, =0x822009
    pop {r4, r5, r6, lr}
    bx r3
s1_load:
    bl s1_unhook                    @ first undo the previous NOVA build's patches (RAM survives the power switch)
    mov r0, sp
    adr r1, s1_path
    movs r2, #2                     @ read
    movs r3, #0
    ldr r6, =0x19f971               @ fs_open (G80)
    blx r6
    cbnz r0, s1_noopen
    mov r0, sp
    ldr r1, =0x822000
    ldr r2, =0xfd000                @ at most up to 0x91f000
    ldr r6, =0x19fa7d               @ fs_read
    blx r6
    mov r5, r0
    mov r0, sp
    ldr r6, =0x19fa6f               @ fs_close
    blx r6
    cmp r5, #12
    blt s1_bad
    ldr r6, =0x822000
    ldr r0, [r6]
    ldr r1, =0x444c5847
    cmp r0, r1
    bne s1_bad
    mov r0, r6
    mov r1, r5
    ldr r3, =0x45300c               @ ARM: D-cache clean over (r0, r1)   (as the loader)
    blx r3
    ldr r3, =0x453120               @ ARM: I-cache invalidate             (as the loader)
    blx r3
    add sp, #0x20
    mov r0, r4
    ldr r3, =0x822009               @ NOVA's entry (Thumb)
    pop {r4, r5, r6, lr}            @ lr = the loader's return address: NOVA returns straight to it
    bx r3
s1_noopen:
    movs r0, #2
    b s1_fail
s1_bad:
    movs r0, #3
s1_fail:
    rsbs r0, r0, #0
    add sp, #0x20
    pop {r4, r5, r6, pc}
@ s1_alive: r0 = 1 if the journal's NOVA task still runs (unhook.h uh_journal_alive: the TCB the journal names carries
@ 'THRD' and NOVA's task function), else 0. Covers a card mounted again while NOVA runs (card taken out and put back:
@ a G85 tester's camera then showed no NOVA until a battery pull, 17 Dec). Without this check the stub undid the running
@ NOVA's hooks and copied the file over its code, and NOVA's entry then saw its task alive and returned: NOVA ran hookless.
@ A power-off clears the task records (free slots read 0 in the G80 dump), so a stale journal reads "not alive".
    .thumb_func
s1_alive:
    ldr r3, =0x918000               @ nj_hdr: magic, inv, n, tcb, task_fn
    ldr r0, [r3]
    ldr r1, =0x314a564e             @ 'NVJ1'
    cmp r0, r1
    bne s1a_no
    ldr r0, [r3, #4]
    mvns r0, r0
    cmp r0, r1
    bne s1a_no
    ldr r0, [r3, #12]               @ tcb
    ldr r2, [r3, #16]               @ task_fn
    cmp r2, #0
    beq s1a_no
    ldr r1, =0x01c00000
    cmp r0, r1
    blo s1a_no
    ldr r1, =0x02000000
    cmp r0, r1
    bhs s1a_no
    tst r0, #3
    bne s1a_no
    ldr r1, [r0]
    ldr r3, =0x54485244             @ 'THRD'
    cmp r1, r3
    bne s1a_no
    ldr r1, [r0, #0xd8]
    cmp r1, r2
    bne s1a_no
    movs r0, #1
    bx lr
s1a_no:
    movs r0, #0
    bx lr
@ s1_unhook: replay NOVA's run-time journal (unhook.h: nj_hdr at NJ_AT 0x918000, 926 entries of 24 bytes) BEFORE the
@ load. The power switch keeps RAM, so the previous build's hooks (touch poll every ~10 ms, keys, display, LUT) still
@ branch into its layout; while fs_read copies the new build over it they ran half-loaded code: frozen live view on the
@ first start after an update (hardware, 11 Dec 2026). Same rules as uh_replay: newest first, only sites outside NOVA,
@ only where the bytes are still NOVA's, interrupts off around each write. The number restored goes to hdr.rsv (NOVA
@ shows it as breadcrumb [6]); the journal stays valid (NOVA's own replay then finds nothing left to do).
    .thumb_func
s1_unhook:
    push {r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}   @ 10 words: 8-byte aligned stack for the firmware calls
    ldr r4, =0x918000               @ nj_hdr
    movs r9, #0                     @ restored
    ldr r0, [r4]
    ldr r1, =0x314a564e             @ 'NVJ1'
    cmp r0, r1
    bne s1u_out
    ldr r0, [r4, #4]
    mvns r0, r0
    cmp r0, r1
    bne s1u_out
    ldr r5, [r4, #8]                @ n
    movw r0, #926
    cmp r5, r0
    bhi s1u_out
s1u_next:
    subs r5, #1
    bmi s1u_done
    movs r0, #24
    mul r6, r5, r0
    add r6, r4
    adds r6, #32                    @ e = &hdr.e[i]
    ldr r7, [r6]                    @ addr
    ldrb r8, [r6, #4]               @ len
    cmp r8, #0
    beq s1u_next
    cmp r8, #8
    bhi s1u_next
    cmp r7, #0x20000
    blo s1u_next
    add r0, r7, r8                  @ end
    cmp r0, #0x08000000
    bhi s1u_next
    ldr r1, =0x822000               @ NOVA on G80: 0x822000..0x920000
    cmp r0, r1
    bls s1u_range
    ldr r1, =0x920000
    cmp r7, r1
    blo s1u_next                    @ never into NOVA
s1u_range:
    movs r10, #0                    @ k
    movs r11, #0                    @ orig differs from mine
s1u_cmp:
    ldrb r0, [r7, r10]
    add r1, r6, #16
    ldrb r1, [r1, r10]              @ mine[k]
    cmp r0, r1
    bne s1u_next                    @ not NOVA's bytes any more: leave it
    add r2, r6, #8
    ldrb r2, [r2, r10]              @ orig[k]
    cmp r2, r1
    it ne
    movne r11, #1
    add r10, #1
    cmp r10, r8
    blo s1u_cmp
    cmp r11, #0
    beq s1u_next
    ldr r3, =0x31f98                @ ARM: interrupts off -> state (G80 twin of v1.2 0x31ccc)
    blx r3
    mov r11, r0
    movs r10, #0
s1u_wr:
    add r2, r6, #8
    ldrb r2, [r2, r10]
    strb r2, [r7, r10]
    add r10, #1
    cmp r10, r8
    blo s1u_wr
    mov r0, r11
    ldr r3, =0x3202c                @ ARM: interrupts back (G80 twin of v1.2 0x31d60)
    blx r3
    bic r0, r7, #63                 @ whole lines: 0x45300c steps 64 from r0 and would miss the second line of a
    movs r1, #128                   @ site that straddles one
    ldr r3, =0x45300c               @ ARM: D-cache clean over (r0, r1)
    blx r3
    adds r9, #1
    b s1u_next
s1u_done:
    cmp r9, #0
    beq s1u_out
    ldr r3, =0x453120               @ ARM: I-cache invalidate
    blx r3
s1u_out:
    str r9, [r4, #28]               @ hdr.rsv = restored (0 if no valid journal)
    pop {r3, r4, r5, r6, r7, r8, r9, r10, r11, pc}
    .ltorg
    .align 2
s1_path:
    .asciz "a:\\NOVAG80.BIN"
    .align 2
    .ltorg
s1_end:
