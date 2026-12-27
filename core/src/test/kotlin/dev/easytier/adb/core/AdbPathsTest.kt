package dev.easytier.adb.core

import org.testng.Assert.assertEquals
import org.testng.Assert.assertNull
import org.testng.annotations.Test

class AdbPathsTest {
    @Test
    fun normalizesOnlyBenignSeparators() {
        assertEquals(AdbPaths.local("./input//file-1.apk"), "input/file-1.apk")
        assertEquals(AdbPaths.remote("/sdcard/./a//b"), "/sdcard/a/b")
        assertEquals(AdbPaths.remote("/storage/emulated/0/file"), "/storage/emulated/0/file")
        assertEquals(AdbPaths.remote("/data/local/tmp/a"), "/data/local/tmp/a")
        assertEquals(AdbPaths.screenshot("./shots//screen.PNG"), "shots/screen.PNG")
        assertEquals(AdbPaths.local("a".repeat(255)), "a".repeat(255))
    }

    @Test
    fun unsafeComponentsFailBeforeNormalization() {
        for (path in listOf(
            "", ".", "..", "../x", "a/../b", "a/..", "a/.", "a/", "a..b", "C:\\tmp\\file", "a\\..\\x",
            "%2e%2e/file", "%252e%252e%252f", "a\u0000b", "x\nb", "x\rb", "x\tb", "x\u007fb",
            "a\u2028b", "a\u2215b", "-flag", "a;id", "a b", "a".repeat(256), "a/".repeat(512) + "x"
        )) {
            assertNull(AdbPaths.local(path))
            assertNull(AdbPaths.remote("/sdcard/$path"))
        }
    }

    @Test
    fun hostAndDeviceRootsAreDistinct() {
        for (path in listOf("/", "/tmp/sample", "//server/file", "/sdcard/screen.png")) {
            assertNull(AdbPaths.local(path))
        }
        for (path in listOf(
            "sdcard/x", "/sdcard", "/sdcard/", "//sdcard/file", "/sdcard2/x", "/storage/emulated/01/x",
            "/data/local/tmp2/x", "/proc/self/fd/1", "/system/bin/sh"
        )) assertNull(AdbPaths.remote(path))
        for (path in listOf("../a.png", "/a.png", "a.png.exe", "a", "a.png\u0000", ".png", "a\\b.png")) {
            assertNull(AdbPaths.screenshot(path))
        }
    }
}
