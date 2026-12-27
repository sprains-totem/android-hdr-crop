package dev.easytier.adb.core

/**
 * Lexical checks only. The executor must open local files beneath a trusted directory
 * without following symlinks and enforce size and destination limits at I/O time.
 */
object AdbPaths {
    private val segment = Regex("[A-Za-z0-9_][A-Za-z0-9._-]{0,254}")
    private val remoteRoots = listOf("/sdcard/", "/storage/emulated/0/", "/data/local/tmp/")

    /** Host paths are relative to the operation's input or output directory. */
    fun local(path: String): String? = normalize(path, absolute = false)

    fun screenshot(path: String): String? = local(path)?.takeIf { it.endsWith(".png", ignoreCase = true) }

    fun remote(path: String): String? {
        val normalized = normalize(path, absolute = true) ?: return null
        return normalized.takeIf { remoteRoots.any { root -> normalized.startsWith(root) } }
    }

    private fun normalize(path: String, absolute: Boolean): String? {
        if (path.length !in 1..1024 || path.startsWith('/') != absolute) return null
        if (path.startsWith("//") || path.endsWith('/') || path.endsWith("/.") || ".." in path) return null
        val parts = path.split('/').filter { it.isNotEmpty() && it != "." }
        if (parts.isEmpty() || parts.any { !segment.matches(it) }) return null
        return parts.joinToString("/", prefix = if (absolute) "/" else "")
    }
}
