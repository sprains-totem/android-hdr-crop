package dev.easytier.adb.core

/** Immutable IPv4 ranges. Invalid configuration fails at construction, bad traffic fails closed. */
class CidrAllowlist(cidrs: Collection<String> = listOf(DEFAULT_CIDR)) {
    private val networks = cidrs.map { text ->
        val network = parseNetwork(text)
        require(virtualRanges.any { network.prefix >= it.prefix && it.contains(network.base) }) {
            "CIDR must be wholly within an RFC1918 or CGNAT range"
        }
        network
    }.also { require(it.isNotEmpty()) { "At least one virtual CIDR is required" } }

    /** Pure membership, including network and broadcast addresses. */
    operator fun contains(ip: String): Boolean {
        val address = parseIpv4(ip) ?: return false
        return networks.any { it.contains(address) }
    }

    /** For peer sources and configured tunnel hosts. /31 and /32 have no reserved endpoints. */
    fun allows(sourceIp: String): Boolean {
        val address = parseIpv4(sourceIp) ?: return false
        return networks.any { it.isHost(address) }
    }

    private class Network(val base: Int, val prefix: Int) {
        // Prefix zero is rejected before shifting. All operations use the 32 address bits.
        private val mask = -1 shl (32 - prefix)

        init {
            require((base and mask) == base) { "CIDR host bits must be zero" }
        }

        fun contains(ip: Int) = (ip and mask) == base

        fun isHost(ip: Int) = contains(ip) &&
            (prefix >= 31 || (ip != base && ip != (base or mask.inv())))
    }

    companion object {
        const val DEFAULT_CIDR = "10.144.144.0/24"

        private val virtualRanges = listOf(
            "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"
        ).map { parseNetwork(it) }
        private val defaultList = CidrAllowlist()

        fun isAllowedByDefault(sourceIp: String): Boolean = defaultList.allows(sourceIp)

        fun isValidIpv4(ip: String): Boolean = parseIpv4(ip) != null

        private fun parseNetwork(text: String): Network {
            require(text.length in 9..18) { "Invalid CIDR length" }
            val base = requireNotNull(parseIpv4(text.substringBefore('/'))) { "Invalid CIDR address" }
            val prefix = decimal(text.substringAfter('/', ""))
            require(prefix != null && prefix in 1..32) { "Invalid CIDR prefix" }
            return Network(base, prefix)
        }

        private fun parseIpv4(ip: String): Int? {
            if (ip.length !in 7..15) return null
            val parts = ip.split('.')
            if (parts.size != 4) return null
            var address = 0
            for (part in parts) {
                val octet = decimal(part) ?: return null
                if (octet > 255) return null
                address = (address shl 8) or octet
            }
            return address
        }

        private fun decimal(text: String): Int? {
            if (text.length !in 1..3 || text.length > 1 && text[0] == '0') return null
            if (text.any { it !in '0'..'9' }) return null
            return text.toInt()
        }
    }
}
