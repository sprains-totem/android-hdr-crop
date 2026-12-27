package dev.easytier.adb.app

import dev.easytier.adb.core.CidrAllowlist
import dev.easytier.adb.core.EasyTierConfig

enum class TunnelMode { EXTERNAL, EMBEDDED, MOCK }
enum class LinkState { STOPPED, NOT_BUNDLED, NO_VPN, INVALID_ADDRESS, VPN_DETECTED, SIMULATED }

data class TunnelPeer(val ipv4: String, val latencyMs: Int?)
data class TunnelStatus(
    val state: LinkState,
    val virtualIpv4: String? = null,
    val peers: List<TunnelPeer> = emptyList(),
    val networkHandle: Long? = null,
    val interfaceName: String? = null
)

interface TunnelProvider {
    fun start(): TunnelStatus
    fun stop()
    fun status(): TunnelStatus
    fun virtualIpv4(): String? = status().virtualIpv4
    fun peers(): List<TunnelPeer> = status().peers

    // Checks the local link only. It cannot attest a peer or VPN owner.
    fun healthCheck(): Boolean
}

// Replace this adapter with a JNI implementation owning the EasyTier instance and its teardown.
class EmbeddedTunnelProviderStub : TunnelProvider {
    override fun start() = status()
    override fun stop() = Unit
    override fun status() = TunnelStatus(LinkState.NOT_BUNDLED)
    override fun healthCheck() = false
}

data class VpnLink(val networkHandle: Long, val interfaceName: String, val ipv4: List<String>)

fun interface VpnProbe {
    fun current(): VpnLink?
}

/** Observation only. Stopping observation never disconnects another application's VPN. */
class ExternalEasyTierProvider(
    private val probe: VpnProbe,
    private val allowlist: CidrAllowlist = CidrAllowlist()
) : TunnelProvider {
    private var observing = false

    override fun start(): TunnelStatus {
        observing = true
        return status()
    }

    override fun stop() { observing = false }

    override fun status(): TunnelStatus {
        if (!observing) return TunnelStatus(LinkState.STOPPED)
        val link = probe.current()?.takeIf { it.interfaceName.isNotBlank() }
            ?: return TunnelStatus(LinkState.NO_VPN)
        val ip = link.ipv4.distinct().filter(allowlist::allows).singleOrNull()
            ?: return TunnelStatus(LinkState.INVALID_ADDRESS)
        return TunnelStatus(
            LinkState.VPN_DETECTED, ip,
            networkHandle = link.networkHandle, interfaceName = link.interfaceName
        )
    }

    override fun healthCheck() = status().state == LinkState.VPN_DETECTED
}

class MockTunnelProvider(virtualIpv4: String = "10.144.144.2") : TunnelProvider {
    private val config = EasyTierConfig("demo", virtualIpv4)
    private var running = false

    override fun start(): TunnelStatus {
        running = true
        return status()
    }

    override fun stop() { running = false }

    override fun status() = if (running) {
        val peer = if (config.virtualIpv4 == "10.144.144.3") "10.144.144.2" else "10.144.144.3"
        TunnelStatus(LinkState.SIMULATED, config.virtualIpv4, listOf(TunnelPeer(peer, 8)))
    } else {
        TunnelStatus(LinkState.STOPPED)
    }

    override fun healthCheck() = running
}
