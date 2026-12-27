package dev.easytier.adb.core

import java.util.Collections

enum class Decision { READ_ONLY, CONTROLLED_WRITE, DENIED }

class CommandResult internal constructor(
    val decision: Decision,
    val ruleId: String,
    val reason: String,
    val summary: String,
    val requiresConfirmation: Boolean = false,
    arguments: List<String> = emptyList()
) {
    /** Approved, normalized argv, including the verb. Sensitive, never log this list. */
    val arguments: List<String> = Collections.unmodifiableList(arguments.toList())
    val allowed: Boolean get() = decision != Decision.DENIED

    override fun toString(): String = "$decision $ruleId $summary"
}

/** Strict argv grammar. No shell expansion, escaping, executable paths or implicit 'adb' prefix. */
object CommandPolicy {
    private val alphabet = Regex("[a-zA-Z0-9_./ -]+")
    private val spaces = Regex(" +")
    private val key = Regex("[A-Za-z0-9_][A-Za-z0-9_.-]{0,126}")
    private val packageOrPid = Regex("[a-zA-Z][a-zA-Z0-9_.]{0,126}|[1-9][0-9]{0,6}")
    private val lineCount = Regex("[1-9][0-9]{0,2}|1000")
    private val dangerous = setOf(
        "rm", "dd", "reboot", "recovery", "wipe", "factory_reset", "su", "mount", "umount", "setprop"
    )
    private val dangerousPm = setOf("clear", "uninstall")
    private val settingsNamespaces = setOf("system", "secure", "global")
    private val transfers = setOf("install", "push", "pull")

    /** For adb_shell. File operations can never enter the Android shell through this API. */
    fun evaluateShell(command: String): CommandResult = inspect(command, true, false, shellOnly = true)

    /** Use the decision to dispatch reads to shell and transfers to dedicated ADB subcommands. */
    fun evaluate(
        command: String,
        readOnlyMode: Boolean = true,
        confirmed: Boolean = false
    ): CommandResult = inspect(command, readOnlyMode, confirmed, shellOnly = false)

    /** Dedicated tools supply the fixed verb and separate paths without joining untrusted fields. */
    fun evaluateTransfer(
        arguments: List<String>,
        readOnlyMode: Boolean = true,
        confirmed: Boolean = false
    ): CommandResult {
        if (arguments.firstOrNull() !in transfers) return deny("deny.unknown", "Unknown file operation")
        val normalized = normalizeTransfer(arguments)
            ?: return deny("deny.path", "Invalid file arguments")
        val verb = normalized.first()
        if (readOnlyMode) return deny("deny.read_only", "Read-only mode blocks file operations", verb)
        if (!confirmed) {
            return CommandResult(
                Decision.DENIED, "deny.confirmation", "Explicit confirmation required", verb,
                requiresConfirmation = true
            )
        }
        return CommandResult(
            Decision.CONTROLLED_WRITE, "write.$verb", "Confirmed file operation", verb,
            arguments = normalized
        )
    }

    private fun inspect(
        command: String,
        readOnlyMode: Boolean,
        confirmed: Boolean,
        shellOnly: Boolean
    ): CommandResult {
        if (command.length !in 1..4096 || !alphabet.matches(command) || command.isBlank()) {
            return deny("deny.syntax", "Invalid length, whitespace or shell characters")
        }
        val args = command.trim(' ').split(spaces)
        val verb = args.first()
        val subcommand = args.getOrNull(1)
        if (verb in dangerous || (verb == "pm" && subcommand in dangerousPm)) {
            return deny("deny.dangerous", "Blocked system operation")
        }
        if (verb in transfers) {
            if (shellOnly) return deny("deny.shell", "File operations require a dedicated ADB tool")
            return evaluateTransfer(args, readOnlyMode, confirmed)
        }
        val rule = readRule(args) ?: return deny("deny.unknown", "Command or arguments outside allowlist")
        return CommandResult(Decision.READ_ONLY, "read.$rule", "Allowed diagnostic", rule, arguments = args)
    }

    private fun deny(id: String, reason: String, summary: String = "[blocked]") =
        CommandResult(Decision.DENIED, id, reason, summary)

    // Match the complete invocation. For example, logcat -d -c and dumpsys battery set mutate state.
    private fun readRule(args: List<String>): String? {
        val tail = args.drop(1)
        return when (args.first()) {
            "getprop" -> if (tail.isEmpty() || (tail.size == 1 && key.matches(tail[0]))) "getprop" else null
            "pm" -> when (tail.joinToString(" ")) {
                "list", "list packages", "list packages -3", "list packages -s", "list packages -f",
                "list features", "list libraries", "list users", "list permissions" -> "pm_list"
                else -> null
            }
            "dumpsys" -> when {
                tail == listOf("battery") -> "battery"
                tail == listOf("deviceidle") -> "deviceidle"
                tail == listOf("meminfo") -> "meminfo"
                tail.size == 2 && tail[0] == "meminfo" && packageOrPid.matches(tail[1]) -> "meminfo"
                else -> null
            }
            "logcat" -> when {
                tail == listOf("-d") -> "logcat"
                tail.size == 3 && tail[0] == "-d" && tail[1] == "-t" && lineCount.matches(tail[2]) -> "logcat"
                else -> null
            }
            "screencap" -> if (tail.isEmpty() || tail == listOf("-p")) "screencap" else null
            "wm" -> when (tail) {
                listOf("size") -> "wm_size"
                listOf("density") -> "wm_density"
                else -> null
            }
            "settings" -> if (tail.size == 3 && tail[0] == "get" &&
                tail[1] in settingsNamespaces && key.matches(tail[2])
            ) "settings_get" else null
            "id" -> if (tail.isEmpty()) "id" else null
            "uname" -> if (tail.isEmpty() || tail == listOf("-a")) "uname" else null
            else -> null
        }
    }

    private fun normalizeTransfer(args: List<String>): List<String>? {
        val verb = args.first()
        if (verb == "install") {
            if (args.size != 2) return null
            val apk = AdbPaths.local(args[1]) ?: return null
            if (!apk.endsWith(".apk", ignoreCase = true)) return null
            return listOf(verb, apk)
        }
        if (args.size != 3) return null
        return when (verb) {
            "push" -> listOf(verb, AdbPaths.local(args[1]) ?: return null, AdbPaths.remote(args[2]) ?: return null)
            "pull" -> listOf(verb, AdbPaths.remote(args[1]) ?: return null, AdbPaths.local(args[2]) ?: return null)
            else -> null
        }
    }
}
