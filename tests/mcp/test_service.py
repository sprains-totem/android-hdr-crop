import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mcp.easytier_adb_mcp.executor import AdbExecutor, MockExecutor, ToolError
from mcp.easytier_adb_mcp.service import Service, Settings
from mcp.easytier_adb_mcp.tools import InvalidParams

IP = "10.144.144.7"
SERIAL = IP + ":5555"


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.adb = MockExecutor()
        self.service = Service(self.adb)

    def connect(self):
        return self.service.call("adb_connect", {"ip": IP})

    def test_health_available_and_offline(self):
        health = self.service.call("health_check", {})
        self.assertTrue(health["readonly"] and health["adb_available"] and health["mock"])
        self.assertEqual(health["cidrs"], ["10.144.144.0/24"])
        self.adb.available = False
        self.assertFalse(self.service.call("health_check", {})["adb_available"])

    def test_invalid_configuration(self):
        for config in ({"readonly": "false"}, {"cidrs": []}, {"max_output_bytes": True},
                       {"max_file_bytes": 0}, {"input_root": ""}, {"cidrs": ["0.0.0.0/0"]}):
            with self.assertRaises(ValueError):
                Settings(**config)

    def test_device_selection_and_disconnect(self):
        self.adb.devices.update({"usb": "device", "192.0.2.1:5555": "device", IP + ":80": "device"})
        self.assertFalse(self.service.call("easytier_status", {})["adb_connected"])
        self.assertEqual(self.connect()["target"], SERIAL)
        self.assertEqual(self.service.call("adb_devices", {})["devices"], {SERIAL: "device"})
        status = self.service.call("easytier_status", {})
        self.assertTrue(status["adb_connected"])
        self.assertFalse(status["tunnel_verified"])
        with self.assertRaises(ToolError):
            self.service.call("adb_connect", {"ip": "10.144.144.8"})
        self.service.call("adb_disconnect", {})
        self.service.call("adb_disconnect", {})
        self.assertIsNone(self.service.target)
        self.assertIn(("disconnect", SERIAL), self.adb.calls)
        self.assertIn("usb", self.adb.devices)

    def test_connect_rejects_invalid_and_out_of_range_targets_before_execution(self):
        for ip in ("0.0.0.0", "10.144.144.0", "10.144.144.255", "10.144.145.1", "192.0.2.1", "127.0.0.1"):
            with self.assertRaisesRegex(ToolError, "deny.cidr"):
                self.service.call("adb_connect", {"ip": ip})
        for port in (True, 80, 1023, 65536, "5555", 5555.0):
            with self.assertRaises(InvalidParams):
                self.service.call("adb_connect", {"ip": IP, "port": port})
        self.assertFalse(self.adb.calls)
        self.assertEqual(self.service.call("adb_connect", {"ip": IP, "port": 65535})["target"], IP + ":65535")

    def test_checked_again_before_each_device_command(self):
        with self.assertRaisesRegex(ToolError, "not_connected"):
            self.service.call("adb_shell", {"command": "id"})
        self.connect()
        self.adb.devices[SERIAL] = "offline"
        self.adb.devices["10.144.144.8:5555"] = "device"
        with self.assertRaisesRegex(ToolError, "not_connected"):
            self.service.call("adb_shell", {"command": "id"})
        self.assertFalse(any(row[0] == "-s" for row in self.adb.calls))

    def test_connect_does_not_trust_success_exit_status(self):
        self.adb.outputs["connect", SERIAL] = b"failed"
        with self.assertRaisesRegex(ToolError, "not_connected"):
            self.connect()
        self.assertFalse(self.service.call("easytier_status", {})["adb_connected"])

    def test_shell_uses_normalized_argv_only(self):
        self.connect()
        self.service.call("adb_shell", {"command": "  pm   list packages "})
        self.assertEqual(self.adb.calls[-1], ("-s", SERIAL, "shell", "pm", "list", "packages"))
        count = len(self.adb.calls)
        for command in ("id;uname", "install x.apk", "dd", "rm -rf /", "wm density 300"):
            with self.assertRaises(ToolError):
                self.service.call("adb_shell", {"command": command, "confirmed": True})
        self.assertEqual(count, len(self.adb.calls))

    def test_output_limit_multibyte_and_redaction(self):
        self.service = Service(self.adb, Settings(max_output_bytes=14))
        self.connect()
        self.adb.outputs["shell", "id"] = "界".encode() * 10
        result = self.service.call("adb_shell", {"command": "id"})
        self.assertTrue(result["truncated"])
        self.assertEqual(result["output"], "界" * 4)
        sample = "priv" + "_demo_01"
        pw_k = "pass" + "word"
        self.adb.outputs["shell", "id"] = ("ok\n" + pw_k + "=" + sample).encode()
        self.assertNotIn(sample[:2], self.service.call("adb_shell", {"command": "id"})["output"])
        self.adb.outputs["shell", "getprop", "api_key"] = sample.encode()
        self.assertEqual(self.service.call("adb_shell", {"command": "getprop api_key"})["output"], "[REDACTED]")


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / "input"
        self.out = self.base / "output"
        self.source.mkdir()
        self.out.mkdir()
        self.enterContextCompat(patch("tempfile.tempdir", tmp.name))
        self.adb = MockExecutor()
        self.approvals = []
        self.config = dict(readonly=False, input_root=str(self.source), output_root=str(self.out), max_file_bytes=128)
        self.service = Service(self.adb, Settings(**self.config), self.approve)
        self.service.call("adb_connect", {"ip": IP})

    def enterContextCompat(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def approve(self, serial, argv):
        self.approvals.append((serial, argv))
        return True

    def transfer(self, verb, local="demo.apk", remote="/sdcard/file", confirmed=True):
        args = dict(confirmed=confirmed)
        if verb == "install":
            args.update(path=local)
            return self.service.call("adb_install_apk", args)
        args.update(local_path=local, remote_path=remote)
        return self.service.call("adb_" + verb, args)

    def shot(self, path="shots/screen.png"):
        return self.service.call("adb_screenshot", {"path": path})

    def test_screenshot_normalized_no_overwrite(self):
        result = self.shot("./shots//screen.png")
        self.assertEqual(result["path"], "shots/screen.png")
        file = self.out / result["path"]
        self.assertEqual(file.read_bytes(), self.adb.png)
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ToolError):
            self.shot()

    def test_screenshot_type_size_and_traversal(self):
        for bad in ("../x.png", "/tmp/x.png", "x.png.exe", ".png", "x\0.png", "x\n.png", "a\\b.png"):
            with self.assertRaisesRegex(ToolError, "deny.path"):
                self.shot(bad)
        for bad in (b"bad", self.adb.png * 3):
            self.adb.png = bad
            with self.assertRaises(ToolError):
                self.shot()
        self.assertFalse((self.out / "shots/screen.png").exists())

    def test_only_confirmed_and_trusted_operations_run(self):
        for verb in ("install", "push", "pull"):
            with self.assertRaisesRegex(ToolError, "deny.confirmation"):
                self.transfer(verb, confirmed=False)
        self.assertFalse(self.approvals)
        self.service.approve = None
        with self.assertRaisesRegex(ToolError, "deny.confirmation"):
            self.transfer("install")
        self.service.approve = lambda *_: False
        with self.assertRaisesRegex(ToolError, "deny.confirmation"):
            self.transfer("push")
        self.service = Service(self.adb, Settings(), self.approve)
        for verb in ("install", "push", "pull"):
            with self.assertRaisesRegex(ToolError, "deny.read_only"):
                self.transfer(verb)
        self.assertFalse(self.approvals)

    def test_install_and_snapshot_cleanup(self):
        (self.source / "demo.apk").write_bytes(b"test")
        result = self.transfer("install", "./demo.apk")
        self.assertEqual(result["rule_id"], "write.install")
        self.assertEqual(self.approvals, [(SERIAL, ("install", "demo.apk"))])
        self.assertEqual(self.adb.calls[-1][:3], ("-s", SERIAL, "install"))
        self.assertFalse(Path(self.adb.calls[-1][-1]).exists())

    def test_push_pull_roundtrip_and_exclusive_creation(self):
        payload = bytes(range(128))
        (self.source / "demo.apk").write_bytes(payload)
        self.assertEqual(self.transfer("push")["bytes"], 128)
        self.assertEqual(self.adb.files["/sdcard/file"], payload)
        self.assertEqual(self.transfer("pull", "logs/result")["bytes"], 128)
        self.assertEqual((self.out / "logs/result").read_bytes(), payload)
        for verb, local in (("push", "demo.apk"), ("pull", "logs/result")):
            with self.assertRaises(ToolError):
                self.transfer(verb, local)

    def test_all_transfer_paths_fail_closed(self):
        for verb in ("install", "push", "pull"):
            for path in ("../x.apk", "/tmp/x.apk", "a\0.apk", "a\r.apk", "--option.apk", "x\\y.apk"):
                with self.assertRaisesRegex(ToolError, "deny.path"):
                    self.transfer(verb, path)
        for verb in ("push", "pull"):
            for remote in ("/sdcard/../x", "/system/file", "/sdcard/x\0", "/sdcard/x\ny"):
                with self.assertRaisesRegex(ToolError, "deny.path"):
                    self.transfer(verb, remote=remote)
        with self.assertRaisesRegex(ToolError, "deny.path"):
            self.transfer("install", "file.zip")
        self.assertFalse(self.approvals)

    def test_symlink_escape_for_each_operation(self):
        outside = self.base / "elsewhere"
        outside.mkdir()
        (outside / "file.apk").write_bytes(b"test")
        (self.source / "link").symlink_to(outside)
        (self.source / "file.apk").symlink_to(outside / "file.apk")
        (self.out / "link").symlink_to(outside)
        (self.out / "shot.png").symlink_to(outside / "new.png")
        self.adb.files["/sdcard/file"] = b"test"
        for path in ("link/file.apk", "file.apk"):
            for operation in ("install", "push"):
                with self.assertRaises(ToolError):
                    self.transfer(operation, path)
        for path in ("shot.png", "link/new.png"):
            with self.assertRaises(ToolError):
                self.shot(path)
            with self.assertRaises(ToolError):
                self.transfer("pull", path)
        self.assertFalse((outside / "new.png").exists())

    def test_input_and_remote_limits(self):
        (self.source / "demo.apk").write_bytes(b"x" * 129)
        self.adb.files["/sdcard/file"] = b"x" * 129
        for verb in ("pull", "push", "install"):
            with self.assertRaisesRegex(ToolError, "file.too_large"):
                self.transfer(verb)
        self.assertFalse(any("cat" in call for call in self.adb.calls))

    def test_remote_realpath_special_files_and_size_change(self):
        key = ("shell", "realpath", "/sdcard/file")
        self.adb.outputs[key] = b"/system/file\n"
        with self.assertRaisesRegex(ToolError, "remote.escape"):
            self.transfer("pull")
        self.adb.outputs[key] = b"/storage/emulated/0/file\n"
        metadata = ("shell", "stat", "-c", "%f:%s", "/sdcard/file")
        self.adb.outputs[metadata] = b"41ed:0"
        with self.assertRaisesRegex(ToolError, "not_regular"):
            self.transfer("pull")
        self.adb.outputs[metadata] = b"81a4:2"
        for data in (b"x", b"xxx"):
            self.adb.files["/sdcard/file"] = data
            with self.assertRaises(ToolError):
                self.transfer("pull")
        self.assertFalse((self.out / "demo.apk").exists())


class ExecutorTests(unittest.TestCase):
    @patch("mcp.easytier_adb_mcp.executor.subprocess.Popen")
    def test_subprocess_bounded_output_and_no_shell(self, popen):
        proc = popen.return_value.__enter__.return_value
        proc.stdout = io.BytesIO(b"abcdef")
        proc.wait.return_value = 0
        self.assertEqual(AdbExecutor().run(("version",), limit=3), b"abcd")
        self.assertEqual(popen.call_args.args[0], ["adb", "version"])
        self.assertIs(popen.call_args.kwargs["shell"], False)
        proc.kill.assert_called_once()

    @patch("mcp.easytier_adb_mcp.executor.subprocess.Popen", side_effect=FileNotFoundError)
    def test_absent_adb(self, _popen):
        self.assertFalse(Service(AdbExecutor()).call("health_check", {})["adb_available"])
