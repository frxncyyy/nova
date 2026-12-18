"""Built-in AES-5 content keys, by UPD model code.

These decrypt Panasonic's own firmware so the installer can rebuild an update package from the person's own
download. Each is recoverable from that model's own camera (read-only, over USB) and already circulates upstream;
MC262 = GX80 / GX85 / GX7 Mk II (already public upstream). The G80 family (MC361) key is NOT shipped here: G80 testers
supply it as a local file (aeskey.py, targets.json "aes5" key_file g80_aes5.key).

A model with no entry here must supply its key as a local file (aeskey.py). To add a camera, drop its key in.
"""

BUILTIN_KEYS = {
    b"MC262": bytes.fromhex("83fb5ef0c369cfa8961284c73fc82090"),
}
