use std::io;
use std::net::{IpAddr, SocketAddr, TcpListener, TcpStream};
use std::time::{Duration, Instant};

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

/// Direct TCP on the supplied address. No discovery or encryption.
#[derive(Clone, Debug)]
pub struct TcpTransport {
    connect_timeout: Duration,
    accept_timeout: Option<Duration>,
    io_timeout: Option<Duration>,
}

/// Compatibility name for existing loopback callers.
pub type LoopbackTransport = TcpTransport;

impl Default for TcpTransport {
    fn default() -> Self {
        Self {
            connect_timeout: Duration::from_secs(5),
            accept_timeout: None,
            io_timeout: None,
        }
    }
}

impl TcpTransport {
    pub fn with_connect_timeout(connect_timeout: Duration) -> Self {
        Self {
            connect_timeout,
            ..Self::default()
        }
    }

    /// Bound the initial wait for a peer. The CLI waits indefinitely by default.
    pub fn with_accept_timeout(mut self, timeout: Duration) -> Self {
        self.accept_timeout = Some(timeout);
        self
    }

    /// Applies to connected sockets independently of the initial wait.
    pub fn with_io_timeout(mut self, timeout: Duration) -> Self {
        self.io_timeout = Some(timeout);
        self
    }
}

fn configure(stream: TcpStream, timeout: Option<Duration>) -> io::Result<Box<dyn OverlayStream>> {
    stream.set_nodelay(true)?;
    stream.set_read_timeout(timeout)?;
    stream.set_write_timeout(timeout)?;
    Ok(Box::new(stream))
}

impl OverlayTransport for TcpTransport {
    fn connect(&self, endpoint: &Endpoint) -> io::Result<Box<dyn OverlayStream>> {
        let stream = TcpStream::connect_timeout(&endpoint.socket_addr(), self.connect_timeout)?;
        configure(stream, self.io_timeout)
    }

    fn listen(&self, endpoint: &Endpoint) -> io::Result<Box<dyn OverlayListener>> {
        let listener = TcpListener::bind(endpoint.socket_addr())?;
        listener.set_nonblocking(self.accept_timeout.is_some())?;
        Ok(Box::new(LoopbackListener {
            listener,
            accept_timeout: self.accept_timeout,
            io_timeout: self.io_timeout,
        }))
    }
}

pub struct LoopbackListener {
    listener: TcpListener,
    accept_timeout: Option<Duration>,
    io_timeout: Option<Duration>,
}

impl OverlayListener for LoopbackListener {
    fn accept(&self) -> io::Result<Box<dyn OverlayStream>> {
        let start = Instant::now();
        loop {
            match self.listener.accept() {
                Ok((stream, _)) => {
                    if self.accept_timeout.is_some() {
                        stream.set_nonblocking(false)?;
                    }
                    return configure(stream, self.io_timeout);
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                    let Some(timeout) = self.accept_timeout else {
                        return Err(e);
                    };
                    let remaining = timeout.saturating_sub(start.elapsed());
                    if remaining.is_zero() {
                        return Err(io::ErrorKind::TimedOut.into());
                    }
                    std::thread::sleep(remaining.min(Duration::from_millis(25)));
                }
                Err(e) => return Err(e),
            }
        }
    }

    fn local_endpoint(&self) -> Option<Endpoint> {
        let address = self.listener.local_addr().ok()?;
        Some(Endpoint {
            address: address.ip(),
            port: address.port(),
        })
    }
}
