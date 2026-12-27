package dev.easytier.adb.app

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import java.net.Inet4Address

class AndroidVpnProbe(context: Context) : VpnProbe {
    private val manager = context.getSystemService(ConnectivityManager::class.java)

    override fun current(): VpnLink? {
        val cm = manager ?: return null
        return try {
            val network = cm.activeNetwork ?: return null
            val capabilities = cm.getNetworkCapabilities(network) ?: return null
            if (!capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return null
            val link = cm.getLinkProperties(network) ?: return null
            val name = link.interfaceName ?: return null
            val addresses = link.linkAddresses.mapNotNull { (it.address as? Inet4Address)?.hostAddress }
            if (cm.activeNetwork != network) return null
            VpnLink(network.networkHandle, name, addresses)
        } catch (_: RuntimeException) {
            // Permission or network state may change between the framework calls.
            null
        }
    }
}
