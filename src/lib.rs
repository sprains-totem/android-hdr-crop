//! Secure, dependency-light protocol primitives for a LocalSend + EasyTier client.
//!
//! The crate deliberately does not bring an EasyTier implementation into the
//! core. `OverlayTransport` is the integration boundary. The included
//! `LoopbackTransport` makes the protocol testable in a container and can be
//! replaced by an EasyTier-backed adapter in a platform shell.

#[cfg(any(target_os = "android", test))]
mod android;
mod protocol;
mod sha256;
mod transport;

use std::hash::{BuildHasher, RandomState};
use std::io;
use std::net::{IpAddr, Ipv4Addr, SocketAddr};
use std::time::Duration;

pub use protocol::{
    receive_transfer, send_transfer, DeviceId, PeerPolicy, ReceivedTransfer, SessionCode,
    TransferKind, TransferMetadata, TransferPayload, WireError,
};
pub use transport::{
    Endpoint, LoopbackListener, LoopbackTransport, OverlayListener, OverlayTransport, TcpTransport,
};

/// Protocol version used by the MVP wire framing.
pub const PROTOCOL_VERSION: u8 = 1;

/// Parse a specific peer or bind address. Only listeners may request an ephemeral port.
pub fn parse_endpoint(value: &str, listening: bool) -> Result<Endpoint, WireError> {
    let invalid =
        || WireError::InvalidInput("expected localhost:port or a specific IP:port".into());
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

/// Check SHA-256 against a known answer and exercise a complete LSET v1 TCP exchange.
pub fn self_test() -> Result<(), WireError> {
    const EMPTY_SHA256: [u8; 32] = [
        0xe3, 0xb0, 0xc4, 0x42, 0x98, 0xfc, 0x1c, 0x14, 0x9a, 0xfb, 0xf4, 0xc8, 0x99, 0x6f, 0xb9,
        0x24, 0x27, 0xae, 0x41, 0xe4, 0x64, 0x9b, 0x93, 0x4c, 0xa4, 0x95, 0x99, 0x1b, 0x78, 0x52,
        0xb8, 0x55,
    ];
    if PROTOCOL_VERSION != 1 || sha256::digest(b"") != EMPTY_SHA256 {
        return Err(WireError::IntegrityMismatch);
    }
    let transport = TcpTransport::default()
        .with_accept_timeout(Duration::from_secs(5))
        .with_io_timeout(Duration::from_secs(5));
    let listener = transport.listen(&Endpoint::ephemeral(Ipv4Addr::LOCALHOST.into()))?;
    let endpoint = listener
        .local_endpoint()
        .ok_or_else(|| io::Error::other("missing local port"))?;
    let sender = DeviceId::new("loopback")?;
    // Synthetic data used only by this in-process test.
    let code = SessionCode::from_bytes(RandomState::new().hash_one(endpoint.port).to_ne_bytes())?;
    let mut policy = PeerPolicy::new(code.clone(), 1024)?;
    policy.allow_device(sender.clone());
    let payload = TransferPayload::text("test.txt", "LSET loopback")?;
    let receiver = std::thread::Builder::new()
        .spawn(move || receive_transfer(&*listener, &DeviceId::new("receiver")?, &policy))?;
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
    Ok(())
}
