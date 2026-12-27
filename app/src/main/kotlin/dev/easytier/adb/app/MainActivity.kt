package dev.easytier.adb.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.res.colorResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import dev.easytier.adb.core.AuditEvent
import dev.easytier.adb.core.CidrAllowlist
import java.time.ZoneId
import java.time.format.DateTimeFormatter

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            val colors = lightColorScheme(
                primary = colorResource(R.color.primary),
                onPrimary = colorResource(R.color.on_primary),
                primaryContainer = colorResource(R.color.container),
                onPrimaryContainer = colorResource(R.color.on_container),
                background = colorResource(R.color.background),
                onBackground = colorResource(R.color.ink),
                surface = colorResource(R.color.on_primary),
                onSurface = colorResource(R.color.ink)
            )
            MaterialTheme(colorScheme = colors) { Console() }
        }
    }
}

@Composable
private fun Console(model: MainViewModel = viewModel()) {
    val state by model.state.collectAsStateWithLifecycle()
    var tab by rememberSaveable { mutableIntStateOf(0) }
    LifecycleResumeEffect(model) {
        model.setVisible(true)
        onPauseOrDispose { model.setVisible(false) }
    }
    Scaffold(
        modifier = Modifier.imePadding(),
        topBar = {
            Surface {
                Column(Modifier.statusBarsPadding()) {
                    Row(
                        Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text(stringResource(R.string.app_name), style = MaterialTheme.typography.titleLarge,
                            fontWeight = FontWeight.Bold)
                        TextButton(onClick = model::refresh) { Text(stringResource(R.string.refresh)) }
                    }
                    TabRow(selectedTabIndex = tab) {
                        listOf(R.string.home, R.string.audit).forEachIndexed { index, title ->
                            Tab(selected = tab == index, onClick = { tab = index },
                                text = { Text(stringResource(title)) })
                        }
                    }
                }
            }
        },
        bottomBar = {
            Surface(shadowElevation = 4.dp) {
                Column(Modifier.navigationBarsPadding().padding(horizontal = 16.dp, vertical = 10.dp)) {
                    state.notice?.let {
                        Text(stringResource(it), style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.padding(bottom = 8.dp))
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Button(onClick = model::start, enabled = state.editable && state.port != null,
                            modifier = Modifier.weight(1f)) {
                            Text(stringResource(if (state.mode == TunnelMode.MOCK) R.string.activate_demo else R.string.activate))
                        }
                        Button(onClick = model::stopAll, modifier = Modifier.weight(1f),
                            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)) {
                            Text(stringResource(R.string.emergency))
                        }
                    }
                }
            }
        }
    ) { padding ->
        val body = Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding)
        if (tab == 0) DashboardPage(state, model, body) else AuditPage(state.events, body)
    }
    state.exportJson?.let { ExportDialog(it, state.mode == TunnelMode.MOCK, model::dismissExport) }
}

