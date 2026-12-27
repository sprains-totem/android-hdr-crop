package dev.easytier.adb.core

import java.time.Instant

object AuditRedactor {
    private const val MASK = "[REDACTED]"
    private val sensitive = Regex(
        """$TOKEN_PREFIX[A-Za-z0-9_-]{$TOKEN_BODY_LENGTH}|bearer|authorization|""" +
            """(?:access|refresh|auth|id)?[-_ ]?token|api[-_ ]*key|(?:network[-_ ]?)?secret|pass|pwd|""" +
            """(?:^|\s)-p|\bkey\s*[:=]|://|[?&#]|[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]""",
        RegexOption.IGNORE_CASE
    )

    /**
     * Drop the entire tail at the first sensitive marker. Values may contain spaces, escaped
     * quotes, query delimiters or even forged log lines. Never parse them as trusted fields.
     */
    fun redact(text: String): String {
        // A token can straddle the size limit. Userinfo may precede '@' even without a URI scheme.
        if (text.length > 512 || '@' in text) return MASK
        val match = sensitive.find(text) ?: return text
        return text.substring(0, match.range.first) + MASK
    }
}

enum class AuditAction { CONNECTION, COMMAND, ISSUE, VERIFY, REVOKE }

/** Single-line event. Only the sanitized detail is retained. */
class AuditEvent(
    val at: Instant,
    val action: AuditAction,
    val allowed: Boolean,
    detail: String,
    val tokenId: String? = null
) {
    val detail: String = AuditRedactor.redact(detail)

    init {
        require(tokenId == null || tokenId.matches(Regex("[0-9a-f]{12}"))) { "Invalid audit ID" }
    }

    fun format(): String = "$at action=$action allowed=$allowed id=" + (tokenId ?: "-") + " detail=$detail"

    override fun toString(): String = format()
}
