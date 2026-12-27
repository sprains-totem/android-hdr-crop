use crate::sha256::{constant_time_eq, digest};
use crate::transport::{Endpoint, OverlayListener, OverlayTransport};
use crate::PROTOCOL_VERSION;
use std::collections::BTreeSet;
use std::fmt;
use std::io::{self, Read};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

const MAGIC: [u8; 4] = *b"LSET";
const MAX_FRAME_SIZE: usize = 1024 * 1024;
const MAX_NAME_BYTES: usize = 255;
const MAX_MIME_BYTES: usize = 127;
const MAX_DEVICE_ID_BYTES: usize = 128;
const MAX_TRANSFER_HARD_LIMIT: u64 = 256 * 1024 * 1024;
const DATA_CHUNK_SIZE: usize = 64 * 1024;
const HELLO: u8 = 1;
const CHALLENGE: u8 = 2;
const OFFER: u8 = 3;
const DATA: u8 = 4;
const COMPLETE: u8 = 5;
const ERROR: u8 = 255;
static NONCE_COUNTER: AtomicU64 = AtomicU64::new(1);

#[derive(Debug)]
pub enum WireError {
    Io(io::Error),
    InvalidInput(String),
    Protocol(String),
    Unauthorized,
    PolicyDenied(String),
    IntegrityMismatch,
}

impl fmt::Display for WireError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(error) => write!(f, "I/O error: {error}"),
            Self::InvalidInput(message) => write!(f, "invalid input: {message}"),
            Self::Protocol(message) => write!(f, "protocol error: {message}"),
            Self::Unauthorized => write!(f, "peer authentication failed"),
            Self::PolicyDenied(message) => write!(f, "transfer denied by policy: {message}"),
            Self::IntegrityMismatch => write!(f, "transfer digest mismatch"),
        }
    }
}

impl std::error::Error for WireError {}
impl From<io::Error> for WireError {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}

#[derive(Clone, Eq, PartialEq, Ord, PartialOrd, Hash)]
pub struct DeviceId(String);

impl DeviceId {
    pub fn new(value: impl Into<String>) -> Result<Self, WireError> {
        let value = value.into();
        if value.is_empty()
            || value.len() > MAX_DEVICE_ID_BYTES
            || value.chars().any(|c| c.is_control())
        {
            return Err(WireError::InvalidInput(
                "device id is empty, too long, or contains control characters".into(),
            ));
        }
        Ok(Self(value))
    }

    pub fn as_str(&self) -> &str {
        &self.0
    }
}

impl fmt::Debug for DeviceId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_tuple("DeviceId").field(&self.0).finish()
    }
}
impl fmt::Display for DeviceId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

#[derive(Clone)]
pub struct SessionCode(Vec<u8>);

impl SessionCode {
    pub fn from_bytes(value: impl AsRef<[u8]>) -> Result<Self, WireError> {
        let value = value.as_ref();
        if value.len() < 8 || value.len() > 256 {
            return Err(WireError::InvalidInput(
                "session code length must be between 8 and 256 bytes".into(),
            ));
        }
        Ok(Self(value.to_vec()))
    }
}

impl fmt::Debug for SessionCode {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("SessionCode")
            .field("len", &self.0.len())
            .finish()
    }
}

#[derive(Clone, Debug)]
pub struct PeerPolicy {
    session_code: SessionCode,
    max_transfer_bytes: u64,
    allowed_devices: BTreeSet<DeviceId>,
}

impl PeerPolicy {
    pub fn new(session_code: SessionCode, max_transfer_bytes: u64) -> Result<Self, WireError> {
        if max_transfer_bytes == 0 || max_transfer_bytes > MAX_TRANSFER_HARD_LIMIT {
            return Err(WireError::InvalidInput(format!(
                "transfer limit must be between 1 and {MAX_TRANSFER_HARD_LIMIT} bytes"
            )));
        }
        Ok(Self {
            session_code,
            max_transfer_bytes,
            allowed_devices: BTreeSet::new(),
        })
    }

