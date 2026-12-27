use localsend_easytier_core::{
    receive_transfer, send_transfer, DeviceId, Endpoint, OverlayTransport, PeerPolicy, SessionCode,
    TcpTransport, TransferKind, TransferPayload, WireError,
};
use std::env;
use std::ffi::OsString;
use std::fs::{File, OpenOptions};
use std::hash::{BuildHasher, RandomState};
use std::io::{self, Read, Write};
use std::net::{IpAddr, Ipv4Addr, SocketAddr, UdpSocket};
use std::path::Path;
use std::process::ExitCode;
use std::thread;
use std::time::Duration;

const MAX_BYTES: u64 = 64 * 1024 * 1024;
const HELP: &str = "LocalSend EasyTier (LSET v1) — one transfer per connection

  localsend-easytier self-test
  localsend-easytier receive   <bind:port> <allowed-sender> <new-output-file>
  localsend-easytier send-file <host:port> <sender> <input-file>
  localsend-easytier send-text <host:port> <sender>   (read UTF-8 from stdin)
  localsend-easytier discover  <bind:port>
  localsend-easytier announce  <discover-host:port> <node-id> <tcp-port> [source-ip]
  localsend-easytier --help | --version

Use localhost or an explicit IP address. Port 0 selects a free port on receive.
Set LSET_SESSION_CODE in both processes (8-256 UTF-8 bytes). No code is needed
for self-test. Limit: 64 MiB. The receiver never overwrites an existing file.
Plaintext TCP. Use only on loopback or a trusted, protected network.";

fn main() -> ExitCode {
    let args: Vec<OsString> = env::args_os().skip(1).collect();
    match run(&args) {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("localsend-easytier: {err}");
            ExitCode::FAILURE
        }
    }
}

fn run(args: &[OsString]) -> Result<(), WireError> {
    let transport = TcpTransport::default().with_io_timeout(Duration::from_secs(30));
    let command = args.first().and_then(|s| s.to_str());
    match (command, args) {
        (_, []) | (Some("-h" | "--help"), [_]) => println!("{HELP}"),
        (Some("-V" | "--version"), [_]) => {
            println!("localsend-easytier {}", env!("CARGO_PKG_VERSION"))
        }
        (Some("self-test"), [_]) => self_test(transport)?,
        (Some("discover"), [_, addr]) => discover(addr)?,
        (Some("announce"), [_, addr, node, tcp_port]) => announce(addr, node, tcp_port, None)?,
        (Some("announce"), [_, addr, node, tcp_port, source]) => {
            announce(addr, node, tcp_port, Some(source))?
        }
        (Some("receive"), [_, addr, sender, path]) => {
            let endpoint = parse_endpoint(addr, true)?;
            let policy = policy(session()?, device(sender)?)?;
            receive(&transport, &endpoint, &policy, Path::new(path))?;
        }
        (Some("send-file"), [_, addr, sender, path]) => {
            let endpoint = parse_endpoint(addr, false)?;
            let sender = device(sender)?;
            let code = session()?;
            let file = File::open(path)?;
            if !file.metadata()?.is_file() {
                return Err(WireError::InvalidInput("expected a regular file".into()));
            }
            // The receiver chooses the destination. Keep the local filename private.
            let payload =
                TransferPayload::file("data.bin", "application/octet-stream", read_limited(file)?)?;
            send(&transport, &endpoint, &sender, &code, payload)?;
        }
        (Some("send-text"), [_, addr, sender]) => {
            let endpoint = parse_endpoint(addr, false)?;
            let sender = device(sender)?;
            let code = session()?;
            let text = String::from_utf8(read_limited(io::stdin().lock())?)
                .map_err(|_| WireError::InvalidInput("expected UTF-8 input".into()))?;
            send(
                &transport,
                &endpoint,
                &sender,
                &code,
                TransferPayload::text("text.txt", text)?,
            )?;
        }
        _ => {
            return Err(WireError::InvalidInput(
                "check arguments with --help".into(),
            ))
        }
    }
    Ok(())
}

const DISCOVERY_MAGIC: &[u8] = b"LSET-DISCOVERY-V1\0";

fn discover(addr: &OsString) -> Result<(), WireError> {
    let endpoint = parse_endpoint(addr, true)?;
    let socket = UdpSocket::bind(SocketAddr::new(endpoint.address, endpoint.port))?;
    let local = socket.local_addr()?;
    println!("Discovery listening on port {}", local.port());
    io::stdout().flush()?;
    let mut packet = [0u8; 4096];
    loop {
        let (length, _peer) = match socket.recv_from(&mut packet) {
            Ok(result) => result,
            Err(error) if error.raw_os_error() == Some(10040) => continue,
            Err(error) => return Err(error.into()),
        };
        if let Some((node, port)) = parse_discovery_packet(&packet[..length]) {
            println!("Discovered {node} on port {port}");
            return Ok(());
        }
    }
}

