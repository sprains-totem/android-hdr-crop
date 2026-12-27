//! Secure, dependency-light protocol primitives for a LocalSend + EasyTier client.
//!
//! The crate deliberately does not bring an EasyTier implementation into the
//! core. `OverlayTransport` is the integration boundary. The included
//! `LoopbackTransport` makes the protocol testable in a container and can be
//! replaced by an EasyTier-backed adapter in a platform shell.

mod protocol;
mod sha256;
mod transport;

pub use protocol::{
    receive_transfer, send_transfer, DeviceId, PeerPolicy, ReceivedTransfer, SessionCode,
    TransferKind, TransferMetadata, TransferPayload, WireError,
};
pub use transport::{
    Endpoint, LoopbackListener, LoopbackTransport, OverlayListener, OverlayTransport, TcpTransport,
};

/// Protocol version used by the MVP wire framing.
pub const PROTOCOL_VERSION: u8 = 1;
