package com.lumix.servicetools

/**
 * Per-camera knowledge. Everything here is data, not logic — the activity drives it.
 *
 * Detection is by evidence (memory reads), NOT by VID/PID: every Lumix service port
 * enumerates as 04da:2370, so the only safe way to tell a camera apart is to read the
 * bytes each firmware is known to contain at known addresses.
 */
object Profiles {

    enum class Kind { GX85, UNKNOWN }

    class Result(val kind: Kind, val evidence: String)

    // ------------------------------------------------ GX80 / GX85 / GX7MK2 (MC262) fw v1.3 — NOVA
    object GX85 {
        const val SERVICE: Int = 0x80000000.toInt()
        const val VERSION_WORD_ADDR: Int = 0x800A0002.toInt()          // expect 0x0130 (v1.3)
        const val VERSION_V13 = 0x0130
        const val VERSION_V12 = 0x0120
        const val IDENTITY_INDEX = 0x5EA0                  // bank area 0x20, 24 words
        const val IDENTITY_WORDS = 24
        const val IDENTITY_AREA = 0x20
        const val BATTERY_ADDR: Int = 0x81D78670.toInt()
        const val KEY_BLOCK_ADDR: Int = 0x8065B800.toInt()              // 1 KiB guard block
        const val KEY_ADDR: Int = 0x8065B9D2.toInt()                    // linked 0x65b9d2 → 64-byte pubkey
        const val CALIB_ADDR: Int = 0x8049000.toInt()                   // 48 KiB settings RAM
        const val CALIB_BLOCKS = 48

        val KEY_BLOCK_OFFICIAL_SHA = hex("2399a1544122e6b6a74559289e4213d6fe8ddd156de6ed8acf1320681eaed37d")
        val KEY_BLOCK_CUSTOM_SHA = hex("272288e2d58f7ca681431cc1877ffa13fa0f36c7c4d4b430725e710e03f88832")

        /** NOVA project P-256 public key, X||Y little-endian. */
        val PUBKEY_LE = hex(
            "a5178116e0337d87219c65323d2b0f5bcc5964b571646953595572f447c13a94" +
            "adb3f7d5cef9c517bb7cecc7d59e74f1c71c215185de367d56dde83b9bc0284d"
        )

        /** Official Panasonic P-256 pubkey as stored at linked 0x65b9d2 (program.dec @0x63b9d2). */
        val PUBKEY_LE_STOCK = hex(
            "5db52a82112ca4a0d394e24932ecc12a5d2ec1cba0a42ebfe246f5f51f15e4bd" +
            "d9ec71bd1b51cd6e779df3d90228949b857f5cb723889543206a27f4e14134e5"
        )

        val ACK_OK = byteArrayOf(0x08, 0x00, 0xFF.toByte(), 0x01, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        const val ACK_OK_OP = 0x01

        enum class KeyState { OFFICIAL, CUSTOM, UNKNOWN }

        fun identityAccepts(s: String) = s.contains("GX80") || s.contains("GX85") || s.contains("GX7MK2")
    }

    // ------------------------------------------------------------ detection

    /**
     * Tell the camera apart by reading bytes.
     * The only known-good probe for an MC262 is the version word.
     */
    fun detect(opener: ((LumixUsb) -> Unit) -> Unit): Result {
        var evidence = "n/a"
        try {
            opener { usb ->
                val ver = usb.halfwordRead(GX85.VERSION_WORD_ADDR)
                evidence = "version@0x800a0002=0x%04x".format(ver)
                if (ver == GX85.VERSION_V13 || ver == GX85.VERSION_V12)
                    throw Hit(Kind.GX85, evidence)
            }
        } catch (e: Hit) { return Result(e.kind, e.evidence) }
        catch (e: Exception) { evidence = "GX85 probe: ${e.message}" }
        return Result(Kind.UNKNOWN, evidence)
    }

    class Found : Exception()
    private class Hit(val kind: Kind, val evidence: String) : Exception(evidence)
}
