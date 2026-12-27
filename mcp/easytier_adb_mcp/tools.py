"""Tool contracts and validation. One schema is used for discovery and request checks."""


class InvalidParams(ValueError):
    pass


def text(description, maximum=1024):
    return dict(type="string", description=description, minLength=1, maxLength=maximum)


def tool(name, description, properties=None, required=()):
    return {
        "name": name,
        "description": description,
        "inputSchema": dict(type="object", properties=properties or {}, required=list(required),
                            additionalProperties=False),
    }


LOCAL = text("Relative file under the configured local root. No traversal or symlinks.")
REMOTE = text("Absolute file under /sdcard/, /storage/emulated/0/ or /data/local/tmp/.")
CONFIRM = dict(type="boolean", default=False, description="Request independent operator confirmation for this transfer.")
TRANSFER = {"local_path": LOCAL, "remote_path": REMOTE, "confirmed": CONFIRM}

TOOLS = {entry["name"]: entry for entry in (
    tool("easytier_status", "Check the selected virtual ADB endpoint via adb devices. Does not attest VPN identity."),
    tool("adb_devices", "List only network devices within the configured virtual CIDRs."),
    tool("adb_connect", "Select one allowed EasyTier IPv4 endpoint for this session.", {
        "ip": text("Canonical dotted decimal virtual IPv4 address.", 15),
        "port": dict(type="integer", minimum=1024, maximum=65535, default=5555),
    }, ("ip",)),
    tool("adb_disconnect", "Disconnect only the endpoint selected in this session."),
    tool("adb_shell", "Run an allowlisted read-only diagnostic. Transfers require dedicated tools.", {
        "command": text("Single diagnostic without adb shell prefix, e.g. dumpsys battery.", 4096),
        "confirmed": dict(type="boolean", description="Never overrides shell restrictions.", default=False),
    }, ("command",)),
    tool("adb_screenshot", "Save a PNG under the output root without overwriting.", {
        "path": text("Relative output path ending in .png."),
    }, ("path",)),
    tool("adb_install_apk", "Install one approved APK from the input root.", {
        "path": text("Relative APK input path."), "confirmed": CONFIRM,
    }, ("path",)),
    tool("adb_pull", "Copy one approved regular file to the output root without overwriting.",
         TRANSFER, ("remote_path", "local_path")),
    tool("adb_push", "Copy one approved file from the input root to a new device path.",
         TRANSFER, ("local_path", "remote_path")),
    tool("health_check", "Report ADB availability, mock mode, read-only setting, limits and CIDRs."),
)}


def validate(name, arguments):
    if not isinstance(name, str) or name not in TOOLS or type(arguments) is not dict:
        raise InvalidParams()
    schema = TOOLS[name]["inputSchema"]
    if not arguments.keys() >= set(schema["required"]) or arguments.keys() - schema["properties"].keys():
        raise InvalidParams()
    for key, value in arguments.items():
        spec = schema["properties"][key]
        if type(value) is not {"string": str, "integer": int, "boolean": bool}[spec["type"]]:
            raise InvalidParams()
        if type(value) is str and not spec["minLength"] <= len(value) <= spec["maxLength"]:
            raise InvalidParams()
        if type(value) is int and not spec["minimum"] <= value <= spec["maximum"]:
            raise InvalidParams()
