package dev.easytier.adb.app

import android.content.Context
import android.content.pm.PackageManager
import rikka.shizuku.Shizuku
import rikka.shizuku.ShizukuProvider

class AndroidShizukuAccess(context: Context) : ShizukuAccess {
    private val packages = context.packageManager
    private var denied = false
    private var onChange: (() -> Unit)? = null
    private val received = Shizuku.OnBinderReceivedListener { onChange?.invoke() }
    private val dead = Shizuku.OnBinderDeadListener {
        denied = false
        onChange?.invoke()
    }
    private val result = Shizuku.OnRequestPermissionResultListener { code, grant ->
        if (code == REQUEST_CODE) {
            denied = grant != PackageManager.PERMISSION_GRANTED
            onChange?.invoke()
        }
    }

    fun observe(callback: () -> Unit) {
        onChange = callback
        Shizuku.addBinderDeadListener(dead)
        Shizuku.addRequestPermissionResultListener(result)
        Shizuku.addBinderReceivedListenerSticky(received)
    }

    fun dispose() {
        onChange = null
        Shizuku.removeBinderReceivedListener(received)
        Shizuku.removeBinderDeadListener(dead)
        Shizuku.removeRequestPermissionResultListener(result)
    }

    @Suppress("DEPRECATION")
    override fun status(): ShizukuState = try {
        packages.getApplicationInfo(ShizukuProvider.MANAGER_APPLICATION_ID, 0)
        when {
            !Shizuku.pingBinder() -> ShizukuState.STOPPED
            Shizuku.isPreV11() -> ShizukuState.UNSUPPORTED
            Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED -> ShizukuState.GRANTED
            denied || Shizuku.shouldShowRequestPermissionRationale() -> ShizukuState.DENIED
            else -> ShizukuState.NEEDS_PERMISSION
        }
    } catch (_: PackageManager.NameNotFoundException) {
        ShizukuState.MISSING
    } catch (_: RuntimeException) {
        ShizukuState.ERROR
    }

    override fun requestPermission(): Boolean = try {
        Shizuku.requestPermission(REQUEST_CODE)
        true
    } catch (_: RuntimeException) {
        false
    }

    private companion object {
        const val REQUEST_CODE = 701
    }
}
