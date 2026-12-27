use std::io;
use std::net::{IpAddr, SocketAddr, TcpListener, TcpStream};
use std::time::Duration;

/// An endpoint resolved by a discovery layer or EasyTier control plane.
///
/// `address` may be a LAN address or an EasyTier virtual address. The core
/// never embeds a network address or a network secret.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Endpoint {
    pub address: IpAddr,
    pub port: u16,
}

impl Endpoint {
    pub fn new(address: IpAddr, port: u16) -> io::Result<Self> {
        if port == 0 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "port must be non-zero",
            ));
        }
        Ok(Self { address, port })
    }

    /// Construct an endpoint whose port will be selected by the operating
    /// system when it is passed to `listen`.
    pub fn ephemeral(address: IpAddr) -> Self {
        Self { address, port: 0 }
    }

    fn socket_addr(&self) -> SocketAddr {
        SocketAddr::new(self.address, self.port)
    }
}

/// A byte stream supplied by an overlay implementation.
pub trait OverlayStream: std::io::Read + std::io::Write + Send {}
impl<T: std::io::Read + std::io::Write + Send> OverlayStream for T {}

/// Listener counterpart to [`OverlayTransport`].
pub trait OverlayListener: Send {
    fn accept(&self) -> io::Result<Box<dyn OverlayStream>>;
    fn local_endpoint(&self) -> Option<Endpoint> {
        None
    }
}

/// Integration boundary for EasyTier or another network provider.
///
/// An EasyTier adapter should map its virtual peer address to this interface.
/// Discovery, route setup, and key management stay outside the protocol crate.
pub trait OverlayTransport: Send + Sync {
    fn connect(&self, endpoint: &Endpoint) -> io::Result<Box<dyn OverlayStream>>;
    fn listen(&self, endpoint: &Endpoint) -> io::Result<Box<dyn OverlayListener>>;
}

/// TCP implementation used for local development and loopback tests.
#[derive(Clone, Debug)]
pub struct LoopbackTransport {
    connect_timeout: Duration,
}

impl Default for LoopbackTransport {
    fn default() -> Self {
        Self {
            connect_timeout: Duration::from_secs(5),
        }
    }
}

impl LoopbackTransport {
    pub fn with_connect_timeout(connect_timeout: Duration) -> Self {
        Self { connect_timeout }
    }
}

impl OverlayTransport for LoopbackTransport {
    fn connect(&self, endpoint: &Endpoint) -> io::Result<Box<dyn OverlayStream>> {
        let stream = TcpStream::connect_timeout(&endpoint.socket_addr(), self.connect_timeout)?;
        stream.set_nodelay(true)?;
        Ok(Box::new(stream))
    }

    fn listen(&self, endpoint: &Endpoint) -> io::Result<Box<dyn OverlayListener>> {
        let listener = TcpListener::bind(endpoint.socket_addr())?;
        listener.set_nonblocking(false)?;
        Ok(Box::new(LoopbackListener { listener }))
    }
}

pub struct LoopbackListener {
    listener: TcpListener,
}

impl OverlayListener for LoopbackListener {
    fn accept(&self) -> io::Result<Box<dyn OverlayStream>> {
        let (stream, _) = self.listener.accept()?;
        stream.set_nodelay(true)?;
        Ok(Box::new(stream))
    }

    fn local_endpoint(&self) -> Option<Endpoint> {
        let address = self.listener.local_addr().ok()?;
        Some(Endpoint {
            address: address.ip(),
            port: address.port(),
        })
    }
}
