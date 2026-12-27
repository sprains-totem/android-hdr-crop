package dev.easytier.adb.app

import android.app.Application
import android.os.SystemClock
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import dev.easytier.adb.core.AuditAction
import dev.easytier.adb.core.AuditEvent
import dev.easytier.adb.core.CommandPolicy
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

data class Dashboard(
    val shizuku: ShizukuState = ShizukuState.ERROR,
    val mode: TunnelMode = TunnelMode.EXTERNAL,
    val tunnel: TunnelStatus = TunnelStatus(LinkState.STOPPED),
    val portText: String = DEFAULT_ADB_PORT.toString(),
    val readonly: Boolean = true,
    val listeningPort: Int? = null,
    val remainingSeconds: Long? = null,
    val stopUnverified: Boolean = false,
    val notice: Int? = null,
    val events: List<AuditEvent> = emptyList(),
    val exportJson: String? = null
) {
    val port: Int? get() = portText.toIntOrNull()?.takeIf { it in 1024..65535 }
    val editable: Boolean get() = remainingSeconds == null && !stopUnverified
}

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val audit = AuditStore()
    private val access = AndroidShizukuAccess(application)
    private val bridge = ShizukuBridge(access, SystemClock::elapsedRealtime)
    private val external = ExternalEasyTierProvider(AndroidVpnProbe(application))
    private var provider: TunnelProvider = external
    private val data = MutableStateFlow(Dashboard())
    val state = data.asStateFlow()
    private var monitor: Job? = null
    private var visible = false

    init {
        provider.start()
        access.observe(::recheck)
        recheck()
    }

    fun setVisible(value: Boolean) {
        visible = value
        if (visible) recheck()
        scheduleChecks()
    }

    private fun scheduleChecks() {
        monitor?.cancel()
        monitor = viewModelScope.launch {
            while (isActive && (visible || bridge.remainingSeconds != null)) {
                delay(if (bridge.remainingSeconds == null) 4_000L else 1_000L)
                recheck()
            }
        }
    }

    private fun recheck() {
        val link = provider.status()
        val outcome = bridge.checkSession(link)
        val auth = bridge.status()
        val old = data.value
        if (old.shizuku != auth && auth in listOf(ShizukuState.GRANTED, ShizukuState.DENIED)) {
            audit.record(AuditAction.VERIFY, auth == ShizukuState.GRANTED, "Shizuku · ${auth.name}")
        }
        data.value = old.copy(
            shizuku = auth,
            tunnel = link,
            listeningPort = bridge.listeningPort,
            remainingSeconds = bridge.remainingSeconds,
            stopUnverified = bridge.stopUnverified,
            notice = outcome?.let(::record) ?: old.notice,
            events = audit.snapshot(),
            exportJson = old.exportJson.takeIf { link == old.tunnel && outcome == null && auth == old.shizuku }
        )
    }

    fun refresh() {
        if (provider.status().state == LinkState.STOPPED) provider.start()
        data.value = data.value.copy(notice = null)
        recheck()
    }

    fun requestPermission() {
        if (!bridge.requestPermission()) data.value = data.value.copy(notice = R.string.permission_error)
        recheck()
    }

    fun selectMode(mode: TunnelMode) {
        if (!data.value.editable || mode == data.value.mode) return
        val next = when (mode) {
            TunnelMode.EXTERNAL -> external
            TunnelMode.EMBEDDED -> EmbeddedTunnelProviderStub()
            TunnelMode.MOCK -> if (BuildConfig.DEBUG) MockTunnelProvider() else return
        }
        provider.stop()
        provider = next
        provider.start()
        data.value = data.value.copy(mode = mode, notice = null, exportJson = null)
        recheck()
    }

    fun setPort(text: String) {
        if (data.value.editable && text.length <= 5 && text.all { it in '0'..'9' }) {
            data.value = data.value.copy(portText = text, notice = null, exportJson = null)
        }
    }

    fun setReadonly(enabled: Boolean) {
        if (data.value.editable) data.value = data.value.copy(readonly = enabled, exportJson = null)
    }

    fun start() {
        val old = data.value
        if (!old.editable) return
        val result = bridge.start(provider.start(), old.port ?: 0, old.readonly)
        val notice = record(result)
        if (result == PortResult.DEMO_STARTED) {
            for (command in listOf("getprop", "pm clear")) {
                val rule = CommandPolicy.evaluateShell(command)
                val detail = getApplication<Application>().getString(R.string.demo_event, rule.ruleId)
                audit.record(AuditAction.COMMAND, rule.allowed, detail)
            }
        }
        data.value = old.copy(notice = notice, exportJson = null)
        recheck()
        scheduleChecks()
    }

    fun stopAll() {
        val result = bridge.stopAll()
        provider.stop()
        data.value = data.value.copy(notice = record(result), exportJson = null)
        recheck()
    }

    fun export() {
        recheck()
        val current = data.value
        if (current.stopUnverified) return
        val ip = current.tunnel.virtualIpv4 ?: return
        val port = current.port ?: return
        data.value = current.copy(exportJson = McpConfigExporter.connectionSnippet(ip, port, current.readonly))
    }

    fun dismissExport() {
        data.value = data.value.copy(exportJson = null)
    }

    private fun record(outcome: PortResult): Int {
        val message = when (outcome) {
            PortResult.OPENED -> R.string.open_ok
            PortResult.DEMO_STARTED -> R.string.demo_ok
            PortResult.INVALID_PORT -> R.string.port_range
            PortResult.INVALID_TUNNEL -> R.string.bad_tunnel
            PortResult.PERMISSION_REQUIRED -> R.string.needs_access
            PortResult.NO_ISOLATED_LISTENER -> R.string.isolation_hint
            PortResult.START_FAILED -> R.string.open_failed
            PortResult.EXPIRED -> R.string.expired
            PortResult.LOST_ACCESS -> R.string.lost_access
            PortResult.STOPPED -> R.string.stopped
            PortResult.STOP_UNVERIFIED -> R.string.unverified
        }
        val success = outcome in listOf(
            PortResult.OPENED, PortResult.DEMO_STARTED, PortResult.STOPPED, PortResult.EXPIRED
        )
        audit.record(AuditAction.CONNECTION, success, getApplication<Application>().getString(message))
        return message
    }

    override fun onCleared() {
        monitor?.cancel()
        access.dispose()
        bridge.stopAll()
        provider.stop()
        super.onCleared()
    }
}