@Composable
private fun DashboardPage(state: Dashboard, model: MainViewModel, modifier: Modifier) {
    Column(
        modifier.verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Surface(
            shape = MaterialTheme.shapes.large,
            color = if (state.stopUnverified) MaterialTheme.colorScheme.errorContainer
                else MaterialTheme.colorScheme.primaryContainer
        ) {
            Column(Modifier.fillMaxWidth().padding(20.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Text(stringResource(R.string.listener), style = MaterialTheme.typography.labelLarge)
                val label = when {
                    state.stopUnverified -> stringResource(R.string.unverified)
                    state.listeningPort != null -> stringResource(R.string.listening, state.listeningPort)
                    state.remainingSeconds != null -> stringResource(R.string.simulating)
                    else -> stringResource(R.string.idle)
                }
                Text(label, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                if (!state.stopUnverified) {
                    Text(state.remainingSeconds?.let { stringResource(R.string.remaining, it) }
                        ?: stringResource(R.string.timeout), style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        Panel(R.string.shizuku) {
            val auth = state.shizuku
            Text(stringResource(when (auth) {
                ShizukuState.MISSING -> R.string.missing
                ShizukuState.STOPPED -> R.string.not_running
                ShizukuState.UNSUPPORTED -> R.string.unsupported
                ShizukuState.NEEDS_PERMISSION -> R.string.permission_needed
                ShizukuState.DENIED -> R.string.permission_denied
                ShizukuState.GRANTED -> R.string.permission_granted
                ShizukuState.ERROR -> R.string.permission_error
            }))
            if (auth == ShizukuState.NEEDS_PERMISSION || auth == ShizukuState.DENIED) {
                OutlinedButton(onClick = model::requestPermission) {
                    Text(stringResource(R.string.request_permission))
                }
            }
        }
        Panel(R.string.tunnel) {
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TunnelMode.entries.forEach { mode ->
                    if (mode != TunnelMode.MOCK || BuildConfig.DEBUG) {
                        FilterChip(
                            selected = mode == state.mode, enabled = state.editable,
                            onClick = { model.selectMode(mode) },
                            label = { Text(stringResource(when (mode) {
                                TunnelMode.EXTERNAL -> R.string.external
                                TunnelMode.EMBEDDED -> R.string.embedded
                                TunnelMode.MOCK -> R.string.mock
                            })) }
                        )
                    }
                }
            }
            Text(stringResource(when (state.tunnel.state) {
                LinkState.STOPPED -> R.string.detached
                LinkState.NOT_BUNDLED -> R.string.not_bundled
                LinkState.NO_VPN -> R.string.no_vpn
                LinkState.INVALID_ADDRESS -> R.string.invalid_address
                LinkState.VPN_DETECTED -> R.string.detected
                LinkState.SIMULATED -> R.string.demo_only
            }), style = MaterialTheme.typography.bodyMedium)
            Field(R.string.ip, state.tunnel.virtualIpv4 ?: "—")
            if (state.tunnel.peers.isEmpty()) Field(R.string.peers, stringResource(R.string.unknown))
            state.tunnel.peers.forEach { peer ->
                Field(R.string.peers, peer.latencyMs?.let { stringResource(R.string.peer_latency, peer.ipv4, it) }
                    ?: peer.ipv4)
            }
        }
        Panel(R.string.policy) {
            Field(R.string.cidr, CidrAllowlist.DEFAULT_CIDR)
            OutlinedTextField(
                value = state.portText, onValueChange = model::setPort,
                singleLine = true, modifier = Modifier.fillMaxWidth(), enabled = state.editable,
                label = { Text(stringResource(R.string.port)) },
                isError = state.port == null,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number)
            )
            if (state.port == null) Text(stringResource(R.string.port_range), color = MaterialTheme.colorScheme.error)
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(R.string.readonly), Modifier.weight(1f))
                Switch(checked = state.readonly, enabled = state.editable, onCheckedChange = model::setReadonly)
            }
            Text(stringResource(R.string.readonly_hint), style = MaterialTheme.typography.bodySmall)
            if (state.mode == TunnelMode.EXTERNAL) {
                Text(stringResource(R.string.isolation_hint), style = MaterialTheme.typography.bodySmall)
            }
            OutlinedButton(
                onClick = model::export, modifier = Modifier.fillMaxWidth(),
                enabled = state.port != null && state.tunnel.virtualIpv4 != null && !state.stopUnverified
            ) { Text(stringResource(R.string.export)) }
        }
    }
}

@Composable
private fun Panel(title: Int, content: @Composable ColumnScope.() -> Unit) {
    Surface(shape = MaterialTheme.shapes.large) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(stringResource(title), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            content()
        }
    }
}

@Composable
private fun Field(label: Int, value: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(stringResource(label), modifier = Modifier.weight(1f), color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(value, fontFamily = FontFamily.Monospace)
    }
}

@Composable
private fun AuditPage(events: List<AuditEvent>, modifier: Modifier) {
    val time = remember { DateTimeFormatter.ofPattern("HH:mm:ss").withZone(ZoneId.systemDefault()) }
    LazyColumn(modifier, contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Text(stringResource(R.string.audit_hint), style = MaterialTheme.typography.bodyMedium) }
        if (events.isEmpty()) item { Text(stringResource(R.string.audit_empty)) }
        items(events) { event ->
            Surface(shape = MaterialTheme.shapes.medium) {
                Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Text(stringResource(if (event.allowed) R.string.allow else R.string.deny),
                            color = if (event.allowed) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error,
                            fontWeight = FontWeight.Bold)
                        Text(time.format(event.at), fontFamily = FontFamily.Monospace)
                        Text(event.action.name, style = MaterialTheme.typography.labelLarge)
                    }
                    Text(event.detail, style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
    }
}

@Composable
private fun ExportDialog(json: String, demo: Boolean, dismiss: () -> Unit) {
    val clipboard = LocalClipboardManager.current
    var copied by remember(json) { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = dismiss,
        title = { Text(stringResource(R.string.export)) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (demo) Text(stringResource(R.string.export_demo), color = MaterialTheme.colorScheme.primary)
                Text(stringResource(R.string.export_hint))
                Text(json, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = {
            Button(onClick = {
                clipboard.setText(AnnotatedString(json))
                copied = true
            }) { Text(stringResource(if (copied) R.string.copied else R.string.copy)) }
        },
        dismissButton = { TextButton(onClick = dismiss) { Text(stringResource(R.string.close)) } }
    )
}
