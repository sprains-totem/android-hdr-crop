package dev.easytier.adb.app

import dev.easytier.adb.core.CidrAllowlist
import dev.easytier.adb.core.EasyTierConfig

const val DEFAULT_ADB_PORT = 5555

object McpConfigExporter {
    private const val PLACEHOLDER = "REPLACE_WITH_SHORT_LIVED_TOKEN"

    /** The clipboard contains connection details only. The server retains its own CIDR policy. */
    fun connectionSnippet(
        virtualIpv4: String,
        port: Int = DEFAULT_ADB_PORT,
        readonly: Boolean = true
    ): String {
        val config = EasyTierConfig("mcp", virtualIpv4, adbPort = port)
        return """
            {
              "ip": "${config.virtualIpv4}",
              "port": ${config.adbPort},
              "readonly": $readonly,
              "token": "$PLACEHOLDER"
            }
        """.trimIndent()
    }

    // Only validated decimal IPv4, CIDR, integer and boolean values enter this fixed JSON shape.
    fun export(
        virtualIpv4: String,
        port: Int = DEFAULT_ADB_PORT,
        cidr: String = CidrAllowlist.DEFAULT_CIDR,
        readonly: Boolean = true
    ): String {
        val config = EasyTierConfig("mcp", virtualIpv4, cidr = cidr, adbPort = port)
        return """
            {
              "adb_connect": { "ip": "${config.virtualIpv4}", "port": ${config.adbPort} },
              "config": { "cidrs": ["${config.cidr}"], "readonly": $readonly },
              "token": "$PLACEHOLDER"
            }
        """.trimIndent()
    }
}
