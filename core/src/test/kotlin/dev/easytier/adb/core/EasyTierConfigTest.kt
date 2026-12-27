package dev.easytier.adb.core

import org.testng.Assert.assertEquals
import org.testng.Assert.assertFalse
import org.testng.Assert.assertTrue
import org.testng.annotations.Test

class EasyTierConfigTest {
    @Test
    fun validConfigUsesOneImmutableSourceOfTruth() {
        val peers = mutableListOf("udp://example.invalid:11010")
        val config = EasyTierConfig("Example_1.dev", "10.144.144.7", peers)
        peers.clear()
        assertEquals(config.peers.size, 1)
        assertEquals(config.adbPort, 5555)
        assertTrue(config.allowlist.allows(config.virtualIpv4))
        assertFalse(config.allowlist.allows("10.144.145.1"))
        for (port in listOf(1024, 65535)) {
            val custom = EasyTierConfig("A".repeat(64), "100.64.0.1", cidr = "100.64.0.0/10", adbPort = port)
            assertEquals(custom.adbPort, port)
        }
    }

    @Test
    fun rejectsBadNetworkNamesAddressesAndAdbPorts() {
        for (name in listOf("", " ", ".hidden", "a b", "a/b", "x\n", "a\"b", "A".repeat(65))) {
            expectInvalid { EasyTierConfig(name, "10.144.144.1") }
        }
        for (address in listOf(
            "10.144.145.1", "10.144.144.0", "10.144.144.255", "0.0.0.0", "10.144.144.01",
            "10.144.144.1/24", "203.0.113.1", "::1", "10.144.144.1\n"
        )) expectInvalid { EasyTierConfig("Example", address) }
        expectInvalid { EasyTierConfig("Example", "203.0.113.1", cidr = "203.0.113.0/24") }
        expectInvalid { EasyTierConfig("Example", "10.144.144.1", cidr = "0.0.0.0/0") }
        for (port in listOf(-1, 0, 1, 1023, 65536, Int.MAX_VALUE)) {
            expectInvalid { EasyTierConfig("Example", "10.144.144.1", adbPort = port) }
        }
    }

    @Test
    fun supportedSchemesRequireExplicitValidPeerPorts() {
        for (scheme in listOf("tcp", "udp", "wg", "ws", "wss", "quic")) {
            for (endpoint in listOf("example.invalid:1", "a-b.example.invalid:65535", "192.0.2.1:11010")) {
                assertTrue(EasyTierConfig.isValidPeerUri("$scheme://$endpoint"))
            }
        }
    }

    @Test
    fun rejectsAmbiguousHostsAndNonAuthorityComponents() {
        val invalid = listOf(
            "", "example.invalid:80", "http://example.invalid:80", "tcp://:1", "tcp:///example.invalid:80",
            "tcp://example.invalid", "tcp://example.invalid:0", "tcp://example.invalid:65536",
            "tcp://example.invalid:-1", "tcp://example.invalid:+1", "tcp://example.invalid:01",
            "tcp://example.invalid:80\n", " tcp://example.invalid:80", "tcp://example.invalid:80/path",
            "tcp://example.invalid:80?query", "tcp://example.invalid:80#frag", "tcp://[::1]:80",
            "tcp://user" + "@" + "example.invalid:1", "udp://a_b.invalid:1", "tcp://.invalid:1",
            "tcp://a..invalid:1", "tcp://a-.invalid:1", "tcp://" + "x".repeat(64) + ".invalid:1",
            "udp://999.1.1.1:1", "udp://010.1.1.1:1", "udp://0.0.0.0:1", "tcp://127.1:1",
            "tcp://2130706433:1", "tcp://0x7f000001:1"
        )
        for (uri in invalid) {
            assertFalse(EasyTierConfig.isValidPeerUri(uri), uri)
            expectInvalid { EasyTierConfig("Example", "10.144.144.1", listOf("tcp://example.invalid:1", uri)) }
        }
    }

    @Test
    fun exampleIsStaticAndContainsOnlyPlaceholders() {
        val template = EasyTierConfig.exampleToml()
        assertTrue("ipv4 = \"EXAMPLE_VIRTUAL_IPV4\"" in template)
        assertTrue("[network_identity]" in template)
        assertTrue("network_name = \"EXAMPLE_NETWORK_NAME\"" in template)
        assertTrue("network_secret = \"CHANGE_ME_SECRET\"" in template)
        assertTrue("[[peer]]" in template)
        assertTrue("uri = \"tcp://example.invalid:11010\"" in template)
        assertFalse(Regex("""\d+\.\d+\.\d+\.\d+""").containsMatchIn(template))
        assertFalse("private_key" in template)
    }

    private fun expectInvalid(block: () -> Unit) {
        assertTrue(runCatching(block).exceptionOrNull() is IllegalArgumentException)
    }
}
