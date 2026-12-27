package dev.easytier.adb.app

import org.testng.Assert.*
import org.testng.annotations.Test

class McpConfigExporterTest {
    @Test fun clipboardContainsOnlyValidatedConnectionFields() {
        val json = McpConfigExporter.connectionSnippet("10.144.144.2")
        assertEquals(json.replace(Regex("\\s+"), ""), """
            {"ip":"10.144.144.2","port":5555,"readonly":true,"token":"REPLACE_WITH_SHORT_LIVED_TOKEN"}
        """.trim())
        val changed = McpConfigExporter.connectionSnippet("10.144.144.2", 65535, false)
        assertTrue(changed.contains("\"port\": 65535"))
        assertTrue(changed.contains("\"readonly\": false"))
        assertThrows(IllegalArgumentException::class.java) {
            McpConfigExporter.connectionSnippet("192.168.0.2")
        }
        assertThrows(IllegalArgumentException::class.java) {
            McpConfigExporter.connectionSnippet("10.144.144.2", 1023)
        }
    }

    @Test fun onlyExportsConnectionArgumentsPolicyAndPlaceholder() {
        val json = McpConfigExporter.export("10.144.144.2")
        assertEquals(json.replace(Regex("\\s+"), ""), """
            {"adb_connect":{"ip":"10.144.144.2","port":5555},"config":{"cidrs":["10.144.144.0/24"],"readonly":true},"token":"REPLACE_WITH_SHORT_LIVED_TOKEN"}
        """.trim())
    }

    @Test fun permitsExplicitPrivateNetworkAndPortBounds() {
        for (port in listOf(1024, 65535)) {
            val json = McpConfigExporter.export("192.168.0.2", port, "192.168.0.0/24", false)
            assertTrue(json.contains("\"port\": $port"))
            assertTrue(json.contains("\"readonly\": false"))
        }
    }

    @Test fun rejectsMalformedAndUnapprovedInputs() {
        for (cidr in listOf("0.0.0.0/0", "10.144.144.1/24", "10.144.144.0/24\"", "10.0.0.0/24")) {
            assertThrows(IllegalArgumentException::class.java) {
                McpConfigExporter.export("10.144.144.2", cidr = cidr)
            }
        }
        for (ip in listOf("10.144.144.0", "10.144.144.255", "10.144.144.2\n", "192.168.0.2")) {
            assertThrows(IllegalArgumentException::class.java) { McpConfigExporter.export(ip) }
        }
        for (port in listOf(1023, 65536)) {
            assertThrows(IllegalArgumentException::class.java) { McpConfigExporter.export("10.144.144.2", port) }
        }
    }
}
