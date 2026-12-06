package com.lumix.servicetools

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import java.security.MessageDigest

/**
 * Panasonic Lumix service-USB transport (04da:2370, vendor interface ff/a0/b0,
 * bulk OUT 0x01 / IN 0x82, 16-byte class-8 frames).
 *
 * "NOVA family" (GX80/GX85/GX7MK2, MC262): halfword read 0x9B / write 0x9C,
 * reply 0x36, 1 KiB block read 0x5C (1030-byte frames), bank word 0x38.
 *
 * Note: on Android the 0x40 class-specific control setup must be issued before every bulk
 * transfer (libusb does this implicitly; UsbDeviceConnection does not). It is a no-op that
 * carries no data — the arm()/prepare() calls below do it.
 */
fun hex(s: String): ByteArray = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
fun ByteArray.hx(): String = joinToString("") { "%02x".format(it) }
fun Byte.hx(): String = "%02x".format(this)

class LumixUsb private constructor(
    private val conn: UsbDeviceConnection,
    private val iface: UsbInterface,
    private val epOut: UsbEndpoint,
    private val epIn: UsbEndpoint,
) : AutoCloseable {
    var epInt: UsbEndpoint? = null
    var lastError: String = ""
    var diag: (String) -> Unit = {}
    @Volatile var verbose: Boolean = false
    private fun d(line: String) { if (verbose) diag(line) }

    companion object {
        const val VID = 0x04DA
        const val PID = 0x2370
        private const val TIMEOUT_MS = 4000

        fun isLumixService(d: UsbDevice) = d.vendorId == VID && d.productId == PID

        fun open(mgr: UsbManager, dev: UsbDevice): LumixUsb {
            var found: UsbInterface? = null
            var out: UsbEndpoint? = null
            var inp: UsbEndpoint? = null
            for (i in 0 until dev.interfaceCount) {
                val u = dev.getInterface(i)
                if (u.interfaceClass == 0xFF && u.interfaceSubclass == 0xA0 && u.interfaceProtocol == 0xB0) {
                    found = u
                    for (e in 0 until u.endpointCount) {
                        val ep = u.getEndpoint(e)
                        if (ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                            if (ep.address == 0x01) out = ep
                            else if (ep.address == 0x82) inp = ep
                        }
                    }
                    break
                }
            }
            if (found == null || out == null || inp == null)
                throw ServiceException("Lumix service interface ff/a0/b0 (OUT 01, IN 82) not found — is the camera in service mode?")
            val c = mgr.openDevice(dev) ?: throw ServiceException("openDevice failed (permission?)")
            if (!c.claimInterface(found, true)) { c.close(); throw ServiceException("claimInterface failed") }
            var epi: UsbEndpoint? = null
            for (e in 0 until found.endpointCount) {
                val ep = found.getEndpoint(e)
                if (ep.type == UsbConstants.USB_ENDPOINT_XFER_INT && ep.direction == UsbConstants.USB_DIR_IN) epi = ep
            }
            return LumixUsb(c, found, out, inp).also { it.epInt = epi }
        }

        /** checksum over bytes [1, len-2) — shared by all frame types. */
        fun checksum(f: ByteArray): Byte {
            var s = 0
            for (i in 1 until f.size - 2) s = (s + (f[i].toInt() and 0xFF)) and 0xFF
            return s.toByte()
        }

        fun sha256(b: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(b)
    }

    open class ServiceException(msg: String) : Exception(msg)
    /** The camera stopped answering — the dispatcher needs a USB reset (or replug). */
    class StallException(msg: String) : ServiceException(msg)

    @Volatile private var armed = false

    /**
     * Bring the pipe up. After claimInterface the first bulk OUT is rejected (ret=-1) until
     * the class-specific 0x40 setup has been issued once and the link has settled.
     * Observed on hardware (HONOR OTG → GX85 service). Harmless: the setup carries no data.
     */
    fun arm() {
        if (armed) return
        Thread.sleep(150)
        for (dir in intArrayOf(0, 1)) {
            try { conn.controlTransfer(0x40, 0, 0, dir, null, 0, TIMEOUT_MS) } catch (_: Exception) {}
        }
        armed = true
        d("armed (0x40 setup issued)")
    }

    private fun prepare(dir: Int) {
        val st = conn.controlTransfer(0x40, 0, 0, dir, null, 0, TIMEOUT_MS)
        if (st < 0) { lastError = "control(0x40,dir=$dir)=$st"; throw ServiceException("control setup (0x40, dir=$dir) failed: $st") }
    }

    private fun out(data: ByteArray) {
        arm()
        prepare(0)
        var off = 0
        var attempts = 0
        while (off < data.size) {
            val n = conn.bulkTransfer(epOut, data, off, minOf(data.size - off, if (data.size > 64) 64 else data.size), TIMEOUT_MS)
            if (data.size > 64) d("OUT pkt off=$off -> $n") else d("OUT ${data.size}B -> $n")
            if (n < 0) {
                // The pipe can need a moment after claim/enumeration. Retry ONLY the very
                // first packet of a frame, never a partially-sent one, and only a few times.
                if (off == 0 && attempts++ < 3) { Thread.sleep(150); prepare(0); continue }
                lastError = "bulkOut($off)=$n"; throw ServiceException("bulk OUT failed at $off (ret=$n)")
            }
            off += n
        }
    }

    /**
     * Read exactly [n] bytes from the IN endpoint. On a full-speed device the bulk packet is
     * 64 bytes; Android rejects oversized single transfers on some stacks (observed: 1030-byte
     * IN → ret=-1 at 1/1030 on a HONOR OTG host). Read in 64-byte packets and reassemble.
     */
    private fun inp(n: Int): ByteArray {
        prepare(1)
        val buf = ByteArray(n)
        var off = 0
        var misses = 0
        val deadline = android.os.SystemClock.elapsedRealtime() + 6000
        while (off < n) {
            val want = minOf(64, n - off)
            val r = conn.bulkTransfer(epIn, buf, off, want, TIMEOUT_MS)
            if (want == 64 || r >= 0) d("IN want $want -> $r")
            if (r > 0) { off += r; misses = 0; continue }
            // r == 0 (nothing arrived) or r < 0 (pipe error): a stuck dispatcher ACKs but sends
            // nothing. Bound the wait so the caller's stall recovery can run.
            if (++misses >= 3 || android.os.SystemClock.elapsedRealtime() > deadline) {
                lastError = "bulkIn($off/$n)=$r"
                throw StallException("camera stopped answering ($off/$n, last ret=$r)")
            }
        }
        return buf
    }

    // -------------------------------------------------------------- NOVA family (0x9B/0x9C/0x38/0x5C)

    private fun novaFrame(op: Int, serviceAddr: Int, value: Int?): ByteArray {
        val p = ByteArray(16)
        p[0] = 0x08; p[2] = 0xFF.toByte(); p[3] = op.toByte()
        put32(p, 4, serviceAddr)
        if (value != null) { p[8] = (value and 0xFF).toByte(); p[9] = ((value ushr 8) and 0xFF).toByte() }
        p[14] = checksum(p)
        return p
    }

    /** halfword read via op 0x9B; [serviceAddr] must already include the 0x80000000 window bit. */
    fun halfwordRead(serviceAddr: Int): Int {
        out(novaFrame(0x9B, serviceAddr, null))
        Thread.sleep(60)
        val cls = inp(1)
        d("  0x9b cls=${cls.hx()}")
        if (cls[0] != 0x08.toByte()) throw ServiceException("0x9b: bad response class ${cls[0].hx()}")
        val r = inp(16)
        d("  0x9b rep=${r.hx()}")
        if (r[0] != 0x08.toByte() || r[1] != 0.toByte() || r[2] != 0xFF.toByte() || r[3] != 0x36.toByte())
            throw ServiceException("0x9b: bad reply ${r.hx()}")
        return (r[4].toInt() and 0xFF) or ((r[5].toInt() and 0xFF) shl 8)
    }

    /** halfword write via op 0x9C; returns the raw ack so callers can verify. Never retried. */
    fun halfwordWrite(serviceAddr: Int, value: Int): ByteArray {
        out(novaFrame(0x9C, serviceAddr, value))
        Thread.sleep(60)
        val cls = inp(1)
        if (cls[0] != 0x08.toByte()) throw ServiceException("0x9c: bad response class ${cls[0].hx()}")
        val r = inp(16)
        if (r[14] != checksum(r) || r[15] != 0.toByte()) throw ServiceException("0x9c: bad ack framing ${r.hx()}")
        return r
    }

    /** bank/stored-area word read via op 0x38 (identity, battery, settings). */
    fun bankWord(index: Int, area: Int): Int {
        val p = ByteArray(16)
        p[0] = 0x08; p[2] = 0xFF.toByte(); p[3] = 0x38
        p[4] = (index and 0xFF).toByte(); p[5] = ((index ushr 8) and 0xFF).toByte()
        p[6] = area.toByte()
        p[14] = checksum(p)
        out(p)
        Thread.sleep(60)
        inp(1)
        val r = inp(16)
        if (r[0] != 0x08.toByte() || r[3] != 0x36.toByte() || r[14] != checksum(r))
            throw ServiceException("0x38: bad reply ${r.hx()}")
        return (r[4].toInt() and 0xFF) or ((r[5].toInt() and 0xFF) shl 8)
    }

    /** 1 KiB block read via op 0x5C (1030-byte request and reply). Address must be 1 KiB aligned. */
    fun blockRead(serviceAddr: Int): ByteArray {
        if (serviceAddr and 1023 != 0) throw ServiceException("block address must be 1 KiB aligned")
        val req = ByteArray(1030)
        req[0] = 0x01; req[2] = 0xFF.toByte(); req[3] = 0x5C
        put32(req, 4, serviceAddr); put32(req, 8, serviceAddr + 1024)
        req[1028] = checksum(req); req[1029] = 0
        out(req)
        val rep = inp(1030)
        if (rep[0] != 0x01.toByte() || rep[2] != 0xFF.toByte() || rep[3] != 0x05.toByte())
            throw ServiceException("0x5c: bad reply header ${rep.copyOfRange(0, 4).hx()}")
        if (rep[1029] != 0.toByte() || rep[1028] != checksum(rep)) throw ServiceException("0x5c: checksum mismatch")
        return rep.copyOfRange(4, 1028)
    }

    /**
     * READ-ONLY link probe. Sends nothing but the class control setup and listens.
     * Tells us whether the pipe moves at all, and what errno Android returns.
     */
    fun linkProbe(): String {
        val sb = StringBuilder()
        sb.append("control setup 0x40 dir=0: ")
        sb.append(try { val r = conn.controlTransfer(0x40, 0, 0, 0, null, 0, 1000); "$r" } catch (e: Exception) { "EX ${e.message}" })
        sb.append(" | dir=1: ")
        sb.append(try { val r = conn.controlTransfer(0x40, 0, 0, 1, null, 0, 1000); "$r" } catch (e: Exception) { "EX ${e.message}" })
        val b = ByteArray(64)
        sb.append(" | bulk IN(64, t=1500): ")
        sb.append(try { conn.bulkTransfer(epIn, b, 64, 1500) } catch (e: Exception) { "EX ${e.message}" })
        epInt?.let {
            sb.append(" | int IN(64, t=1500): ")
            sb.append(try { conn.bulkTransfer(it, b, 64, 1500) } catch (e: Exception) { "EX ${e.message}" })
        }
        return sb.toString()
    }

    /**
     * Same 1 KiB as [blockRead], read as 512 halfwords through op 0x9B. Android's bulk IN
     * rejects the 1030-byte 0x5C frames on this full-speed device (observed: ret=-1 at 1/1030),
     * while 0x9B works. ~30 s per KiB. Used for the key-block guard and calibration backup.
     */
    /** Called with (blocksDone, blocksTotal) during long halfword reads. */
    @Volatile var onProgress: ((Int, Int) -> Unit)? = null

    fun blockReadViaHalfwords(serviceAddr: Int): ByteArray {
        val out = ByteArray(1024)
        for (i in 0 until 512) {
            val w = halfwordRead(serviceAddr + i * 2)
            out[i * 2] = (w and 0xFF).toByte(); out[i * 2 + 1] = ((w ushr 8) and 0xFF).toByte()
        }
        return out
    }

    /** Try the native 0x5C block read; on framing/transport failure fall back to halfwords. */
    fun blockReadAuto(serviceAddr: Int): ByteArray {
        if (serviceAddr and 1023 != 0) throw ServiceException("block address must be 1 KiB aligned")
        return try { blockRead(serviceAddr) } catch (e: ServiceException) { blockReadViaHalfwords(serviceAddr) }
    }

    /**
     * Recover a stalled dispatcher in place. A broken exchange (failed IN, frame cut off)
     * leaves the camera's service dispatcher silent until the device is re-enumerated.
     * reset() does that from the host side (API 29+). The pipe must be re-armed after.
     */
    fun reset(): Boolean {
        // No public USB reset in the Android SDK. The camera's dispatcher recovers on a fresh
        // claim: release, close, settle, re-open. The caller re-opens via its opener.
        return try {
            try { conn.releaseInterface(iface) } catch (_: Exception) {}
            try { conn.close() } catch (_: Exception) {}
            armed = false
            Thread.sleep(600)
            diag("usb session recycled")
            true
        } catch (e: Exception) { diag("usb recycle failed: ${e.message}"); false }
    }

    /**
     * READ-ONLY diagnostic. Step through the exact exchange sequence the facts read uses and
     * report where the camera stops answering: single 0x9b → N bank words → 0x9b again, then
     * after a pause, then after a re-claim. Nothing is written.
     */
    fun sequenceDiag(): String {
        val sb = StringBuilder()
        fun t(label: String, fn: () -> Unit) {
            try { fn(); sb.append("$label: ok; ") } catch (e: Exception) { sb.append("$label: FAIL(${e.message}); ") }
        }
        t("ver#1") { halfwordRead(0x800A0002.toInt()) }
        for (n in intArrayOf(4, 12, 24)) {
            t("bank*") {
                for (k in 0 until n) bankWord(0x5EA0 + k, 0x20)
            }
            if (!sb.endsWith("ok; ")) { sb.append("(after ${n} words) "); break }
            sb.append("[$n words] ")
            t("ver#2") { halfwordRead(0x800A0002.toInt()) }
            if (!sb.endsWith("ok; ")) break
            sb.append(" ")
        }
        Thread.sleep(400)
        t("ver-after-pause") { halfwordRead(0x800A0002.toInt()) }
        return sb.toString()
    }

    private fun put32(p: ByteArray, o: Int, v: Int) {
        p[o] = (v and 0xFF).toByte(); p[o + 1] = ((v ushr 8) and 0xFF).toByte()
        p[o + 2] = ((v ushr 16) and 0xFF).toByte(); p[o + 3] = ((v ushr 24) and 0xFF).toByte()
    }

    override fun close() {
        try { conn.releaseInterface(iface) } catch (_: Exception) {}
        try { conn.close() } catch (_: Exception) {}
    }
}
