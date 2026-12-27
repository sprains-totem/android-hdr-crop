package dev.easytier.adb.core

import org.testng.Assert.assertEquals
import org.testng.Assert.assertFalse
import org.testng.Assert.assertTrue
import org.testng.annotations.Test

class CommandPolicyTest {
    private fun assertDenied(command: String, rule: String? = null) {
        val result = CommandPolicy.evaluate(command, readOnlyMode = false, confirmed = true)
        assertFalse(result.allowed, command)
        assertEquals(result.decision, Decision.DENIED)
        assertFalse(result.requiresConfirmation)
        assertTrue(result.arguments.isEmpty())
        assertTrue(result.reason.isNotBlank())
        if (rule != null) assertEquals(result.ruleId, rule)
    }

    @Test
    fun diagnosticsAreReadOnlyWithExactRuleIds() {
        val commands = mapOf(
            "getprop" to "getprop", "getprop ro.product.model" to "getprop",
            "pm list" to "pm_list", "pm list packages" to "pm_list", "pm list packages -3" to "pm_list",
            "pm list features" to "pm_list", "pm list users" to "pm_list",
            "dumpsys battery" to "battery", "dumpsys deviceidle" to "deviceidle",
            "dumpsys meminfo" to "meminfo", "dumpsys meminfo com.example.app" to "meminfo",
            "dumpsys meminfo 123" to "meminfo", "logcat -d" to "logcat", "logcat -d -t 1000" to "logcat",
            "screencap" to "screencap", "screencap -p" to "screencap", "wm size" to "wm_size",
            "wm density" to "wm_density", "settings get global airplane_mode_on" to "settings_get",
            "settings get secure android_id" to "settings_get", "id" to "id", "uname" to "uname", "uname -a" to "uname"
        )
        for ((command, rule) in commands) {
            val result = CommandPolicy.evaluate(command)
            assertEquals(result.decision, Decision.READ_ONLY, command)
            assertEquals(result.ruleId, "read.$rule")
            assertTrue(result.allowed)
            assertFalse(result.requiresConfirmation)
            assertEquals(result.arguments.joinToString(" "), command)
            assertTrue(CommandPolicy.evaluateShell(command).allowed)
        }
        assertEquals(CommandPolicy.evaluateShell("  wm   size ").arguments, listOf("wm", "size"))
    }

    @Test
    fun hardDenialsWinEvenWhenConfirmed() {
        for (command in listOf(
            "rm -rf /", "rm /sdcard/file", "rm", "dd if", "dd", "reboot bootloader", "reboot recovery",
            "recovery --wipe_data", "wipe data", "factory_reset", "pm clear com.example.app",
            "pm uninstall --user 0 com.android.systemui", "su -c id", "mount -o rw", "umount /system",
            "setprop service.adb.tcp.port 5555", "setprop persist.sys.usb.config adb"
        )) assertDenied(command, "deny.dangerous")
        for (command in listOf(
            "dd if=/dev/zero of=/dev/block", "/system/bin/rm -rf /", "toybox rm /", "busybox dd",
            "sh -c id", "env id", "adb shell id", "pm   Uninstall com.example.app", "cmd package clear demo"
        )) assertDenied(command)
    }

    @Test
    fun noPrefixOrOptionSmuggling() {
        for (command in listOf(
            "id2", "getprop -Z", "getprop x y", "pm listing", "pm list packages --user 0",
            "dumpsys battery set level 20", "dumpsys battery reset", "dumpsys deviceidle force-idle",
            "dumpsys meminfo --dump", "logcat", "logcat -d -c", "logcat -d -f /sdcard/log",
            "logcat -d -t 1001", "logcat -d -t 0", "screencap -p /sdcard/s.png", "wm size reset",
            "wm density 300", "settings put global adb_enabled 1", "settings get global x extra",
            "settings get private x", "settings get system -h", "uname -a reboot", "id root", "cat /proc/version"
        )) assertDenied(command, "deny.unknown")
    }

