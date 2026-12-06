package com.lumix.servicetools

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Bundle
import android.os.Vibrator
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.app.Activity
import androidx.core.content.ContextCompat
import java.io.File
import java.util.Locale

/**
 * Lumix Service Tools — no-root Android companion for NOVA's install step 1
 * (GX80/GX85/GX7MK2, MC262, fw 1.2/1.3): camera facts, calibration backup, volatile
 * pubkey patch. The camera's own updater then flashes the signed package from SD.
 *
 * Camera is identified by memory evidence, never by VID/PID. Nothing is written until
 * every guard for the detected profile passes.
 */
class MainActivity : Activity() {

    companion object {
        const val ACTION_USB_PERMISSION = "com.lumix.servicetools.USB_PERMISSION"
        const val ACTION_CMD = "com.lumix.servicetools.CMD"
    }

    private lateinit var root: LinearLayout
    private lateinit var banner: TextView
    private lateinit var logView: TextView
    private lateinit var progress: ProgressBar
    private val buttons = ArrayList<Button>()
    @Volatile private var busy = false

    private var usbManager: UsbManager? = null
    private var device: UsbDevice? = null
    private var kind = Profiles.Kind.UNKNOWN
    private var session: LumixUsb? = null          // ONE session per attach: detect + status + run share it
    private var sessionDevice: UsbDevice? = null
    @Volatile private var pendingCmd: String? = null

