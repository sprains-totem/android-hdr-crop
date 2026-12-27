package dev.easytier.adb.app

import dev.easytier.adb.core.AuditAction
import dev.easytier.adb.core.AuditEvent
import java.time.Instant

class AuditStore(private val capacity: Int = 100) {
    init { require(capacity in 1..1000) }

    private val events = ArrayDeque<AuditEvent>(capacity)

    @Synchronized
    fun record(action: AuditAction, allowed: Boolean, detail: String) {
        // AuditEvent applies core.AuditRedactor in its constructor before anything is stored.
        val event = AuditEvent(Instant.now(), action, allowed, detail)
        if (events.size == capacity) events.removeFirst()
        events.addLast(event)
    }

    @Synchronized
    fun snapshot(): List<AuditEvent> = events.reversed()
}
