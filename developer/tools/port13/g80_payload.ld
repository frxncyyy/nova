ENTRY(nova_entry)
/* port13 G80 payload: a:\NOVAG80.BIN, linked at 0x822000 (the first free address above the G80 program data, which
 * runs to 0x8215f6), read and entered (0x822009) by the stage 1 a:\GX80LDR.BIN (src/g80_stage1.S) that loader v6 loads
 * to 0x800000. Same layout rules as nova.ld (.data runs outside the file image). */
SECTIONS { . = 0x822000;
  .hdr  : { LONG(0x444c5847) LONG(__data_load + (__data_end - __data_start) - 0x822000) }
  .text : { *(.text.entry) . = ALIGN(0x800); *(.text*) *(.rodata*) }
  .loadmark : { KEEP(*(.loadmark)) }
  . = ALIGN(4); __data_load = .;
  .data ALIGN(__data_load + SIZEOF(.data), 64) : AT(__data_load) { __data_start = .; *(.data*) . = ALIGN(4); __data_end = .; }
  ASSERT(__data_end - __data_start <= 0x2000, ".data grew past its 8 KiB slot: raise the gap in the linker scripts")
  . = ALIGN(4); __bss_start = .; .bss : { *(.bss*) *(COMMON) } . = ALIGN(4); __bss_end = .; _end = .;
  ASSERT(_end <= 0x91f000, "G80: NOVA overlaps the breadcrumbs at 0x91f000 / postboot1 at 0x920000")
  ASSERT(__data_load + (__data_end - __data_start) - 0x822000 <= 0xfd000, "G80: payload file > stage 1 read limit 0xfd000")
  .far 0x91f800 (NOLOAD) : { __far_start = .; *(.far) . = ALIGN(4); __far_end = .; }
  ASSERT(__far_end == __far_start, "G80: no FAR region (GX80's 0x7dd300.. is G80 program data)")
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) *(.note*) } }
