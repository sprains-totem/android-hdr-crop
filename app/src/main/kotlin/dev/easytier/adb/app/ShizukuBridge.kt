package dev.easytier.adb.app

import dev.easytier.adb.core.EasyTierConfig

enum class ShizukuState { MISSING, STOPPED, UNSUPPORTED, NEEDS_PERMISSION, DENIED, GRANTED, ERROR }

interface ShizukuAccess {
    fun status(): ShizukuState
    fun requestPermission(): Boolean
}

data class ListenerRequest(
    val config: EasyTierConfig,
    val networkHandle: Long,
    val interfaceName: String,
    val readonly: Boolean,
    val deadlineMillis: Long
)

/**
 * Device integration boundary. An implementation must verify the tunnel owner, isolate adbd,
 * check the actual peer against config.allowlist, authenticate each session, enforce core
 * command policy and expire independently of UI lifetime. Never publish raw adbd on all NICs.
 * A successful stop means both the port and all app-owned sessions have been closed.
 */
interface IsolatedAdbListener {
    fun start(request: ListenerRequest)
    fun isListening(request: ListenerRequest): Boolean
    fun stopAll(): Boolean
}

enum class PortResult {
    OPENED, DEMO_STARTED, INVALID_PORT, INVALID_TUNNEL, PERMISSION_REQUIRED,
    NO_ISOLATED_LISTENER, START_FAILED, EXPIRED, LOST_ACCESS, STOPPED, STOP_UNVERIFIED
}

/** Serialized by the ViewModel. The clock is elapsed realtime, including device sleep. */
class ShizukuBridge(
    private val access: ShizukuAccess,
    private val elapsedMillis: () -> Long,
    private val listener: IsolatedAdbListener? = null
) {
    private var active: ListenerRequest? = null
    private var demoDeadline: Long? = null
    private var pendingStop = false

    val listeningPort: Int? get() = active?.config?.adbPort
    val simulating: Boolean get() = demoDeadline != null
    val stopUnverified: Boolean get() = pendingStop
    val remainingSeconds: Long?
        get() {
            val until = active?.deadlineMillis ?: demoDeadline ?: return null
            return ((until - elapsedMillis()).coerceAtLeast(0) + 999) / 1000
        }

    fun status() = access.status()

    fun requestPermission(): Boolean = when (status()) {
        ShizukuState.NEEDS_PERMISSION, ShizukuState.DENIED -> access.requestPermission()
        else -> false
    }

    fun start(tunnel: TunnelStatus, port: Int = DEFAULT_ADB_PORT, readonly: Boolean = true): PortResult {
        if (port !in 1024..65535) return PortResult.INVALID_PORT
        if (stopAll() == PortResult.STOP_UNVERIFIED) return PortResult.STOP_UNVERIFIED
        val ip = tunnel.virtualIpv4 ?: return PortResult.INVALID_TUNNEL
        val config = try {
            EasyTierConfig("easytier", ip, adbPort = port)
        } catch (_: IllegalArgumentException) {
            return PortResult.INVALID_TUNNEL
        }
        val deadline = elapsedMillis() + SESSION_MILLIS
        if (tunnel.state == LinkState.SIMULATED) {
            demoDeadline = deadline
            return PortResult.DEMO_STARTED
        }
        if (tunnel.state != LinkState.VPN_DETECTED || tunnel.networkHandle == null ||
            tunnel.interfaceName.isNullOrBlank()
        ) return PortResult.INVALID_TUNNEL
        if (status() != ShizukuState.GRANTED) return PortResult.PERMISSION_REQUIRED
        val backend = listener ?: return PortResult.NO_ISOLATED_LISTENER
        val request = ListenerRequest(config, tunnel.networkHandle, tunnel.interfaceName, readonly, deadline)
        pendingStop = true
        val started = runCatching {
            backend.start(request)
            backend.isListening(request)
        }.getOrDefault(false)
        if (!started) return stopAll(PortResult.START_FAILED)
        active = request
        pendingStop = false
        return PortResult.OPENED
    }

    // Called by the automatic timer, on resume and on Shizuku binder/permission changes.
    fun checkSession(tunnel: TunnelStatus): PortResult? {
        if (remainingSeconds == 0L) return stopAll(PortResult.EXPIRED)
        if (simulating && tunnel.state != LinkState.SIMULATED) return stopAll(PortResult.LOST_ACCESS)
        val request = active ?: return null
        if (tunnel.state != LinkState.VPN_DETECTED || request.networkHandle != tunnel.networkHandle ||
            request.interfaceName != tunnel.interfaceName || request.config.virtualIpv4 != tunnel.virtualIpv4 ||
            status() != ShizukuState.GRANTED ||
            !runCatching { listener?.isListening(request) == true }.getOrDefault(false)
        ) return stopAll(PortResult.LOST_ACCESS)
        return null
    }

    fun stopAll(): PortResult = stopAll(PortResult.STOPPED)

    private fun stopAll(reason: PortResult): PortResult {
        demoDeadline = null
        if (active != null || pendingStop) {
            active = null
            pendingStop = !runCatching { listener?.stopAll() == true }.getOrDefault(false)
        }
        return if (pendingStop) PortResult.STOP_UNVERIFIED else reason
    }

    companion object {
        const val SESSION_MILLIS = 5 * 60 * 1000L
    }
}
