import unittest

from mcp.easytier_adb_mcp.policy import CidrAllowlist, CommandPolicy, Decision, normalize_path, redact


class CidrTests(unittest.TestCase):
    def test_virtual_blocks_and_boundaries(self):
        default = CidrAllowlist()
        self.assertTrue(default.allows("10.144.144.1"))
        for ip in ("10.144.144.0", "10.144.144.255", "10.144.143.1", "10.0.0.1", "192.168.0.1"):
            self.assertFalse(default.allows(ip))
        rules = CidrAllowlist(["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"])
        for i in range(256):
            self.assertEqual(rules.allows(f"172.{i}.1.1"), 16 <= i <= 31)
            self.assertEqual(rules.allows(f"100.{i}.1.1"), 64 <= i <= 127)
            self.assertEqual(rules.allows(f"192.{i}.1.1"), i == 168)
            self.assertEqual(rules.allows(f"{i}.1.1.1"), i == 10)

    def test_host_and_point_to_point(self):
        rules = CidrAllowlist(["192.168.1.255/32", "100.64.0.0/31"])
        for ip in ("192.168.1.255", "100.64.0.0", "100.64.0.1"):
            self.assertTrue(rules.allows(ip))
        self.assertFalse(rules.allows("100.64.0.2"))

    def test_invalid_rules_fail_as_a_unit(self):
        for invalid in ("", "10.0.0.1/24", "10.0.0.0/08", "10.0.0.0/8 ", "10.0.0.0/８", "10.0.0.0/+8",
                        "0.0.0.0/0", "127.0.0.0/8", "203.0.113.0/24", "172.0.0.0/11", "10.0.0.0/7",
                        "192.168.0.0/15", "100.0.0.0/9", "10.0.0.0/255.0.0.0", "10.0.0.0/33",
                        "10.0.0.1", "10.0.0.0/8/8", "::ffff:10.0.0.0/8"):
            with self.assertRaises(ValueError):
                CidrAllowlist(["10.0.0.0/8", invalid])
        with self.assertRaises(ValueError):
            CidrAllowlist([])

    def test_noncanonical_sources(self):
        rules = CidrAllowlist()
        for bad in (None, 123, "", "10.144.144.1\n", "010.144.144.1", "10.144.144.01", "+10.144.144.1",
                    "10.144.144.256", "10.144.144.１", "10.144.144.1:5555", "10.144.144.1/32",
                    "10.144.144.1\0", " 10.144.144.1", "::ffff:10.144.144.1", "localhost", "10.144.1"):
            self.assertFalse(rules.allows(bad))


class CommandTests(unittest.TestCase):
    def test_read_ids(self):
        cases = {
            "getprop": "getprop", "getprop ro.product.model": "getprop", "pm list": "pm_list",
            "pm list packages -3": "pm_list", "pm list features": "pm_list", "pm list users": "pm_list",
            "dumpsys battery": "battery", "dumpsys deviceidle": "deviceidle", "dumpsys meminfo": "meminfo",
            "dumpsys meminfo com.example.demo": "meminfo", "dumpsys meminfo 101": "meminfo",
            "logcat -d": "logcat", "logcat -d -t 1000": "logcat", "screencap -p": "screencap",
            "wm size": "wm_size", "wm density": "wm_density", "settings get global airplane_mode_on": "settings_get",
            "id": "id", "uname -a": "uname",
        }
        for command, rule in cases.items():
            result = CommandPolicy.evaluate_shell(" " + command.replace(" ", "  ") + " ")
            self.assertEqual((result.decision, result.rule_id), (Decision.READ_ONLY, "read." + rule))
            self.assertEqual(result.arguments, tuple(command.split()))

    def test_hard_denials_and_hidden_writes(self):
        for command in ("rm -rf /", "dd", "reboot bootloader", "reboot recovery", "recovery --wipe_data",
                        "pm clear com.example", "pm uninstall --user 0 com.android.systemui", "su -c id",
                        "mount -o rw", "setprop service.adb.tcp.port 5555", "wipe data"):
            self.assertEqual(CommandPolicy.evaluate(command, False, True).rule_id, "deny.dangerous")
        for command in ("sh -c id", "cmd package clear x", "getprop -Z", "wm size reset",
                        "logcat -d -c", "logcat -d -t 1001", "logcat -d -f /sdcard/x",
                        "screencap -p /sdcard/x", "dumpsys deviceidle force-idle", "dumpsys battery set level 20",
                        "settings put global adb_enabled 1", "id root", "/system/bin/rm -rf /"):
            self.assertEqual(CommandPolicy.evaluate(command, False, True).rule_id, "deny.unknown")

    def test_injection_and_controls(self):
        for sep in (";", "&&", "||", "|", "\x60id\x60", "$(id)", "\n", "\r", "\r\n", "\t", "\0", "\x7f",
                    "\u2028", "\u00a0", "\u200b", ">", "<", ">>", "\\", "'", '"', "#", "*", "?", "&"):
            for cmd in ("id" + sep + "uname", "push file /sdcard/x" + sep + "file"):
                self.assertEqual(CommandPolicy.evaluate(cmd, False, True).rule_id, "deny.syntax")
        for cmd in ("", "   ", "x" * 4097):
            self.assertEqual(CommandPolicy.evaluate(cmd).rule_id, "deny.syntax")

    def test_confirmation_and_mode_are_independent(self):
        for command in ("install ./demo.apk", "push file /sdcard//file", "pull /sdcard/file out/./file"):
            self.assertEqual(CommandPolicy.evaluate_shell(command).rule_id, "deny.shell")
            blocked = CommandPolicy.evaluate(command, True, True)
            self.assertEqual(blocked.rule_id, "deny.read_only")
            self.assertFalse(blocked.requires_confirmation)
            pending = CommandPolicy.evaluate(command, False, False)
            self.assertTrue(pending.requires_confirmation)
            self.assertEqual(pending.arguments, ())
            result = CommandPolicy.evaluate(command, False, True)
            self.assertEqual(result.decision, Decision.CONTROLLED_WRITE)
            self.assertNotIn("//", " ".join(result.arguments))
            self.assertNotIn("./", " ".join(result.arguments))
        self.assertEqual(CommandPolicy.evaluate("install demo.apk", False, 1).decision, Decision.DENIED)

    def test_secure_paths(self):
        for bad in ("", "../x", "a/../x", "a..b", ".", "a/", "x/.", "-x", "a b", "a\\b", "a\0", "a\n",
                    "a\x7f", "%2e%2e/x", "%252e%252e/x", "x" * 256, "x/" * 513 + "a"):
            self.assertIsNone(normalize_path(bad))
            self.assertIsNone(normalize_path("/sdcard/" + bad, remote=True))
        for bad in ("/sdcard", "/system/bin/sh", "//sdcard/x", "/data/local/tmp2/x", "/sdcard2/x", "x"):
            self.assertIsNone(normalize_path(bad, remote=True))
        self.assertEqual(normalize_path("./a//b.PNG", suffix=".png"), "a/b.PNG")

    def test_audit_redaction(self):
        for marker in ("TOKEN", "Bearer", "X-API-Key", "api_key", "network_secret", "--password",
                       "-p", "PWD", "passwd", "https://example.invalid/?q", "\n", "\x1b", "accessToken"):
            sample = "priv" + "_demo_01"
            self.assertNotIn(sample, redact("ok " + marker + "=" + sample))
        self.assertEqual(redact("et_" + "x" * 43), "[REDACTED]")
        self.assertEqual(redact("x" * 513), "[REDACTED]")
        self.assertEqual(redact("read.battery"), "read.battery")
