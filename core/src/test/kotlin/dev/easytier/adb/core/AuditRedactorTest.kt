package dev.easytier.adb.core

import java.time.Instant
import org.testng.Assert.assertEquals
import org.testng.Assert.assertFalse
import org.testng.Assert.assertTrue
import org.testng.annotations.Test

class AuditRedactorTest {
    @Test
    fun masksHeadersAssignmentsAndCliIncludingQuotedValues() {
        val marker = "PRIVATE_MARKER"
        for (input in listOf(
            "Token: $marker", "--token=$marker", "access_token=$marker", "refreshToken $marker",
            "bEaReR $marker", "Authorization: Bearer $marker", "X-API-Key: $marker",
            "api_key=$marker", "apiKey = $marker", "API Key: $marker", "network_secret = \"$marker\"",
            "--network-secret '$marker with spaces'", "--password example $marker", "-p $marker", "-p$marker",
            "PWD=$marker", "passwd = \"$marker\"", """{"password":"a\" b $marker"}""",
            "https://example.invalid/?api_key=$marker", "?k=$marker&mode=debug", "path?%74oken=$marker",
            "path#access_token=$marker", "query&key=$marker", "wss://example.invalid/#$marker"
        )) {
            val redacted = AuditRedactor.redact(input)
            assertFalse(marker in redacted)
            assertTrue("[REDACTED]" in redacted)
        }
    }

    @Test
    fun masksBareIssuedTokensAndOversizedInputWithoutLeakingAPrefix() {
        val issued = AccessTokenManager().issue()
        assertEquals(AuditRedactor.redact("received " + issued.value), "received [REDACTED]")
        assertEquals(AuditRedactor.redact("x".repeat(500) + issued.value), "[REDACTED]")
        assertEquals(AuditRedactor.redact("ordinary diagnostic"), "ordinary diagnostic")
    }

    @Test
    fun masksEntireDetailWhenUserInfoMayPrecedeTheMarker() {
        for (detail in listOf("peer account@host", "path /user:field@host/file", "peer https://user@host")) {
            assertEquals(AuditRedactor.redact(detail), "[REDACTED]")
            val event = AuditEvent(Instant.EPOCH, AuditAction.CONNECTION, false, detail)
            assertEquals(event.detail, "[REDACTED]")
            assertTrue(event.format().endsWith(" detail=[REDACTED]"))
        }
        assertEquals(AuditRedactor.redact("peer example.invalid"), "peer example.invalid")
    }

    @Test
    fun eventIsSingleLineAndRetainsOnlySanitizedDetails() {
        val issued = AccessTokenManager().issue()
        val event = AuditEvent(Instant.EPOCH, AuditAction.VERIFY, true, "accepted Bearer " + issued.value, issued.record.tokenId)
        assertEquals(event.format(), event.toString())
        assertTrue(issued.record.tokenId in event.format())
        assertFalse(issued.value in event.format())
        assertFalse(issued.value in event.detail)
        for (separator in listOf("\n", "\r", "\t", "\u0000", "\u001b", "\u2028", "\u202e")) {
            val forged = AuditEvent(Instant.EPOCH, AuditAction.COMMAND, false, "blocked" + separator + "forged")
            assertFalse("forged" in forged.format())
            assertFalse(separator in forged.format())
        }
        val error = runCatching {
            AuditEvent(Instant.EPOCH, AuditAction.ISSUE, true, "issued", issued.value)
        }.exceptionOrNull()
        assertTrue(error is IllegalArgumentException)
        assertFalse(issued.value in error.toString())
    }
}