    private val permissionReceiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            if (i.action != ACTION_USB_PERMISSION) return
            if (i.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)) {
                log("USB permission granted.")
                Thread { detectAndShow() }.start()
            } else {
                setBanner("USB permission denied — cannot talk to the camera.", 0xFFEF4444.toInt())
            }
        }
    }

    // -------------------------------------------------------------------------- UI

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        usbManager = getSystemService(Context.USB_SERVICE) as UsbManager
        buildUi()
        ContextCompat.registerReceiver(this, CmdReceiver(), IntentFilter(ACTION_CMD), ContextCompat.RECEIVER_EXPORTED)
        val filter = IntentFilter(ACTION_USB_PERMISSION)
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(permissionReceiver, filter, RECEIVER_NOT_EXPORTED)
        else registerReceiver(permissionReceiver, filter)

        // an adb "cmd" extra must work whether the activity was just created or resumed
        intent?.getStringExtra("cmd")?.let { cmd -> pendingCmd = cmd }
        val dev = intent?.getParcelableExtra<UsbDevice>(UsbManager.EXTRA_DEVICE)
        if (dev != null && LumixUsb.isLumixService(dev)) onAttached(dev)
        else findDevice()?.let { onAttached(it) } ?: run {
            setBanner("Waiting for a Lumix in service mode over USB-OTG (04DA:2370)…", 0xFF93C5FD.toInt())
            log("Boot combo: camera OFF → hold PLAYBACK + AF/AE LOCK (+ RIGHT on GX85) → power ON.")
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra("cmd")?.let { cmd ->
            pendingCmd = cmd
            cmdVerbose = (cmd == "detect" || cmd == "status")
            android.util.Log.i("LumixSvc", "-- cmd: $cmd --")
            val found = findDevice()
            android.util.Log.i("LumixSvc", "deviceList=${usbManager?.deviceList?.values?.joinToString { "%04x:%04x".format(it.vendorId, it.productId) }} picked=${found?.let { "%04x:%04x".format(it.vendorId, it.productId) }} hasPerm=${found?.let { usbManager?.hasPermission(it) }}")
            if (found != null && device == null) onAttached(found)
            log("-- cmd: $cmd --")
            when (cmd) {
                "detect" -> detectAndShow()
                "status" -> runStatus()
                "run" -> runPrimary()
                "backup" -> runBackup()
                "state" -> runState()
                "probe" -> runProbe()
                "patch" -> gx85PatchOnly()
                "loader" -> runLoaderCheck()
            }
            return
        }
        val dev = intent.getParcelableExtra<UsbDevice>(UsbManager.EXTRA_DEVICE) ?: return
        if (LumixUsb.isLumixService(dev)) onAttached(dev)
    }

    override fun onDestroy() { unregisterReceiver(permissionReceiver); super.onDestroy() }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun buildUi() {
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xFF0B0F17.toInt())
            setPadding(dp(16), dp(24), dp(16), dp(16))
        }
        val title = TextView(this).apply { text = "Lumix Service Tools"; textSize = 22f; setTextColor(0xFFFFFFFF.toInt()) }
        val sub = TextView(this).apply {
            text = "Detects the camera by its memory, never by VID/PID. Volatile RAM only — " +
                   "Volatile RAM only — powering the camera off restores stock. GX80/GX85/GX7MK2: NOVA install step 1."
            textSize = 12f; setTextColor(0xFF94A3B8.toInt())
        }
        banner = TextView(this).apply { textSize = 14f; setTextColor(0xFF93C5FD.toInt()); setPadding(0, dp(12), 0, dp(12)) }
        progress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = false; max = 100; progress = 0
        }
        root.addView(title); root.addView(sub); root.addView(banner); root.addView(progress)

        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(12), 0, dp(6)) }
        addButton(row, "DETECT") { detectAndShow() }
        row.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        addButton(row, "STATUS") { runStatus() }
        root.addView(row)

        val row2 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        addButton(row2, "RUN") { runPrimary() }
        row2.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        addButton(row2, "BACKUP CALIB") { runBackup() }
        root.addView(row2)

        logView = TextView(this).apply {
            typeface = android.graphics.Typeface.MONOSPACE
            textSize = 11f; setTextColor(0xFF93C5FD.toInt())
            setTextIsSelectable(true)
        }
        val scroll = ScrollView(this).apply { addView(logView) }
        root.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(ScrollView(this).apply { addView(root) })
        setButtonsEnabled(false)
    }

    private fun addButton(row: LinearLayout, label: String, fn: () -> Unit) {
        val b = Button(this).apply {
            text = label; textSize = 12f; isAllCaps = false
            setBackgroundColor(0xFF2563EB.toInt()); setTextColor(0xFFFFFFFF.toInt())
            setOnClickListener { if (!busy) fn() }
        }
        row.addView(b, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { rightMargin = dp(8) })
        buttons.add(b)
    }

    private fun setButtonsEnabled(on: Boolean) { runOnUiThread { buttons.forEach { it.isEnabled = on } } }

    private fun log(s: String) {
        android.util.Log.i("LumixSvc", s)
        try {
            val dir = getExternalFilesDir(null) ?: filesDir
            java.io.File(dir, "svc_log.txt").appendText(s + "\n")
        } catch (_: Exception) {}
        runOnUiThread { logView.append(s + "\n"); (logView.parent.parent as? ScrollView)?.post { (logView.parent.parent as ScrollView).fullScroll(View.FOCUS_DOWN) } }
    }

    private fun setBanner(s: String, color: Int) { runOnUiThread { banner.text = s; banner.setTextColor(color) } }
    private fun buzz() { (getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator)?.let { if (it.hasVibrator()) if (Build.VERSION.SDK_INT >= 26) it.vibrate(android.os.VibrationEffect.createWaveform(longArrayOf(0, 60, 60, 60), -1)) else @Suppress("DEPRECATION") it.vibrate(longArrayOf(0, 60, 60, 60), -1) } }

    // --------------------------------------------------------------------- attach

    private fun findDevice(): UsbDevice? = usbManager?.deviceList?.values?.firstOrNull { LumixUsb.isLumixService(it) }

    private fun onAttached(dev: UsbDevice) {
        if (device != null && sessionDevice != dev) { try { session?.close() } catch (_: Exception) {}; session = null }
        device = dev
        setBanner("Lumix service device attached (%04x:%04x, %d interfaces).".format(dev.vendorId, dev.productId, dev.interfaceCount), 0xFF4ADE80.toInt())
        log("attached: ${String.format(Locale.US, "%04x:%04x", dev.vendorId, dev.productId)} ifaces=${dev.interfaceCount}")
        // full descriptor dump — this is the phone's kernel view of the camera
        log(String.format(Locale.US, "  devclass=%02x subclass=%02x protocol=%02x proto=%s mfg=%s product=%s",
            dev.deviceClass, dev.deviceSubclass, dev.deviceProtocol, dev.version, dev.manufacturerName, dev.productName))
        for (i in 0 until dev.interfaceCount) {
            val u = dev.getInterface(i)
            log(String.format(Locale.US, "  iface%d class=%02x sub=%02x proto=%02x eps=%d", i, u.interfaceClass, u.interfaceSubclass, u.interfaceProtocol, u.endpointCount))
            for (e in 0 until u.endpointCount) {
                val ep = u.getEndpoint(e)
                log(String.format(Locale.US, "    ep addr=%02x type=%d dir=%d maxpkt=%d interval=%d",
                    ep.address, ep.type, ep.direction, ep.maxPacketSize, ep.interval))
            }
        }
        android.util.Log.i("LumixSvc", "device dumped")
        val um = usbManager ?: return
        if (um.hasPermission(dev)) Thread { detectAndShow(); pendingCmd?.let { c -> pendingCmd = null; runCommand(c) } }.start()
        else {
            val flags = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            um.requestPermission(dev, PendingIntent.getBroadcast(this, 0, Intent(ACTION_USB_PERMISSION).setPackage(packageName), flags))
        }
    }

    @Volatile private var cmdVerbose = false

    private fun hasSavedBackup(): Boolean {
        val dir = getExternalFilesDir(null) ?: filesDir
        val f = File(dir, "gx85_calib_latest.bin")
        return f.exists() && f.length() == 49152L
    }

    fun runExternalCommand(cmd: String) { runCommand(cmd) }

    /** READ-ONLY: the SD-loader hook status (NOVA: loader_status @0x3f100, payload head @0x800000). */
    private fun runLoaderCheck() {
        withUsb { usb ->
            fun rd(l: Int) = usb.halfwordRead((0x80000000L + l.toLong()).toInt())
            val w = IntArray(10) { rd(0x3F100 + it * 2) }
            log("loader_status @0x3f100: " + w.joinToString(" ") { "0x%08x".format(it) })
            log("  open_rc=0x%08x bytes_read=0x%08x ret=0x%08x min_tries=0x%08x cell=0x%08x".format(
                w[0], w[1], w[2], w[3], w[4]))
            val head = ByteArray(24)
            for (i in 0 until 12) {
                val v = rd(0x800000 + i * 2)
                head[i * 2] = (v and 0xFF).toByte(); head[i * 2 + 1] = ((v ushr 8) and 0xFF).toByte()
            }
            log("payload head @0x800000: " + head.hx())
            log("  magic=" + String(head.take(4).toByteArray()) + (if (String(head.take(4).toByteArray()) == "GXLD") "  → LOADER HOOK LIVE" else "  → no payload loaded"))
            // NOVA's own payload (dispatcher loads it at 0x80c000 per NOVA's build notes)
            val np = ByteArray(8)
            for (i in 0 until 4) {
                val v = rd(0x80C000 + i * 2)
                np[i * 2] = (v and 0xFF).toByte(); np[i * 2 + 1] = ((v ushr 8) and 0xFF).toByte()
            }
            log("NOVA payload @0x80c000: " + np.hx() + "  magic=" + String(np.take(4).toByteArray()))
        }
    }

    private fun runCommand(cmd: String) {
        when (cmd) {
            "detect" -> detectAndShow()
            "status" -> runStatus()
            "run" -> runPrimary()
            "backup" -> runBackup()
            "patch" -> gx85PatchOnly()
            "state" -> runState()
            "probe" -> runProbe()
            "loader" -> runLoaderCheck()
        }
    }

    private fun openSession(dev: UsbDevice): LumixUsb {
        val u = LumixUsb.open(usbManager!!, dev)
        u.diag = { line -> log("    $line") }
        u.verbose = cmdVerbose
        u.onProgress = { done, total ->
            // one line per 4 KiB so logcat survives a 48 KiB backup
            if (done % 4 == 0) { log("backup progress: $done / $total KiB"); runOnUiThread { progress.progress = (done * 50) / total } }
        }
        return u
    }

    private fun withUsb(fn: (LumixUsb) -> Unit) {
        val dev = device ?: findDevice() ?: run {
            setBanner("No 04da:2370 device. Boot service mode, plug OTG, tap DETECT.", 0xFFF59E0B.toInt()); return
        }
        device = dev
        busy = true; setButtonsEnabled(false); runOnUiThread { progress.progress = 0 }
        Thread {
            try {
                val usb = if (session != null && sessionDevice == dev) session!! else openSession(dev).also { session = it; sessionDevice = dev }
                try { fn(usb) } catch (e: LumixUsb.StallException) {
                    log("stall: ${e.message} → recycling USB session and retrying once")
                    usb.reset(); session = null
                    val usb2 = openSession(dev).also { session = it; sessionDevice = dev }
                    fn(usb2)
                }
            } catch (e: Exception) {
                log("ERROR: ${e.message}")
                setBanner("Failed: ${e.message} — unplug/replug the camera, then DETECT again.", 0xFFF87171.toInt())
                // a dead dispatcher needs a re-attach; drop the session so the next action re-opens
                try { session?.close() } catch (_: Exception) {}
                session = null
            } finally {
                busy = false; setButtonsEnabled(true)
            }
        }.start()
    }

    // ------------------------------------------------------------------ actions

    private fun detectAndShow() {
        val dev = device ?: findDevice() ?: run {
            setBanner("No 04da:2370 device. Boot service mode, plug OTG, tap DETECT.", 0xFFF59E0B.toInt()); return
        }
        device = dev
        busy = true; setButtonsEnabled(false); runOnUiThread { progress.progress = 0 }
        Thread {
            // close any stale session first (camera may have been re-attached)
            session?.close(); session = null
            var evidence = "n/a"
            // GX85 probe — this session is KEPT for status/run (the dispatcher dislikes re-open)
            try {
                val usb = openSession(dev)
                val ver = usb.halfwordRead(Profiles.GX85.VERSION_WORD_ADDR)
                evidence = "version@0x800a0002=0x%04x".format(ver)
                if (ver == Profiles.GX85.VERSION_V13 || ver == Profiles.GX85.VERSION_V12) {
                    session = usb; sessionDevice = dev
                    kind = Profiles.Kind.GX85
                    try { probeWords(usb) } catch (e: Exception) { log("probe: ${e.message}") }
                    log("detect: GX85"); log("  $evidence")
                    setBanner("Detected: GX80/GX85/GX7MK2 (MC262). RUN = facts → guard → backup → RAM pubkey patch (NOVA step 1).", 0xFF4ADE80.toInt())
                    busy = false; setButtonsEnabled(true); return@Thread
                }
                usb.close()
            } catch (e: Exception) { evidence = "GX85 probe: ${e.message}" }

            kind = Profiles.Kind.UNKNOWN
            log("detect: UNKNOWN"); log("  $evidence")
            setBanner("Unknown camera / not in service mode. Nothing will be written.", 0xFFF59E0B.toInt())
            busy = false; setButtonsEnabled(true)
        }.start()
    }

    private fun runStatus() = withUsb { usb ->
        when (kind) {
            Profiles.Kind.GX85 -> gx85Status(usb)
            Profiles.Kind.UNKNOWN -> log("status: detect first")
        }
    }

    private fun runPrimary() {
        when (kind) {
            Profiles.Kind.GX85 -> if (hasSavedBackup()) gx85PatchOnly() else gx85Run()
            Profiles.Kind.UNKNOWN -> setBanner("DETECT first — refusing to write to an unidentified camera.", 0xFFF59E0B.toInt())
        }
    }

    /** READ-ONLY: the camera-state words the stock updater gates on. */
    private fun runState() {
        withUsb { usb ->
            val ver = usb.halfwordRead(0x800A0002.toInt())
            log("version word        = 0x%04x".format(ver))
            // NOVA settings words (linked → service window)
            for ((n, a) in listOf("init_state" to 0x40426, "area_code" to 0x40428, "region_gate" to 0x4025b, "hw_latch" to 0x1f53b4c)) {
                log("  %-12s @0x%06x = 0x%04x".format(n, a, usb.halfwordRead((0x80000000L + a.toLong()).toInt())))
            }
            // the stock updater's runtime gate: [0x206e264+0x910] must be 2, [+0x4d0] ∈ {0x1013,0x1014}; [0x20709b8+0x9f] ∈ {0,1,2}
            val b = 0x206e264
            log("  updater mode  [0x206e264+0x910] = %d   (needs 2)".format(usb.halfwordRead((0x80000000.toInt() + b + 0x910))))
            log("  updater state [0x206e264+0x4d0] = 0x%04x (needs 0x1013 or 0x1014)".format(usb.halfwordRead((0x80000000.toInt() + b + 0x4d0))))
            val fl = usb.halfwordRead((0x80000000L + 0x20709b8L + 0x9fL).toInt())
            log("  updater flag  [0x20709b8+0x9f]  = %d   (0,1,2 acceptable)".format(fl and 0xFF))
            log("  battery       [0x1d78670]       = %d".format(usb.halfwordRead(0x81D78670.toInt()) and 0xFF))
        }
    }

    /** READ-ONLY: is the running program RAM-resident and writable? (probe a few known words) */
    private fun runProbe() {
        withUsb { usb -> probeWords(usb) }
    }

    private fun probeProgram(dev: UsbDevice) {
        openSession(dev).use { usb -> probeWords(usb) }
    }

    private fun probeWords(usb: LumixUsb) {
        run {
            fun rd(a: Int) = usb.halfwordRead(a)
            // hook site 0x1a7f5c (expect BL 0x1a7862 = fff7 81fc) via the service window
            val w = rd(0x8001A7F5C.toInt())
            log("linked 0x1a7f5c (hook site) = 0x%04x  (flash has fff7 -> low hw = 0xf7ff)".format(w))
            log("  -> in RAM window: %s".format(if (w == 0xF7FF.toInt() or 0) "MATCHES flash (RAM-resident)" else "differs"))
            val v = rd(0x80007DD3D7.toInt())
            log("linked 0x7dd3d7 (program end) = 0x%04x".format(v))
            val d = rd(0x80007E0000.toInt())
            log("linked 0x7e0000 (past image end) = 0x%04x".format(d))
            val r = rd(0x8000800000.toInt())
            log("linked 0x800000 (NOVA loader zone, RAM) = 0x%04x".format(r))
            log("state struct @0x206e264+0x910 = 0x%04x".format(rd((0x80000000L + 0x206e264L + 0x910L).toInt())))
        }
    }

    private fun runBackup() {
        if (kind != Profiles.Kind.GX85) { setBanner("Calibration backup applies to GX80/GX85/GX7MK2 only.", 0xFFF59E0B.toInt()); return }
        runPrimaryBackupOnly()
    }

    // --------------------------------------------------------- GX85 (NOVA step 1)

    private fun gx85Status(usb: LumixUsb) {
        val ver = usb.halfwordRead(Profiles.GX85.VERSION_WORD_ADDR)
        log("version word @0x800a0002 = 0x%04x".format(ver))
        log("identity = \"${readIdentity(usb)}\"")
        val bat = usb.halfwordRead(Profiles.GX85.BATTERY_ADDR)
        log("battery halfword @0x81d78670 = 0x%04x".format(bat))
        // key block via halfwords (0x5c block op cannot be delivered atomically from Android)
        log("reading key block 0x8065b800 as 512 halfwords…")
        val blk = ByteArray(1024)
        for (i in 0 until 512) {
            val w = usb.halfwordRead(Profiles.GX85.KEY_BLOCK_ADDR + i * 2)
            blk[i * 2] = (w and 0xFF).toByte(); blk[i * 2 + 1] = ((w ushr 8) and 0xFF).toByte()
        }
        val sha = LumixUsb.sha256(blk)
        log("key block sha256(halfwords) = ${sha.hx()}")
        log("  pubkey bytes @+0x1d2: ${blk.copyOfRange(0x1d2, 0x1d2 + 32).hx()}")
        when {
            sha.contentEquals(Profiles.GX85.KEY_BLOCK_OFFICIAL_SHA) -> log("  => OFFICIAL (matches NOVA guard) — halfword port PROVEN")
            sha.contentEquals(Profiles.GX85.KEY_BLOCK_CUSTOM_SHA) -> log("  => CUSTOM (NOVA key present)")
            else -> log("  => differs from NOVA OFFICIAL guard 2399a154… — halfword reads see different bytes or block differs")
        }
    }

    private fun readIdentity(usb: LumixUsb): String {
        val sb = StringBuilder()
        for (k in 0 until Profiles.GX85.IDENTITY_WORDS) {
            val w = usb.bankWord(Profiles.GX85.IDENTITY_INDEX + k, Profiles.GX85.IDENTITY_AREA)
            sb.append((w and 0xFF).toChar()); sb.append(((w ushr 8) and 0xFF).toChar())
        }
        return sb.toString().trim('\u0000', ' ')
    }

    private fun batteryLabel(b: Int) = when (b) {
        1 -> "(3 bars)"; 2 -> "(2 bars)"; 3 -> "(1 bar)"; 4 -> "(low)"; 5 -> "(exhausted)"; 6 -> "(error)"; else -> "(?)"
    }

    /** Reads the 1 KiB guard block and classifies it. */
    private fun keyState(usb: LumixUsb): Pair<Profiles.GX85.KeyState, String> {
        val sha = LumixUsb.sha256(usb.blockReadViaHalfwords(Profiles.GX85.KEY_BLOCK_ADDR))
        return when {
            sha.contentEquals(Profiles.GX85.KEY_BLOCK_OFFICIAL_SHA) -> Profiles.GX85.KeyState.OFFICIAL to "OFFICIAL (stock Panasonic key)"
            sha.contentEquals(Profiles.GX85.KEY_BLOCK_CUSTOM_SHA) -> Profiles.GX85.KeyState.CUSTOM to "CUSTOM (NOVA key already present)"
            else -> Profiles.GX85.KeyState.UNKNOWN to "UNKNOWN (${sha.hx().take(16)}…)"
        }
    }

    private fun gx85Backup(usb: LumixUsb) {
        setBanner("Backing up calibration/settings (48 KiB @0x8049000)…", 0xFF60A5FA.toInt())
        val data = ByteArray(Profiles.GX85.CALIB_BLOCKS * 1024)
        for (i in 0 until Profiles.GX85.CALIB_BLOCKS) {
            usb.blockReadViaHalfwords(Profiles.GX85.CALIB_ADDR + i * 1024).copyInto(data, i * 1024)
            runOnUiThread { progress.progress = ((i + 1) * 100) / Profiles.GX85.CALIB_BLOCKS }
        }
        val f = save("gx85_calib_%d.bin", data)
        log("saved ${f.absolutePath}  sha256=${LumixUsb.sha256(data).hx()}")
        setBanner("Calibration backup saved (${f.name}).", 0xFF4ADE80.toInt())
    }

    private fun save(pattern: String, data: ByteArray): File {
        val dir = getExternalFilesDir(null) ?: filesDir
        val f = File(dir, pattern.format(System.currentTimeMillis()))
        f.writeBytes(data)
        return f
    }

    /** Runs a read step; on a dispatcher stall recycles the USB session and retries the step. */
    private fun robust(dev: UsbDevice, step: String, fn: (LumixUsb) -> Unit): LumixUsb {
        var usb = session?.takeIf { sessionDevice == dev } ?: openSession(dev).also { session = it; sessionDevice = dev }
        var tries = 0
        while (true) {
            try { fn(usb); return usb }
            catch (e: LumixUsb.StallException) {
                if (++tries > 4) throw e
                log("stall during $step → recycling session (try $tries)")
                usb.reset(); session = null
                usb = openSession(dev).also { session = it; sessionDevice = dev }
            }
        }
    }

    private var runDev: UsbDevice? = null
    private fun <T> rd(step: String, fn: (LumixUsb) -> T): T { var v: T? = null; robust(runDev!!, step) { v = fn(it) }; return v!! }

    // Phase 1: facts + guard + calibration backup. Read-only. Nothing written.
    private fun gx85BackupPhase(): Boolean {
        val dev = runDev!!
        val ver = rd("version") { it.halfwordRead(Profiles.GX85.VERSION_WORD_ADDR) }
        log("version word = 0x%04x".format(ver))
        if (ver != Profiles.GX85.VERSION_V13) { setBanner("STOP: firmware 0x%04x ≠ 1.3 — packages are for v1.3. Nothing written.".format(ver), 0xFFF87171.toInt()); return false }
        val ident = rd("identity") { readIdentity(it) }
        log("identity = \"$ident\"")
        if (!Profiles.GX85.identityAccepts(ident)) { setBanner("STOP: identity not GX80/GX85/GX7MK2. Nothing written.", 0xFFF87171.toInt()); return false }
        val bat = rd("battery") { it.halfwordRead(Profiles.GX85.BATTERY_ADDR) }
        // Advisory only: this address is read by NOVA through the block op; via 0x9b it is unreliable
        // (hardware: read "2" on a ~100% battery while the key block read perfectly). Not a gate.
        log("battery halfword @0x81d78670 = 0x%04x (advisory — halfword read is unreliable here)".format(bat))
        val (state, desc) = rd("key block") { keyState(it) }
        log("key block: $desc")
        when (state) {
            Profiles.GX85.KeyState.CUSTOM -> { setBanner("NOVA key already in RAM — skip to the SD update.", 0xFF4ADE80.toInt()); return false }
            Profiles.GX85.KeyState.UNKNOWN -> { setBanner("STOP: key block hash unknown — camera state not recognised. Nothing written.", 0xFFF87171.toInt()); return false }
            Profiles.GX85.KeyState.OFFICIAL -> {}
        }
        log("calibration backup: 48 KiB @0x8049000 via halfwords (24,576 reads, ~20-25 min)…")
        // Incremental: every KiB is flushed to disk as soon as it is read, so a stall or power
        // cycle only costs the blocks not yet read. A resume picks up at the first missing block.
        val dir = getExternalFilesDir(null) ?: filesDir
        val part = File(dir, "gx85_calib_partial.bin")
        val calib = ByteArray(Profiles.GX85.CALIB_BLOCKS * 1024)
        var start = 0
        if (part.exists() && part.length() % 1024 == 0L && part.length() <= calib.size) {
            val have = part.readBytes(); have.copyInto(calib); start = have.size / 1024
            log("resume: $start / ${Profiles.GX85.CALIB_BLOCKS} KiB already on disk")
        }
        var i = start
        val fos = java.io.FileOutputStream(part, true)
        try {
            while (i < Profiles.GX85.CALIB_BLOCKS) {
                val blk = rd("calib block $i") { it.blockReadViaHalfwords(Profiles.GX85.CALIB_ADDR + i * 1024) }
                blk.copyInto(calib, i * 1024)
                fos.write(blk); fos.flush()
                i++
                session?.onProgress?.invoke(i, Profiles.GX85.CALIB_BLOCKS)
            }
        } finally { fos.close() }
        val f = save("gx85_calib_%d.bin", calib)
        save("gx85_calib_latest.bin", calib)
        part.delete()
        log("calibration backup: ${f.name}  sha256=${LumixUsb.sha256(calib).hx()}")
        setBanner("Backup saved.", 0xFF4ADE80.toInt())
        return true
    }

    // Phase 2: volatile pubkey patch. Each halfword write is ack-verified; the index only
    // advances on a verified ack, so a stall mid-patch resumes at the exact unwritten word.
    private fun gx85PatchPhase() {
        val dev = runDev!!
        log("patching verifier pubkey @0x8065b9d2 (32 halfwords, volatile)…")
        var i = 0
        var lastError: Exception? = null
        while (i < 32) {
            val v = (Profiles.GX85.PUBKEY_LE[i * 2].toInt() and 0xFF) or ((Profiles.GX85.PUBKEY_LE[i * 2 + 1].toInt() and 0xFF) shl 8)
            val usb = session?.takeIf { sessionDevice == dev } ?: openSession(dev).also { session = it; sessionDevice = dev }
            try {
                val ack = usb.halfwordWrite(Profiles.GX85.KEY_ADDR + i * 2, v)
                if ((ack[3].toInt() and 0xFF) != Profiles.GX85.ACK_OK_OP) throw LumixUsb.ServiceException("write $i not acked: ${ack.hx()}")
                i++   // verified → advance
                runOnUiThread { progress.progress = 50 + (i * 45) / 32 }
            } catch (e: LumixUsb.StallException) {
                // We do NOT know if the camera took this word. Read it back after recycling;
                // if it matches the target, it landed; if it matches stock, resend. Otherwise stop.
                log("stall at word $i → recycling, then read-back to decide")
                usb.reset(); session = null
                val usb2 = openSession(dev).also { session = it; sessionDevice = dev }
                val cur = usb2.halfwordRead(Profiles.GX85.KEY_ADDR + i * 2)
                val stock = (Profiles.GX85.PUBKEY_LE_STOCK[i * 2].toInt() and 0xFF) or ((Profiles.GX85.PUBKEY_LE_STOCK[i * 2 + 1].toInt() and 0xFF) shl 8)
                when (cur) {
                    v -> { log("  word $i did land"); i++ }
                    stock -> log("  word $i did not land — resending")
                    else -> throw LumixUsb.ServiceException("word $i is 0x%04x (neither stock nor target) — STOP".format(cur))
                }
            }
        }
        val after = rd("verify") { keyState(it) }
        if (after.first == Profiles.GX85.KeyState.CUSTOM) {
            runOnUiThread { progress.progress = 100 }; buzz()
            log("verify: key block now CUSTOM — patch APPLIED.")
            setBanner("PATCH APPLIED (volatile). Do NOT power-cycle. Now: SD with gx80_v13_key_v131_signed.bin → camera update → Yes.", 0xFF4ADE80.toInt())
        } else {
            setBanner("VERIFY FAILED (${after.second}). Do NOT confirm any update. Power-cycle to revert.", 0xFFF87171.toInt())
        }
    }

    private fun runPrimaryBackupOnly() = gx85Run(backupOnly = true)

    /** Guards + volatile patch only. The calibration backup is already saved (gx85_calib_latest.bin). */
    private fun gx85PatchOnly() {
        val dev = device ?: findDevice() ?: run { setBanner("No camera.", 0xFFF59E0B.toInt()); return }
        runDev = dev
        busy = true; setButtonsEnabled(false); runOnUiThread { progress.progress = 0 }
        Thread {
            try {
                setBanner("Patch only — facts → guard → volatile pubkey patch…", 0xFF60A5FA.toInt())
                val ver = rd("version") { it.halfwordRead(Profiles.GX85.VERSION_WORD_ADDR) }
                log("version word = 0x%04x".format(ver))
                if (ver != Profiles.GX85.VERSION_V13) { setBanner("STOP: firmware 0x%04x ≠ 0x0133/0x0130 — nothing written.".format(ver), 0xFFF87171.toInt()); return@Thread }
                val ident = rd("identity") { readIdentity(it) }
                log("identity = \"$ident\"")
                if (!Profiles.GX85.identityAccepts(ident)) { setBanner("STOP: identity not GX80/GX85/GX7MK2. Nothing written.", 0xFFF87171.toInt()); return@Thread }
                val bat = rd("battery") { it.halfwordRead(Profiles.GX85.BATTERY_ADDR) }
                log("battery halfword = 0x%04x (advisory)".format(bat))
                val (state, desc) = rd("key block") { keyState(it) }
                log("key block: $desc")
                when (state) {
                    Profiles.GX85.KeyState.CUSTOM -> { setBanner("NOVA key already in RAM — answer YES on the camera now.", 0xFF4ADE80.toInt()); return@Thread }
                    Profiles.GX85.KeyState.UNKNOWN -> { setBanner("STOP: key block hash unknown — nothing written.", 0xFFF87171.toInt()); return@Thread }
                    Profiles.GX85.KeyState.OFFICIAL -> {}
                }
                gx85PatchPhase()
            } catch (e: Exception) {
                log("ERROR: ${e.message}")
                setBanner("Stopped: ${e.message}", 0xFFF87171.toInt())
                try { session?.close() } catch (_: Exception) {}
                session = null
            } finally { busy = false; setButtonsEnabled(true) }
        }.start()
    }

    private fun gx85Run(backupOnly: Boolean = false) {
        val dev = device ?: findDevice() ?: run { setBanner("No camera.", 0xFFF59E0B.toInt()); return }
        runDev = dev
        busy = true; setButtonsEnabled(false); runOnUiThread { progress.progress = 0 }
        Thread {
            try {
                setBanner(if (backupOnly) "BACKUP ONLY — facts → guard → calibration backup (read-only, nothing written)…"
                          else "NOVA step 1 — phase 1/2: facts → guard → calibration backup (read-only)…", 0xFF60A5FA.toInt())
                if (backupOnly) {
                    if (gx85BackupPhase()) {
                        runOnUiThread { progress.progress = 100 }; buzz()
                        setBanner("BACKUP DONE (nothing written). Patch NOT applied — SD card next.", 0xFF4ADE80.toInt())
                    }
                    return@Thread
                }
                if (gx85BackupPhase()) {
                    setBanner("Phase 2/2: volatile pubkey patch @0x8065b9d2…", 0xFF60A5FA.toInt())
                    gx85PatchPhase()
                }
            } catch (e: Exception) {
                log("ERROR: ${e.message}")
                setBanner("Stopped: ${e.message} — unplug/replug, DETECT, RUN again. Writes are never repeated blind.", 0xFFF87171.toInt())
                try { session?.close() } catch (_: Exception) {}
                session = null
            } finally { busy = false; setButtonsEnabled(true) }
        }.start()
    }
}

/** Broadcast trigger so the tool can be driven without touching the screen. */
class CmdReceiver : BroadcastReceiver() {
    override fun onReceive(c: Context, i: Intent) {
        val cmd = i.getStringExtra("cmd") ?: return
        android.util.Log.i("LumixSvc", "-- broadcast: $cmd --")
        val act = c as? MainActivity ?: return
        act.runExternalCommand(cmd)
    }
}
