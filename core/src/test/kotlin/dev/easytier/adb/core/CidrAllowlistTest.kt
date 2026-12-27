package dev.easytier.adb.core

import org.testng.Assert.assertEquals
import org.testng.Assert.assertFalse
import org.testng.Assert.assertTrue
import org.testng.annotations.Test

class CidrAllowlistTest {
    @Test
    fun defaultIsOneVirtualSubnet() {
        val list = CidrAllowlist()
        for (ip in listOf("10.144.144.1", "10.144.144.254")) {
            assertTrue(CidrAllowlist.isAllowedByDefault(ip))
            assertTrue(list.allows(ip))
        }
        for (ip in listOf("10.144.143.255", "10.144.145.1", "192.168.1.1", "0.0.0.0", "203.0.113.1")) {
            assertFalse(CidrAllowlist.isAllowedByDefault(ip))
        }
        for (ip in listOf("10.144.144.0", "10.144.144.255")) {
            assertTrue(ip in list)
            assertFalse(list.allows(ip))
        }
    }

    @Test
    fun onlyCanonicalAsciiDottedQuads() {
        val list = CidrAllowlist()
        for (ip in listOf(
            "", " ", "10", "10.144.144", "10.144.144.1.", "10.144..1", "10.144.144.1:5555",
            "10.144.144.01", "010.144.144.1", "10.144.144.+1", "10.144.144.-1",
            "10.144.144.256", "256.0.0.1", "0xa.144.144.1", "10.144.144.１",
            " 10.144.144.1", "10.144.144.1 ", "10.144.144.1\n", "10.144.144.1\u0000",
            "::ffff:10.144.144.1", "fe80::1", "10.144.144.1/32", "localhost", "1".repeat(4096)
        )) {
            assertFalse(CidrAllowlist.isValidIpv4(ip))
            assertFalse(ip in list)
            assertFalse(list.allows(ip))
        }
        assertTrue(CidrAllowlist.isValidIpv4("0.0.0.0"))
        assertTrue(CidrAllowlist.isValidIpv4("255.255.255.255"))
    }

    @Test
    fun invalidOrOverbroadRuleInvalidatesTheWholeConfiguration() {
        val invalid = listOf(
            "", "0.0.0.0/0", "10.0.0.0/0", "0.0.0.0/32", "127.0.0.0/8", "203.0.113.0/24",
            "10.0.0.0/7", "172.0.0.0/11", "192.168.0.0/15", "100.0.0.0/9",
            "172.32.0.0/16", "100.128.0.0/10", "10.0.0.1/24", "10.0.0.0",
            "10.0.0.0/", "10.0.0.0/08", "10.0.0.0/024", "10.0.0.0/+8", "10.0.0.0/-1",
            "10.0.0.0/33", "10.0.0.0/8/8", "10.0.0.0/8 ", "10.0.0.0/ 8", "10.0.0.0/８",
            "10.0.0.0/255.0.0.0", "010.0.0.0/8", "::ffff:10.0.0.0/8"
        )
        for (cidr in invalid) {
            val error = runCatching { CidrAllowlist(listOf(CidrAllowlist.DEFAULT_CIDR, cidr)) }.exceptionOrNull()
            assertTrue(error is IllegalArgumentException, cidr)
        }
        assertTrue(runCatching { CidrAllowlist(emptyList()) }.exceptionOrNull() is IllegalArgumentException)
    }

    @Test
    fun entirePrivateAndSharedBlocksAndTheirNeighbors() {
        val ranges = mutableListOf("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
        val list = CidrAllowlist(ranges)
        ranges.clear()
        for (i in 0..255) {
            assertEquals(list.allows("172.$i.1.1"), i in 16..31)
            assertEquals(list.allows("100.$i.1.1"), i in 64..127)
            assertEquals(list.allows("192.$i.1.1"), i == 168)
            assertEquals(list.allows("$i.1.1.1"), i == 10)
        }
    }

    @Test
    fun singleHostAndPointToPointMaskBoundaries() {
        val list = CidrAllowlist(listOf("192.168.1.255/32", "100.64.0.0/31", "10.0.0.128/25"))
        assertTrue(list.allows("192.168.1.255"))
        assertFalse(list.allows("192.168.1.254"))
        assertTrue(list.allows("100.64.0.0"))
        assertTrue(list.allows("100.64.0.1"))
        assertFalse(list.allows("100.64.0.2"))
        for (i in 0..255) assertEquals(list.allows("10.0.0.$i"), i in 129..254)
    }
}
