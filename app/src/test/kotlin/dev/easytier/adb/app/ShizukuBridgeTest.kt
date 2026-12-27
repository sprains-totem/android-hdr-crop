package dev.easytier.adb.app

import org.testng.Assert.*
import org.testng.annotations.Test

class ShizukuBridgeTest {
    private val vpn = TunnelStatus(LinkState.VPN_DETECTED, "10.144.144.2", networkHandle = 1, interfaceName = "tun0")

    private class Fixture : ShizukuAccess, IsolatedAdbListener {
        var permission = ShizukuState.NEEDS_PERMISSION
        var now = 0L
        var starts = 0
        var stops = 0
        var listening = true
        var canStop = true
        val bridge = ShizukuBridge(this, { now }, this)
        override fun status() = permission
        override fun requestPermission() = true
        override fun start(request: ListenerRequest) { starts++ }
        override fun isListening(request: ListenerRequest) = listening
        override fun stopAll(): Boolean { stops++; return canStop }
    }

    @Test fun checksPortVpnAuthorizationAndIsolationBeforeOpening() = with(Fixture()) {
        assertTrue(bridge.requestPermission())
        assertEquals(bridge.start(vpn, 1023), PortResult.INVALID_PORT)
        assertEquals(bridge.start(vpn, 65536), PortResult.INVALID_PORT)
        assertEquals(bridge.start(vpn.copy(virtualIpv4 = "192.168.0.2")), PortResult.INVALID_TUNNEL)
        assertEquals(bridge.start(vpn), PortResult.PERMISSION_REQUIRED)
        permission = ShizukuState.GRANTED
        assertEquals(ShizukuBridge(this, { now }).start(vpn), PortResult.NO_ISOLATED_LISTENER)
        assertEquals(starts, 0)
    }

    @Test fun demoNeverOpensARealPortAndExpires() = with(Fixture()) {
        val demo = MockTunnelProvider().start()
        assertEquals(bridge.start(demo), PortResult.DEMO_STARTED)
        assertNull(bridge.listeningPort)
        assertTrue(bridge.simulating)
        now += ShizukuBridge.SESSION_MILLIS
        assertEquals(bridge.checkSession(demo), PortResult.EXPIRED)
        assertFalse(bridge.simulating)
        assertEquals(starts, 0)
    }

    @Test fun timeoutStopsOnceAndEmergencyStopIsIdempotent() = with(Fixture()) {
        permission = ShizukuState.GRANTED
        assertEquals(bridge.start(vpn, 65535), PortResult.OPENED)
        assertEquals(bridge.listeningPort, 65535)
        now = ShizukuBridge.SESSION_MILLIS - 1
        assertNull(bridge.checkSession(vpn))
        now++
        assertEquals(bridge.checkSession(vpn), PortResult.EXPIRED)
        assertNull(bridge.listeningPort)
        bridge.stopAll()
        assertEquals(stops, 1)
    }

    @Test fun vpnReplacementOrPermissionLossEndsSession() = with(Fixture()) {
        permission = ShizukuState.GRANTED
        bridge.start(vpn)
        assertEquals(bridge.checkSession(vpn.copy(networkHandle = 2)), PortResult.LOST_ACCESS)
        bridge.start(vpn)
        permission = ShizukuState.DENIED
        assertEquals(bridge.checkSession(vpn), PortResult.LOST_ACCESS)
        assertEquals(stops, 2)
    }

    @Test fun failedVerificationRollsBackAndFlagsUnconfirmedStop() = with(Fixture()) {
        permission = ShizukuState.GRANTED
        listening = false
        canStop = false
        assertEquals(bridge.start(vpn), PortResult.STOP_UNVERIFIED)
        assertTrue(bridge.stopUnverified)
        assertNull(bridge.listeningPort)
        canStop = true
        assertEquals(bridge.stopAll(), PortResult.STOPPED)
        assertFalse(bridge.stopUnverified)
        assertEquals(stops, 2)
    }
}