    @Test
    fun shellMetacharactersAndHiddenSeparatorsAreNeverInterpreted() {
        for (separator in listOf(
            ";", "&&", "||", "|", "&", "\u0060id\u0060", "$(id)", "\u0024{PATH}", "\n", "\r", "\r\n",
            "\u0000", "\t", "\u007f", "\u2028", "\u00a0", "\u200b", ">", "<", ">>", "\\", "'", "\"", "#", "*", "?"
        )) {
            assertDenied("id" + separator + "uname", "deny.syntax")
            assertDenied("push file /sdcard/a" + separator + "file", "deny.syntax")
        }
        for (bad in listOf("", "   ", "\nid", "id\r", " ".repeat(4096) + "id")) assertDenied(bad, "deny.syntax")
    }

    @Test
    fun writesRequireBothWritableModeAndConfirmationAndNeverUseShell() {
        val commands = mapOf(
            "install ./apks//demo.apk" to listOf("install", "apks/demo.apk"),
            "push build/./file /data/local/tmp//file" to listOf("push", "build/file", "/data/local/tmp/file"),
            "pull /sdcard//dir/./file out//file" to listOf("pull", "/sdcard/dir/file", "out/file")
        )
        for ((command, expected) in commands) {
            assertEquals(CommandPolicy.evaluateShell(command).ruleId, "deny.shell")
            for (confirmed in listOf(false, true)) {
                val readOnly = CommandPolicy.evaluate(command, confirmed = confirmed)
                assertEquals(readOnly.decision, Decision.DENIED)
                assertEquals(readOnly.ruleId, "deny.read_only")
                assertFalse(readOnly.requiresConfirmation)
                assertTrue(readOnly.arguments.isEmpty())
            }
            val pending = CommandPolicy.evaluate(command, readOnlyMode = false)
            assertEquals(pending.decision, Decision.DENIED)
            assertEquals(pending.ruleId, "deny.confirmation")
            assertTrue(pending.requiresConfirmation)
            assertTrue(pending.arguments.isEmpty())
            val approved = CommandPolicy.evaluate(command, readOnlyMode = false, confirmed = true)
            assertEquals(approved.decision, Decision.CONTROLLED_WRITE)
            assertEquals(approved.ruleId, "write." + expected.first())
            assertTrue(approved.allowed)
            assertFalse(approved.requiresConfirmation)
            assertEquals(approved.arguments, expected)
        }
    }

    @Test
    fun transferToolsPreserveArgumentBoundariesAndRejectShellVerbs() {
        val args = mutableListOf("push", "artifacts/./example", "/sdcard//example")
        assertEquals(CommandPolicy.evaluateTransfer(args).ruleId, "deny.read_only")
        assertTrue(CommandPolicy.evaluateTransfer(args, readOnlyMode = false).requiresConfirmation)
        val approved = CommandPolicy.evaluateTransfer(args, readOnlyMode = false, confirmed = true)
        args.clear()
        assertEquals(approved.arguments, listOf("push", "artifacts/example", "/sdcard/example"))
        for (invalid in listOf(
            emptyList(), listOf("id"), listOf("install", " demo.apk"), listOf("push", "file /sdcard/x"),
            listOf("push", "file", "/sdcard/file "), listOf("pull", "/sdcard/a", "../out"),
            listOf("pull", "/sdcard/a", "out\n"), listOf("push", "file\u0000", "/sdcard/a")
        )) {
            val result = CommandPolicy.evaluateTransfer(invalid, readOnlyMode = false, confirmed = true)
            assertFalse(result.allowed)
            assertTrue(result.arguments.isEmpty())
        }
    }

    @Test
    fun invalidTransfersCannotBeConfirmed() {
        for (command in listOf(
            "install", "install -r demo.apk", "install demo.zip", "install ../demo.apk", "install /tmp/demo.apk",
            "install --option.apk", "push file", "push a b c", "push ../a /sdcard/a", "push a /sdcard/../etc/a",
            "push a /sdcard2/a", "pull /data/local/tmp/../../a b", "pull /sdcard/a ../b",
            "pull /sdcard/a /tmp/output", "pull /system/build.prop b", "pull /sdcard/a -p"
        )) {
            assertDenied(command, "deny.path")
            assertFalse(CommandPolicy.evaluate(command, readOnlyMode = false).requiresConfirmation)
        }
    }

    @Test
    fun resultsDoNotLogUserControlledArguments() {
        for (command in listOf("getprop private_marker", "install private_marker.apk", "id;private_marker")) {
            val result = CommandPolicy.evaluate(command, readOnlyMode = false, confirmed = true)
            assertFalse("private_marker" in "$result " + result.reason + result.summary)
        }
    }
}
