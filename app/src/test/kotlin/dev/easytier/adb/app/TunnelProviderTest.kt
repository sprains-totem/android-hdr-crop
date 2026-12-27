package dev.easytier.adb.app

import org.testng.Assert.*
import org.testng.annotations.Test

class TunnelProviderTest {
    @Test fun mockOnlyReportsAnAddressAndPeersWhileRunning() {
        val tunnel = MockTunnelProvider()
        assertFalse(tunnel.healthCheck())
        assertNull(tunnel.virtualIpv4())
        assertEquals(tunnel.start().state, LinkState.SIMULATED)
        assertEquals(tunnel.virtualIpv4(), "10.144.144.2")
        assertTrue(tunnel.healthCheck())
        assertTrue(tunnel.peers().single().latencyMs!! > 0)
        tunnel.stop()
        assertEquals(tunnel.status().state, LinkState.STOPPED)
        assertTrue(tunnel.peers().isEmpty())
        assertNull(tunnel.virtualIpv4())
    }

    @Test(expectedExceptions = [IllegalArgumentException::class])
    fun invalidDemoHostIsRejected() {
        MockTunnelProvider("10.144.144.255")
    }

    @Test fun missingEngineNeverLooksConnected() {
        val tunnel = EmbeddedTunnelProviderStub()
        assertEquals(tunnel.start().state, LinkState.NOT_BUNDLED)
        assertFalse(tunnel.healthCheck())
        assertNull(tunnel.virtualIpv4())
    }

    @Test fun externalRequiresOneUnambiguousVpnHostAndRechecksEveryTime() {
        var link: VpnLink? = null
        val tunnel = ExternalEasyTierProvider(VpnProbe { link })
        assertEquals(tunnel.start().state, LinkState.NO_VPN)
        link = VpnLink(1, "tun0", listOf("192.168.0.2"))
        assertEquals(tunnel.status().state, LinkState.INVALID_ADDRESS)
        link = VpnLink(1, "tun0", listOf("10.144.144.2", "10.144.144.3"))
        assertFalse(tunnel.healthCheck())
        link = VpnLink(1, "", listOf("10.144.144.2"))
        assertFalse(tunnel.healthCheck())
        link = VpnLink(1, "tun0", listOf("10.144.144.2"))
        assertTrue(tunnel.healthCheck())
        assertEquals(tunnel.virtualIpv4(), "10.144.144.2")
        assertTrue(tunnel.peers().isEmpty())
        link = null
        assertNull(tunnel.virtualIpv4())
        tunnel.stop()
        assertEquals(tunnel.status().state, LinkState.STOPPED)
    }
}