fn announce(
    addr: &OsString,
    node: &OsString,
    tcp_port: &OsString,
    source: Option<&OsString>,
) -> Result<(), WireError> {
    let endpoint = parse_endpoint(addr, false)?;
    let node = device(node)?;
    let port: u16 = tcp_port
        .to_str()
        .ok_or_else(|| WireError::InvalidInput("invalid TCP port".into()))?
        .parse()
        .map_err(|_| WireError::InvalidInput("invalid TCP port".into()))?;
    if port == 0 {
        return Err(WireError::InvalidInput("invalid TCP port".into()));
    }
    let source = source
        .map(|value| {
            value
                .to_str()
                .ok_or_else(|| WireError::InvalidInput("invalid source IP".into()))?
                .parse::<IpAddr>()
                .map_err(|_| WireError::InvalidInput("invalid source IP".into()))
        })
        .transpose()?
        .unwrap_or(IpAddr::V4(Ipv4Addr::LOCALHOST));
    if source.is_unspecified() || source.is_multicast() {
        return Err(WireError::InvalidInput("source IP must be specific".into()));
    }
    let socket = UdpSocket::bind(SocketAddr::new(source, 0))?;
    let mut message = DISCOVERY_MAGIC.to_vec();
    message.extend_from_slice(format!("{node}:{port}").as_bytes());
    socket.send_to(&message, SocketAddr::new(endpoint.address, endpoint.port))?;
    println!("Announced {node} on port {port}");
    Ok(())
}

fn parse_discovery_packet(payload: &[u8]) -> Option<(DeviceId, u16)> {
    if payload.len() <= DISCOVERY_MAGIC.len() || payload.len() > 512 {
        return None;
    }
    let value = std::str::from_utf8(&payload[DISCOVERY_MAGIC.len()..]).ok()?;
    let (node, port) = value.split_once(':')?;
    if node.is_empty() || port.is_empty() || port.contains(':') {
        return None;
    }
    let node = DeviceId::new(node.to_owned()).ok()?;
    let port = port.parse::<u16>().ok()?;
    (port != 0).then_some((node, port))
}

fn parse_endpoint(value: &OsString, listening: bool) -> Result<Endpoint, WireError> {
    let invalid =
        || WireError::InvalidInput("expected localhost:port or a specific IP:port".into());
    let value = value.to_str().ok_or_else(invalid)?;
    let (address, port) = if let Some(port) = value.strip_prefix("localhost:") {
        (
            IpAddr::V4(Ipv4Addr::LOCALHOST),
            port.parse().map_err(|_| invalid())?,
        )
    } else {
        let socket: SocketAddr = value.parse().map_err(|_| invalid())?;
        if matches!(socket, SocketAddr::V6(v6) if v6.scope_id() != 0) {
            return Err(invalid());
        }
        (socket.ip().to_canonical(), socket.port())
    };
    if address.is_unspecified() || address.is_multicast() || address == Ipv4Addr::BROADCAST {
        return Err(invalid());
    }
    if listening && port == 0 {
        return Ok(Endpoint::ephemeral(address));
    }
    Ok(Endpoint::new(address, port)?)
}

fn device(value: &OsString) -> Result<DeviceId, WireError> {
    DeviceId::new(value.to_str().unwrap_or_default())
}

fn session() -> Result<SessionCode, WireError> {
    let code = env::var("LSET_SESSION_CODE")
        .map_err(|_| WireError::InvalidInput("set LSET_SESSION_CODE in the environment".into()))?;
    SessionCode::from_bytes(code)
}

fn policy(code: SessionCode, sender: DeviceId) -> Result<PeerPolicy, WireError> {
    let mut policy = PeerPolicy::new(code, MAX_BYTES)?;
    policy.allow_device(sender);
    Ok(policy)
}

fn read_limited(reader: impl Read) -> Result<Vec<u8>, WireError> {
    let mut bytes = Vec::new();
    reader.take(MAX_BYTES + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err(WireError::InvalidInput("input exceeds 64 MiB".into()));
    }
    Ok(bytes)
}

fn send(
    transport: &TcpTransport,
    endpoint: &Endpoint,
    sender: &DeviceId,
    code: &SessionCode,
    payload: TransferPayload,
) -> Result<(), WireError> {
    send_transfer(transport, endpoint, sender, code, &payload)?;
    println!(
        "Sent {} bytes. Check the receiver for save status.",
        payload.metadata.size
    );
    Ok(())
}

