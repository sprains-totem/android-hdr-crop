package dev.easytier.adb.app

import dev.easytier.adb.core.AuditAction
import org.testng.Assert.*
import org.testng.annotations.Test

class AuditStoreTest {
    @Test fun redactsBeforeReturningAnySnapshot() {
        val store = AuditStore()
        listOf("pass" + "word", "to" + "ken", "Bearer ").forEach { marker ->
            val sample = "discard" + "ed"
            store.record(AuditAction.COMMAND, false, "deny $marker" + "=" + sample + "\r\nforged")
            val event = store.snapshot().first()
            assertTrue(event.detail.endsWith("[REDACTED]"))
            assertEquals(event.detail.removeSuffix("[REDACTED]").trimEnd(), "deny")
            for (text in listOf(event.detail, event.format())) {
                assertFalse(text.contains(sample))
                assertFalse(text.contains("forged"))
                assertFalse(text.contains('\r') || text.contains('\n'))
            }
        }
    }

    @Test fun standaloneLineBreakCannotForgeAnAllowedEvent() {
        val store = AuditStore()
        store.record(AuditAction.CONNECTION, false, "deny\nforged")
        val event = store.snapshot().single()
        assertFalse(event.allowed)
        assertEquals(event.detail, "deny[REDACTED]")
        assertFalse(event.format().contains("forged"))
    }

    @Test fun ringDropsOldestAndDoesNotMutateEarlierSnapshots() {
        val store = AuditStore(2)
        store.record(AuditAction.CONNECTION, true, "start")
        val snapshot = store.snapshot()
        store.record(AuditAction.COMMAND, false, "denied")
        store.record(AuditAction.CONNECTION, true, "stop")
        assertEquals(store.snapshot().map { it.detail }, listOf("stop", "denied"))
        assertEquals(snapshot.single().detail, "start")
    }
}