    pub fn allow_device(&mut self, device: DeviceId) {
        self.allowed_devices.insert(device);
    }
    pub fn max_transfer_bytes(&self) -> u64 {
        self.max_transfer_bytes
    }
    pub fn is_allowed(&self, device: &DeviceId) -> bool {
        self.allowed_devices.contains(device)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum TransferKind {
    Text = 1,
    File = 2,
}

impl TransferKind {
    fn from_wire(value: u8) -> Result<Self, WireError> {
        match value {
            1 => Ok(Self::Text),
            2 => Ok(Self::File),
            _ => Err(WireError::Protocol("unknown transfer kind".into())),
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct TransferMetadata {
    pub kind: TransferKind,
    pub name: String,
    pub mime: String,
    pub size: u64,
    pub sha256: [u8; 32],
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct TransferPayload {
    pub metadata: TransferMetadata,
    pub bytes: Vec<u8>,
}

impl TransferPayload {
    pub fn new(
        kind: TransferKind,
        name: impl Into<String>,
        mime: impl Into<String>,
        bytes: Vec<u8>,
    ) -> Result<Self, WireError> {
        let name = sanitize_file_name(&name.into())?;
        let mime = mime.into();
        if mime.is_empty() || mime.len() > MAX_MIME_BYTES || mime.chars().any(|c| c.is_control()) {
            return Err(WireError::InvalidInput(
                "MIME type is empty, too long, or contains control characters".into(),
            ));
        }
        let size = u64::try_from(bytes.len())
            .map_err(|_| WireError::InvalidInput("payload is too large".into()))?;
        Ok(Self {
            metadata: TransferMetadata {
                kind,
                name,
                mime,
                size,
                sha256: digest(&bytes),
            },
            bytes,
        })
    }

    pub fn text(name: impl Into<String>, text: impl Into<String>) -> Result<Self, WireError> {
        Self::new(
            TransferKind::Text,
            name,
            "text/plain; charset=utf-8",
            text.into().into_bytes(),
        )
    }

    pub fn file(
        name: impl Into<String>,
        mime: impl Into<String>,
        bytes: Vec<u8>,
    ) -> Result<Self, WireError> {
        Self::new(TransferKind::File, name, mime, bytes)
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ReceivedTransfer {
    pub sender: DeviceId,
    pub metadata: TransferMetadata,
    pub bytes: Vec<u8>,
}

impl ReceivedTransfer {
    pub fn text(&self) -> Result<&str, WireError> {
        std::str::from_utf8(&self.bytes)
            .map_err(|_| WireError::Protocol("text payload is not valid UTF-8".into()))
    }
}

/// Authenticate and send one text or file payload over an overlay endpoint.
pub fn send_transfer(
    transport: &dyn OverlayTransport,
    endpoint: &Endpoint,
    sender: &DeviceId,
    code: &SessionCode,
    payload: &TransferPayload,
) -> Result<(), WireError> {
    if payload.bytes.len() > MAX_FRAME_SIZE * 4096 {
        return Err(WireError::InvalidInput(
            "payload exceeds the protocol hard limit".into(),
        ));
    }
    let mut stream = transport.connect(endpoint)?;
    let client_nonce = fresh_nonce();
    let mut hello = Vec::new();
    put_string(&mut hello, sender.as_str(), MAX_DEVICE_ID_BYTES)?;
    hello.extend_from_slice(&client_nonce);
    hello.extend_from_slice(&auth_tag(code, sender, &client_nonce, None));
    write_frame(&mut stream, HELLO, &hello)?;

    let (kind, challenge) = read_frame(&mut stream)?;
    if kind == ERROR {
        return Err(WireError::Unauthorized);
    }
    if kind != CHALLENGE || challenge.len() != 64 {
        return Err(WireError::Protocol(
            "invalid authentication challenge".into(),
        ));
    }
    let server_nonce: [u8; 32] = challenge[..32].try_into().expect("challenge nonce");
    let expected = auth_tag(code, sender, &client_nonce, Some(&server_nonce));
    if !constant_time_eq(&challenge[32..], &expected) {
        return Err(WireError::Unauthorized);
    }

    let mut offer = Vec::new();
    offer.push(payload.metadata.kind as u8);
    put_string(&mut offer, &payload.metadata.name, MAX_NAME_BYTES)?;
    put_string(&mut offer, &payload.metadata.mime, MAX_MIME_BYTES)?;
    offer.extend_from_slice(&payload.metadata.size.to_be_bytes());
    offer.extend_from_slice(&payload.metadata.sha256);
    write_frame(&mut stream, OFFER, &offer)?;
    for chunk in payload.bytes.chunks(DATA_CHUNK_SIZE) {
        write_frame(&mut stream, DATA, chunk)?;
    }
    write_frame(&mut stream, COMPLETE, &[])?;
    Ok(())
}

/// Authenticate one incoming stream and receive exactly one payload.
pub fn receive_transfer(
    listener: &dyn OverlayListener,
    _receiver: &DeviceId,
    policy: &PeerPolicy,
) -> Result<ReceivedTransfer, WireError> {
    let mut stream = listener.accept()?;
    let (kind, hello) = read_frame(&mut stream)?;
    if kind != HELLO {
        return Err(WireError::Protocol("expected authentication hello".into()));
    }
    let (sender, client_nonce, supplied_tag) = parse_hello(&hello)?;
    if !policy.is_allowed(&sender) {
        let _ = write_frame(&mut stream, ERROR, &[]);
        return Err(WireError::Unauthorized);
    }
    let expected = auth_tag(&policy.session_code, &sender, &client_nonce, None);
    if !constant_time_eq(&supplied_tag, &expected) {
        let _ = write_frame(&mut stream, ERROR, &[]);
        return Err(WireError::Unauthorized);
    }
    let server_nonce = fresh_nonce();
    let mut challenge = Vec::with_capacity(64);
    challenge.extend_from_slice(&server_nonce);
    challenge.extend_from_slice(&auth_tag(
        &policy.session_code,
        &sender,
        &client_nonce,
        Some(&server_nonce),
    ));
    write_frame(&mut stream, CHALLENGE, &challenge)?;

    let (kind, offer) = read_frame(&mut stream)?;
    if kind != OFFER {
        return Err(WireError::Protocol("expected transfer offer".into()));
    }
    let metadata = parse_offer(&offer)?;
    if metadata.size > policy.max_transfer_bytes {
        return Err(WireError::PolicyDenied(
            "payload exceeds configured size limit".into(),
        ));
    }
    let capacity = usize::try_from(metadata.size).map_err(|_| {
        WireError::PolicyDenied("payload is not representable on this platform".into())
    })?;
    let mut bytes = Vec::with_capacity(capacity);
    loop {
        let (kind, chunk) = read_frame(&mut stream)?;
        match kind {
            DATA => {
                let next_len = (bytes.len() as u64).saturating_add(chunk.len() as u64);
                if next_len > metadata.size {
                    return Err(WireError::Protocol(
                        "received more bytes than offered".into(),
                    ));
                }
                bytes.extend_from_slice(&chunk);
            }
            COMPLETE => break,
            _ => {
                return Err(WireError::Protocol(
                    "unexpected frame during transfer".into(),
                ))
            }
        }
    }
    if bytes.len() as u64 != metadata.size || digest(&bytes) != metadata.sha256 {
        return Err(WireError::IntegrityMismatch);
    }
    Ok(ReceivedTransfer {
        sender,
        metadata,
        bytes,
    })
}

fn parse_hello(input: &[u8]) -> Result<(DeviceId, [u8; 32], [u8; 32]), WireError> {
    let mut cursor = Cursor::new(input);
    let sender = DeviceId::new(cursor.string(MAX_DEVICE_ID_BYTES)?)?;
    let client_nonce = cursor.array::<32>()?;
    let supplied_tag = cursor.array::<32>()?;
    cursor.finish()?;
    Ok((sender, client_nonce, supplied_tag))
}

fn parse_offer(input: &[u8]) -> Result<TransferMetadata, WireError> {
    let mut cursor = Cursor::new(input);
    let kind = TransferKind::from_wire(cursor.byte()?)?;
    let name = sanitize_file_name(&cursor.string(MAX_NAME_BYTES)?)?;
    let mime = cursor.string(MAX_MIME_BYTES)?;
    if mime.is_empty() || mime.chars().any(|c| c.is_control()) {
        return Err(WireError::Protocol("invalid MIME type".into()));
    }
    let size = cursor.u64()?;
    let sha256 = cursor.array::<32>()?;
    cursor.finish()?;
    Ok(TransferMetadata {
        kind,
        name,
        mime,
        size,
        sha256,
    })
}

fn sanitize_file_name(name: &str) -> Result<String, WireError> {
    let windows_drive_path = name.as_bytes().get(1) == Some(&b':')
        && name.as_bytes().first().is_some_and(u8::is_ascii_alphabetic);
    if name.is_empty()
        || name.len() > MAX_NAME_BYTES
        || name == "."
        || name == ".."
        || name.starts_with('/')
        || name.starts_with('\\')
        || windows_drive_path
        || name.contains('/')
        || name.contains('\\')
        || name.chars().any(|c| c.is_control())
    {
        return Err(WireError::InvalidInput(
            "file name must be a single safe path component".into(),
        ));
    }
    Ok(name.to_owned())
}

fn auth_tag(
    code: &SessionCode,
    sender: &DeviceId,
    client_nonce: &[u8; 32],
    server_nonce: Option<&[u8; 32]>,
) -> [u8; 32] {
    let mut input = b"LSET-AUTH-v1".to_vec();
    put_bytes_for_auth(&mut input, &code.0);
    put_bytes_for_auth(&mut input, sender.as_str().as_bytes());
    put_bytes_for_auth(&mut input, client_nonce);
    if let Some(nonce) = server_nonce {
        put_bytes_for_auth(&mut input, nonce);
    }
    digest(&input)
}

fn put_bytes_for_auth(output: &mut Vec<u8>, bytes: &[u8]) {
    output.extend_from_slice(&(bytes.len() as u32).to_be_bytes());
    output.extend_from_slice(bytes);
}

fn fresh_nonce() -> [u8; 32] {
    #[cfg(unix)]
    {
        if let Ok(mut random) = std::fs::File::open("/dev/urandom") {
            let mut nonce = [0u8; 32];
            if random.read_exact(&mut nonce).is_ok() {
                return nonce;
            }
        }
    }
    let counter = NONCE_COUNTER.fetch_add(1, Ordering::Relaxed);
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default();
    let mut seed = Vec::new();
    seed.extend_from_slice(&now.as_nanos().to_be_bytes());
    seed.extend_from_slice(&counter.to_be_bytes());
    digest(&seed)
}

fn write_frame(
    stream: &mut dyn crate::transport::OverlayStream,
    kind: u8,
    payload: &[u8],
) -> Result<(), WireError> {
    if payload.len() > MAX_FRAME_SIZE {
        return Err(WireError::Protocol("frame exceeds maximum size".into()));
    }
    stream.write_all(&MAGIC)?;
    stream.write_all(&[PROTOCOL_VERSION, kind])?;
    stream.write_all(&(payload.len() as u32).to_be_bytes())?;
    stream.write_all(payload)?;
    stream.flush()?;
    Ok(())
}

fn read_frame(
    stream: &mut dyn crate::transport::OverlayStream,
) -> Result<(u8, Vec<u8>), WireError> {
    let mut magic = [0u8; 4];
    stream.read_exact(&mut magic)?;
    if magic != MAGIC {
        return Err(WireError::Protocol("invalid frame magic".into()));
    }
    let mut version_and_kind = [0u8; 2];
    stream.read_exact(&mut version_and_kind)?;
    if version_and_kind[0] != PROTOCOL_VERSION {
        return Err(WireError::Protocol("unsupported protocol version".into()));
    }
    let mut length = [0u8; 4];
    stream.read_exact(&mut length)?;
    let length = u32::from_be_bytes(length) as usize;
    if length > MAX_FRAME_SIZE {
        return Err(WireError::Protocol("frame exceeds maximum size".into()));
    }
    let mut payload = vec![0u8; length];
    stream.read_exact(&mut payload)?;
    Ok((version_and_kind[1], payload))
}

fn put_string(output: &mut Vec<u8>, value: &str, max: usize) -> Result<(), WireError> {
    if value.is_empty() || value.len() > max || value.chars().any(|c| c.is_control()) {
        return Err(WireError::InvalidInput(
            "string is empty, too long, or contains control characters".into(),
        ));
    }
    let length = u16::try_from(value.len())
        .map_err(|_| WireError::InvalidInput("string too long".into()))?;
    output.extend_from_slice(&length.to_be_bytes());
    output.extend_from_slice(value.as_bytes());
    Ok(())
}

struct Cursor<'a> {
    input: &'a [u8],
    offset: usize,
}
impl<'a> Cursor<'a> {
    fn new(input: &'a [u8]) -> Self {
        Self { input, offset: 0 }
    }
    fn take(&mut self, amount: usize) -> Result<&'a [u8], WireError> {
        let end = self
            .offset
            .checked_add(amount)
            .ok_or_else(|| WireError::Protocol("frame length overflow".into()))?;
        if end > self.input.len() {
            return Err(WireError::Protocol("truncated frame".into()));
        }
        let value = &self.input[self.offset..end];
        self.offset = end;
        Ok(value)
    }
    fn byte(&mut self) -> Result<u8, WireError> {
        Ok(self.take(1)?[0])
    }
    fn array<const N: usize>(&mut self) -> Result<[u8; N], WireError> {
        self.take(N)?
            .try_into()
            .map_err(|_| WireError::Protocol("invalid fixed field".into()))
    }
    fn u64(&mut self) -> Result<u64, WireError> {
        Ok(u64::from_be_bytes(self.array()?))
    }
    fn string(&mut self, max: usize) -> Result<String, WireError> {
        let length = u16::from_be_bytes(self.array()?) as usize;
        if length > max {
            return Err(WireError::Protocol("string exceeds maximum length".into()));
        }
        let bytes = self.take(length)?;
        String::from_utf8(bytes.to_vec())
            .map_err(|_| WireError::Protocol("string is not valid UTF-8".into()))
    }
    fn finish(self) -> Result<(), WireError> {
        if self.offset == self.input.len() {
            Ok(())
        } else {
            Err(WireError::Protocol("trailing bytes in frame".into()))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::transport::{Endpoint, LoopbackTransport, OverlayTransport};
    use std::io::Cursor;
    use std::net::{IpAddr, Ipv4Addr};
    use std::thread;

    fn device(name: &str) -> DeviceId {
        DeviceId::new(name).expect("test device id")
    }
    fn code(value: &[u8]) -> SessionCode {
        SessionCode::from_bytes(value).expect("test session code")
    }

    #[test]
    fn sha256_matches_standard_vector() {
        assert_eq!(
            digest(b"abc"),
            [
                0xba, 0x78, 0x16, 0xbf, 0x8f, 0x01, 0xcf, 0xea, 0x41, 0x41, 0x40, 0xde, 0x5d, 0xae,
                0x22, 0x23, 0xb0, 0x03, 0x61, 0xa3, 0x96, 0x17, 0x7a, 0x9c, 0xb4, 0x10, 0xff, 0x61,
                0xf2, 0x00, 0x15, 0xad,
            ]
        );
    }

    #[test]
    fn loopback_file_transfer_authenticates_and_preserves_bytes() {
        let transport = LoopbackTransport::default();
        let listener = transport
            .listen(&Endpoint::ephemeral(IpAddr::V4(Ipv4Addr::LOCALHOST)))
            .expect("listen");
        let endpoint = listener.local_endpoint().expect("ephemeral endpoint");
        let sender = device("desktop-a");
        let receiver = device("desktop-b");
        let session = code(b"container-test-code");
        let mut policy = PeerPolicy::new(session.clone(), 1024 * 1024).expect("policy");
        policy.allow_device(sender.clone());
        let payload = TransferPayload::file(
            "notes.bin",
            "application/octet-stream",
            (0u8..=255).collect(),
        )
        .expect("payload");

        let server = thread::spawn(move || receive_transfer(&*listener, &receiver, &policy));
        send_transfer(&transport, &endpoint, &sender, &session, &payload).expect("send");
        let received = server.join().expect("server thread").expect("receive");
        assert_eq!(received.sender, sender);
        assert_eq!(received.metadata, payload.metadata);
        assert_eq!(received.bytes, payload.bytes);
    }

    #[test]
    fn loopback_text_transfer_round_trips_utf8() {
        let transport = LoopbackTransport::default();
        let listener = transport
            .listen(&Endpoint::ephemeral(IpAddr::V4(Ipv4Addr::LOCALHOST)))
            .expect("listen");
        let endpoint = listener.local_endpoint().expect("ephemeral endpoint");
        let sender = device("phone-a");
        let receiver = device("laptop-b");
        let session = code(b"another-test-code");
        let mut policy = PeerPolicy::new(session.clone(), 1024).expect("policy");
        policy.allow_device(sender.clone());
        let payload =
            TransferPayload::text("clipboard.txt", "跨设备文本\nround trip").expect("payload");

        let server = thread::spawn(move || receive_transfer(&*listener, &receiver, &policy));
        send_transfer(&transport, &endpoint, &sender, &session, &payload).expect("send");
        let received = server.join().expect("server thread").expect("receive");
        assert_eq!(received.text().expect("utf8"), "跨设备文本\nround trip");
        assert_eq!(received.metadata.kind, TransferKind::Text);
    }

    #[test]
    fn unauthorized_device_is_rejected() {
        let transport = LoopbackTransport::default();
        let listener = transport
            .listen(&Endpoint::ephemeral(IpAddr::V4(Ipv4Addr::LOCALHOST)))
            .expect("listen");
        let endpoint = listener.local_endpoint().expect("ephemeral endpoint");
        let sender = device("unpaired-device");
        let receiver = device("receiver");
        let session = code(b"auth-test-code");
        let policy = PeerPolicy::new(session.clone(), 1024).expect("policy");
        let payload = TransferPayload::text("rejected.txt", "should not arrive").expect("payload");

        let server = thread::spawn(move || receive_transfer(&*listener, &receiver, &policy));
        let result = send_transfer(&transport, &endpoint, &sender, &session, &payload);
        assert!(matches!(result, Err(WireError::Unauthorized)));
        assert!(matches!(
            server.join().expect("server thread"),
            Err(WireError::Unauthorized)
        ));
    }

    #[test]
    fn unsafe_file_names_are_rejected_before_network_use() {
        assert!(TransferPayload::file("../escape", "application/octet-stream", vec![1]).is_err());
        assert!(TransferPayload::file("folder/name", "application/octet-stream", vec![1]).is_err());
        assert!(TransferPayload::file("/absolute", "application/octet-stream", vec![1]).is_err());
        assert!(
            TransferPayload::file("C:\\absolute", "application/octet-stream", vec![1]).is_err()
        );
        assert!(TransferPayload::file("line\nfeed", "application/octet-stream", vec![1]).is_err());
        assert!(TransferPayload::file("文件 😀.bin", "application/octet-stream", vec![1]).is_ok());
        assert!(TransferPayload::file("", "application/octet-stream", vec![1]).is_err());
    }

    #[test]
    fn session_code_boundaries_are_deterministic() {
        assert!(SessionCode::from_bytes([0u8; 7]).is_err());
        assert!(SessionCode::from_bytes([0u8; 8]).is_ok());
        assert!(SessionCode::from_bytes([0u8; 256]).is_ok());
        assert!(SessionCode::from_bytes([0u8; 257]).is_err());
    }

    #[test]
    fn wire_frame_golden_vector_round_trips() {
        let mut stream = Cursor::new(Vec::new());
        write_frame(&mut stream, OFFER, &[0xaa, 0x00]).expect("write fixture");
        assert_eq!(stream.get_ref(), b"LSET\x01\x03\x00\x00\x00\x02\xaa\x00");
        stream.set_position(0);
        assert_eq!(
            read_frame(&mut stream).expect("read fixture"),
            (OFFER, vec![0xaa, 0x00])
        );
    }

    #[test]
    fn auth_golden_vector_is_stable_across_platforms() {
        let code = SessionCode::from_bytes(b"fixture-code").expect("code");
        let sender = device("fixture-sender");
        let client = [
            0u8, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23,
            24, 25, 26, 27, 28, 29, 30, 31,
        ];
        let server = [
            32u8, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52,
            53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63,
        ];
        assert_eq!(
            auth_tag(&code, &sender, &client, Some(&server)),
            [
                0x82, 0x39, 0x54, 0xc5, 0x45, 0xbb, 0x70, 0xbb, 0xf2, 0x96, 0x7f, 0x07, 0x9f, 0x6f,
                0x74, 0xc0, 0x01, 0xc1, 0x9c, 0x01, 0x2e, 0x96, 0xa2, 0xbe, 0x7e, 0x23, 0xbe, 0x09,
                0x52, 0x33, 0x60, 0x6c,
            ]
        );
    }

    #[test]
    fn truncated_and_oversized_frames_fail_without_large_allocation() {
        let mut truncated = Cursor::new(b"LSET\x01\x03\x00\x00\x00".to_vec());
        assert!(matches!(read_frame(&mut truncated), Err(WireError::Io(_))));
        let mut oversized = Cursor::new(b"LSET\x01\x03\x00\x10\x00\x01".to_vec());
        assert!(matches!(
            read_frame(&mut oversized),
            Err(WireError::Protocol(_))
        ));
    }
}