fn receive(
    transport: &TcpTransport,
    endpoint: &Endpoint,
    policy: &PeerPolicy,
    path: &Path,
) -> Result<(), WireError> {
    if path.file_name().is_none() {
        return Err(WireError::InvalidInput(
            "expected an output filename".into(),
        ));
    }
    match path.symlink_metadata() {
        Ok(_) => return Err(WireError::InvalidInput("output already exists".into())),
        Err(e) if e.kind() == io::ErrorKind::NotFound => {}
        Err(e) => return Err(e.into()),
    }
    if !path
        .parent()
        .is_some_and(|p| p.as_os_str().is_empty() || p.is_dir())
    {
        return Err(WireError::InvalidInput("missing output directory".into()));
    }

    let listener = transport.listen(endpoint)?;
    let bound = listener
        .local_endpoint()
        .ok_or_else(|| io::Error::other("missing local port"))?;
    println!("Listening on port {}", bound.port);
    io::stdout().flush()?;
    let received = receive_transfer(&*listener, &DeviceId::new("receiver")?, policy)?;
    if received.metadata.kind == TransferKind::Text {
        received.text()?;
    }

    // create_new also guards against a file appearing while waiting for the sender.
    let mut options = OpenOptions::new();
    options.create_new(true).write(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut output = options.open(path)?;
    output.write_all(&received.bytes)?;
    output.sync_all()?;
    println!("Saved {} bytes. SHA-256 verified.", received.bytes.len());
    Ok(())
}

fn self_test(transport: TcpTransport) -> Result<(), WireError> {
    let listener = transport.listen(&Endpoint::ephemeral(Ipv4Addr::LOCALHOST.into()))?;
    let endpoint = listener
        .local_endpoint()
        .ok_or_else(|| io::Error::other("missing local port"))?;
    let sender = DeviceId::new("loopback")?;
    // Synthetic data used only by this in-process test.
    let code = SessionCode::from_bytes(RandomState::new().hash_one(endpoint.port).to_ne_bytes())?;
    let policy = policy(code.clone(), sender.clone())?;
    let payload = TransferPayload::text("test.txt", "LSET loopback")?;
    let receiver =
        thread::spawn(move || receive_transfer(&*listener, &DeviceId::new("receiver")?, &policy));
    send_transfer(&transport, &endpoint, &sender, &code, &payload)?;
    let received = receiver
        .join()
        .map_err(|_| io::Error::other("receiver thread failed"))??;
    if received.sender != sender
        || received.metadata != payload.metadata
        || received.bytes != payload.bytes
    {
        return Err(WireError::IntegrityMismatch);
    }
    println!("Self-test passed: LSET v1 TCP loopback and SHA-256.");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ephemeral_port_requires_listen_mode() {
        let local = OsString::from("localhost:0");
        let endpoint = parse_endpoint(&local, true).unwrap();
        assert!(endpoint.address.is_loopback());
        assert_eq!(endpoint.port, 0);
        assert!(parse_endpoint(&local, false).is_err());
        assert!(parse_endpoint(&OsString::from("localhost:65536"), true).is_err());
    }

    #[test]
    fn no_wildcard_listeners() {
        for address in [Ipv4Addr::UNSPECIFIED, Ipv4Addr::BROADCAST] {
            let arg = OsString::from(SocketAddr::new(address.into(), 0).to_string());
            assert!(parse_endpoint(&arg, true).is_err());
        }
        assert!(parse_endpoint(&OsString::from("[::]:0"), true).is_err());
    }

    #[test]
    fn discovery_ignores_malformed_and_overlong_packets() {
        assert!(parse_discovery_packet(b"wrong").is_none());
        assert!(parse_discovery_packet(b"LSET-DISCOVERY-V1\0broken").is_none());
        assert!(parse_discovery_packet(b"LSET-DISCOVERY-V1\0node:0").is_none());
        assert!(parse_discovery_packet(&vec![b'x'; 513]).is_none());
        let packet = b"LSET-DISCOVERY-V1\0synthetic-node:4242";
        let (node, port) = parse_discovery_packet(packet).expect("valid fixture");
        assert_eq!(node.as_str(), "synthetic-node");
        assert_eq!(port, 4242);
    }

    #[test]
    fn announce_rejects_wildcard_source() {
        let result = announce(
            &OsString::from("localhost:1"),
            &OsString::from("synthetic-node"),
            &OsString::from("4242"),
            Some(&OsString::from("0.0.0.0")),
        );
        assert!(result.is_err());
    }
}
