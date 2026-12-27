package dev.easytier.adb.core

import java.util.Collections

/** Validated tunnel settings. No credentials and no DNS or network access. */
class EasyTierConfig(
    val networkName: String,
    val virtualIpv4: String,
    peers: Collection<String> = emptyList(),
    val cidr: String = CidrAllowlist.DEFAULT_CIDR,
    val adbPort: Int = 5555
) {
    val allowlist = CidrAllowlist(listOf(cidr))
    val peers: List<String> = Collections.unmodifiableList(peers.toList())

    init {
        require(namePattern.matches(networkName)) { "Invalid network name" }
        require(allowlist.allows(virtualIpv4)) { "Virtual IPv4 must be a host in the configured CIDR" }
        require(adbPort in 1024..65535) { "Invalid ADB port" }
        require(this.peers.all { isValidPeerUri(it) }) { "Invalid peer URI" }
    }

    companion object {
        private val namePattern = Regex("[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
        private val endpoint = Regex("(?:tcp|udp|wg|ws|wss|quic)://([A-Za-z0-9.-]{1,253}):([1-9][0-9]{0,4})")
        private val label = Regex("[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")

        /** Authority only. Forbid userinfo, paths, query strings and ambiguous numeric hostnames. */
        fun isValidPeerUri(uri: String): Boolean {
            val match = endpoint.matchEntire(uri) ?: return false
            val (host, port) = match.destructured
            if (port.toInt() !in 1..65535) return false
            if (CidrAllowlist.isValidIpv4(host)) return host != "0.0.0.0"
            val labels = host.split('.')
            return labels.all { label.matches(it) } && labels.last().first().isLetter()
        }

        /** Deliberately independent of live configuration. Replace all placeholders before use. */
        fun exampleToml(): String = """
            ipv4 = "EXAMPLE_VIRTUAL_IPV4"

            [network_identity]
            network_name = "EXAMPLE_NETWORK_NAME"
            network_secret = "CHANGE_ME_SECRET"

            [[peer]]
            uri = "tcp://example.invalid:11010"
        """.trimIndent()
    }
}
