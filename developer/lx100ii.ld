/* LX100 II menu, second stage NVS2. Read-only image at run time; data outside the image.
 *   0x8463E010  image (after the 16-byte NVS2 header)     .. before lx_frame
 *   0x84692E00  lx_frame, end of the NVS2 zone            .. 0x84790000
 *   0x84B68000  .data .bss band stack                     .. 0x84BCF000 (status pages)
 * 0x84B67000..0x84B68000 stays with NOVA_STAGE2.BIN. */
ENTRY(lx_entry)
fw_swap = 0x847A062F;
fw_key  = 0x83FCD003;
fw_vis  = 0x84012763;
fw_touch = 0x841A8D99;
fw_section = 0x840234F9;
fw_wb = 0x841530B5;
SECTIONS
{
  . = 0x8463E010;
  .text : { KEEP(*(.entry)) *(.text .text.*) *(.rodata .rodata.*) . = ALIGN(4); data_load = .; }
  .data 0x84B68000 : AT(data_load) { data_start = .; *(.data .data.*) . = ALIGN(4); data_end = .; }
  image_end = data_load + SIZEOF(.data);
  .bss (NOLOAD) : { . = ALIGN(8); bss_start = .; *(.bss .bss.* COMMON) . = ALIGN(4); bss_end = .; }
  .big (NOLOAD) : { . = ALIGN(8); *(.big .far) big_end = .; _end = .; }
  .frame 0x84790000 - 480 * 2160 (NOLOAD) : { frame_start = .; *(.frame) frame_end = .; }
  /DISCARD/ : { *(.ARM.*) *(.comment) *(.note*) }
  ASSERT(lx_entry == 0x8463E011, "the entry must be the first byte of the NVS2 body")
  ASSERT(image_end <= frame_start, "the image overlaps lx_frame")
  ASSERT(frame_end == 0x84790000, "lx_frame must end with the NVS2 zone")
  ASSERT(data_start >= 0x84B68000 && big_end <= 0x84BCF000, "data outside the allowed region")
  ASSERT((image_end & 3) == 0, "NVS2 body not a multiple of 4")
}
