package dev.easytier.adb.core

import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.util.Base64

// 32 random bytes encode to 43 URL-safe characters without padding.
internal const val TOKEN_PREFIX = "et_"
internal const val TOKEN_BODY_LENGTH = 43

/** Audit metadata. The 48-bit identifier is for correlation only. */
@ConsistentCopyVisibility
data class TokenRecord internal constructor(val tokenId: String, val issuedAt: Instant, val expiresAt: Instant)

class IssuedToken internal constructor(val value: String, val record: TokenRecord) {
    override fun toString(): String = "IssuedToken($record)"
}

class TokenVerification internal constructor(val tokenId: String?) {
    val valid: Boolean get() = tokenId != null

    override fun toString(): String = "TokenVerification(valid=$valid, id=$tokenId)"
}

/** Process-local, bounded session store. Only the caller receives the original bearer value. */
class AccessTokenManager(
    private val clock: Clock = Clock.systemUTC(),
    private val ttl: Duration = Duration.ofMinutes(5)
) {
    private class Session(val digest: ByteArray, val record: TokenRecord)

    private val random = SecureRandom()
    private val sessions = mutableListOf<Session>()

    init {
        require(!ttl.isNegative && !ttl.isZero && ttl <= Duration.ofHours(1)) {
            "Token TTL must be positive and at most one hour"
        }
    }

    @Synchronized
    fun issue(): IssuedToken {
        val now = clock.instant()
        purge(now)
        check(sessions.size < 128) { "Too many active tokens" }
        val bytes = ByteArray(32)
        random.nextBytes(bytes)
        val value = TOKEN_PREFIX + Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
        bytes.fill(0)
        val digest = digest(value)
        val id = digest.take(6).joinToString("") { (it.toInt() and 255).toString(16).padStart(2, '0') }
        val record = TokenRecord(id, now, now.plus(ttl))
        sessions.add(Session(digest, record))
        return IssuedToken(value, record)
    }

    @Synchronized
    fun verify(value: String): TokenVerification = TokenVerification(find(value)?.record?.tokenId)

    /** Revocation, like verification, requires the full value and never matches on a short ID. */
    @Synchronized
    fun revoke(value: String): Boolean {
        val session = find(value) ?: return false
        return sessions.remove(session)
    }

    @Synchronized
    fun revokeAll() {
        sessions.clear()
    }

    @Synchronized
    fun cleanupExpired(): Int = purge(clock.instant())

    private fun purge(now: Instant): Int {
        val before = sessions.size
        sessions.removeAll { now < it.record.issuedAt || now >= it.record.expiresAt }
        return before - sessions.size
    }

    private fun find(value: String): Session? {
        purge(clock.instant())
        if (value.length != TOKEN_PREFIX.length + TOKEN_BODY_LENGTH) return null
        val candidate = digest(value)
        var match: Session? = null
        // Always compare every live, fixed-size SHA-256 digest, including after a match.
        for (session in sessions) {
            if (MessageDigest.isEqual(session.digest, candidate)) match = session
        }
        return match
    }

    private fun digest(value: String): ByteArray =
        MessageDigest.getInstance("SHA-256").digest(value.toByteArray(Charsets.UTF_8))
}
