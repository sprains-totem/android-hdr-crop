package dev.easytier.adb.core

import java.security.MessageDigest
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.util.Base64
import org.testng.Assert.assertEquals
import org.testng.Assert.assertFalse
import org.testng.Assert.assertNull
import org.testng.Assert.assertTrue
import org.testng.annotations.Test

class AccessTokenManagerTest {
    private class TestClock(var time: Instant = Instant.EPOCH, private val zone: ZoneId = ZoneOffset.UTC) : Clock() {
        override fun getZone(): ZoneId = zone
        override fun withZone(zone: ZoneId): Clock = TestClock(time, zone)
        override fun instant(): Instant = time
    }

    @Test
    fun tokenHas32RandomBytesAndOnlyDigestIdInRecords() {
        val manager = AccessTokenManager(TestClock())
        val issued = manager.issue()
        val raw = issued.value
        assertTrue(raw.matches(Regex("et_[A-Za-z0-9_-]{43}")))
        assertEquals(Base64.getUrlDecoder().decode(raw.removePrefix("et_")).size, 32)
        assertFalse(raw == manager.issue().value)
        val digest = MessageDigest.getInstance("SHA-256").digest(raw.toByteArray())
        val expected = digest.joinToString("") { "%02x".format(it) }.take(12)
        assertEquals(issued.record.tokenId, expected)
        assertEquals(issued.record.issuedAt, Instant.EPOCH)
        assertEquals(issued.record.expiresAt, Instant.EPOCH.plusSeconds(300))
        val result = manager.verify(raw)
        assertTrue(result.valid)
        assertEquals(result.tokenId, expected)
        assertFalse(raw in "$issued $result " + issued.record)
    }

    @Test
    fun firstMiddleAndLastByteMismatchesAndIdsFail() {
        val manager = AccessTokenManager()
        val issued = manager.issue()
        val raw = issued.value
        for (i in listOf(0, 3, raw.length / 2, raw.lastIndex)) {
            val different = if (raw[i] == 'A') "B" else "A"
            val changed = raw.replaceRange(i, i + 1, different)
            assertFalse(manager.verify(changed).valid)
            assertFalse(manager.revoke(changed))
        }
        for (value in listOf("", raw.dropLast(1), raw + " ", issued.record.tokenId, "x".repeat(5000))) {
            assertNull(manager.verify(value).tokenId)
            assertFalse(manager.revoke(value))
        }
        assertTrue(manager.verify(raw).valid)
    }

    @Test
    fun exactExpiryIsInvalidAndVerificationPurges() {
        val clock = TestClock()
        val manager = AccessTokenManager(clock, Duration.ofSeconds(2))
        val issued = manager.issue()
        clock.time = issued.record.expiresAt.minusNanos(1)
        assertTrue(manager.verify(issued.value).valid)
        clock.time = issued.record.expiresAt
        assertFalse(manager.verify(issued.value).valid)
        assertEquals(manager.cleanupExpired(), 0)
        clock.time = Instant.EPOCH
        assertFalse(manager.verify(issued.value).valid)
    }

    @Test
    fun cleanupAndRevocationAreIsolatedAndIdempotent() {
        val clock = TestClock()
        val manager = AccessTokenManager(clock, Duration.ofSeconds(2))
        val first = manager.issue()
        clock.time = Instant.EPOCH.plusSeconds(1)
        val second = manager.issue()
        val third = manager.issue()
        clock.time = first.record.expiresAt
        assertEquals(manager.cleanupExpired(), 1)
        assertEquals(manager.cleanupExpired(), 0)
        assertFalse(manager.revoke(first.value))
        assertTrue(manager.revoke(second.value))
        assertFalse(manager.revoke(second.value))
        assertFalse(manager.verify(second.value).valid)
        assertTrue(manager.verify(third.value).valid)
        manager.revokeAll()
        assertFalse(manager.verify(third.value).valid)
    }

    @Test
    fun clockBeforeIssuanceInvalidatesSession() {
        val clock = TestClock()
        val manager = AccessTokenManager(clock)
        val token = manager.issue()
        clock.time = clock.time.minusSeconds(1)
        assertFalse(manager.verify(token.value).valid)
        clock.time = Instant.EPOCH
        assertFalse(manager.verify(token.value).valid)
    }

    @Test
    fun finiteLifetimeAndBoundedLiveSet() {
        for (ttl in listOf(Duration.ZERO, Duration.ofSeconds(-1), Duration.ofHours(1).plusNanos(1))) {
            assertTrue(runCatching { AccessTokenManager(ttl = ttl) }.exceptionOrNull() is IllegalArgumentException)
        }
        val clock = TestClock()
        val manager = AccessTokenManager(clock, Duration.ofHours(1))
        repeat(128) { manager.issue() }
        assertTrue(runCatching { manager.issue() }.exceptionOrNull() is IllegalStateException)
        clock.time = clock.time.plusSeconds(3600)
        assertTrue(manager.verify(manager.issue().value).valid)
        assertEquals(manager.cleanupExpired(), 0)
    }
}
