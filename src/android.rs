//! One foreground text transfer. Never surface raw I/O errors, peer input or credentials in errors.
use crate::{
    parse_endpoint, receive_transfer, send_transfer, DeviceId, Endpoint, OverlayTransport,
    PeerPolicy, SessionCode, TcpTransport, TransferKind, TransferPayload, WireError,
};
use std::io::ErrorKind;
use std::time::Duration;

const MAX_TEXT: usize = 64 * 1024;
type Status<T> = Result<T, &'static str>;

fn message(error: WireError) -> &'static str {
    match error {
        WireError::Unauthorized => "认证失败，请检查发送端 ID 和会话码",
        WireError::PolicyDenied(_) => "接收超出 64 KiB 限制",
        WireError::IntegrityMismatch => "完整性校验失败",
        WireError::Protocol(_) => "LSET v1 协议或文本格式错误",
        WireError::InvalidInput(_) => "输入格式无效",
        WireError::Io(e) => match e.kind() {
            ErrorKind::TimedOut | ErrorKind::WouldBlock => "等待超时，请重试",
            ErrorKind::AddrInUse => "本机端口已被占用",
            ErrorKind::AddrNotAvailable => "本机地址不可用",
            ErrorKind::ConnectionRefused => "连接被拒绝，请先启动接收端",
            _ => "网络连接失败或中断",
        },
    }
}

fn transfer(
    address: String,
    sender: String,
    mut secret: Vec<u8>,
    text: Option<String>,
) -> Status<String> {
    let code = SessionCode::from_bytes(&secret);
    secret.fill(0);
    let code = code.map_err(|_| "会话码须为 8–256 个 UTF-8 字节")?;
    // Both modes require a known port so the other side can connect.
    let endpoint = parse_endpoint(address.trim(), false).map_err(|_| "请填写具体 IP 和非零端口")?;
    let sender =
        DeviceId::new(sender.trim()).map_err(|_| "发送端 ID 无效，最多 128 个 UTF-8 字节")?;
    let transport = TcpTransport::default()
        .with_accept_timeout(Duration::from_secs(30))
        .with_io_timeout(Duration::from_secs(10));
    match text {
        Some(text) => {
            if text.is_empty() || text.len() > MAX_TEXT {
                return Err("请填写 1–65536 个 UTF-8 字节的文本");
            }
            let payload = TransferPayload::text("text.txt", text).map_err(message)?;
            send_transfer(&transport, &endpoint, &sender, &code, &payload).map_err(message)?;
            Ok("已发送，LSET v1 无接收回执".into())
        }
        None => receive(&transport, &endpoint, sender, code),
    }
}

fn receive(
    transport: &TcpTransport,
    endpoint: &Endpoint,
    sender: DeviceId,
    code: SessionCode,
) -> Status<String> {
    let mut policy = PeerPolicy::new(code, MAX_TEXT as u64).map_err(message)?;
    policy.allow_device(sender);
    let listener = transport.listen(endpoint).map_err(|e| message(e.into()))?;
    let receiver = DeviceId::new("android").map_err(message)?;
    let received = receive_transfer(&*listener, &receiver, &policy).map_err(message)?;
    if received.metadata.kind != TransferKind::Text {
        return Err("仅支持接收文本，文件未保存");
    }
    Ok(format!(
        "已接收并校验 SHA-256\n{}",
        received.text().map_err(message)?
    ))
}

#[cfg(target_os = "android")]
mod jni {
    use super::*;
    use std::ffi::c_void;
    use std::ptr;

    type Object = *mut c_void;
    type Env = *mut *const Functions;

    // JNI specification, JNINativeInterface indices. JNI references and function
    // pointers each occupy one pointer slot on Android. Never retain a JNIEnv.
    #[repr(C)]
    struct Functions {
        before_new_string: [*const c_void; 163],
        new_string: unsafe extern "system" fn(Env, *const u16, i32) -> Object, // 163
        before_length: [*const c_void; 171 - 164],
        length: unsafe extern "system" fn(Env, Object) -> i32, // 171
        before_region: [*const c_void; 200 - 172],
        region: unsafe extern "system" fn(Env, Object, i32, i32, *mut i8), // 200
        before_check: [*const c_void; 228 - 201],
        exception_check: unsafe extern "system" fn(Env) -> u8, // 228
    }

    // Java passes standard UTF-8 byte arrays. Copy instead of pinning across socket I/O.
    unsafe fn bytes(env: Env, array: Object, limit: usize) -> Status<Vec<u8>> {
        if array.is_null() {
            return Err("输入缺失");
        }
        let api = &**env;
        let len = (api.length)(env, array);
        if len < 0 || len as usize > limit {
            return Err("输入超出字节限制");
        }
        let mut data = vec![0; len as usize];
        if len > 0 {
            (api.region)(env, array, 0, len, data.as_mut_ptr().cast());
            if (api.exception_check)(env) != 0 {
                return Err("读取输入失败");
            }
        }
        Ok(data)
    }

    unsafe fn string(env: Env, array: Object, limit: usize) -> Status<String> {
        String::from_utf8(bytes(env, array, limit)?).map_err(|_| "输入不是有效 UTF-8")
    }

    unsafe fn reply(
        env: Env,
        action: impl FnOnce() -> Status<String> + std::panic::UnwindSafe,
    ) -> Object {
        let result = std::panic::catch_unwind(action).unwrap_or(Err("原生库执行失败"));
        let api = &**env;
        if (api.exception_check)(env) != 0 {
            return ptr::null_mut();
        }
        let value = result.as_deref().unwrap_or_else(|err| *err);
        // NewString consumes UTF-16, preserving embedded NULs and supplementary characters.
        let utf16: Vec<_> = value.encode_utf16().collect();
        (api.new_string)(env, utf16.as_ptr(), utf16.len() as i32)
    }

    #[no_mangle]
    unsafe extern "system" fn Java_dev_localsend_easytier_app_MainActivity_nativeVersion(
        env: Env,
        _: Object,
    ) -> Object {
        reply(env, || Ok(env!("CARGO_PKG_VERSION").into()))
    }

    #[no_mangle]
    unsafe extern "system" fn Java_dev_localsend_easytier_app_MainActivity_nativeSelfTest(
        env: Env,
        _: Object,
    ) -> Object {
        reply(env, || {
            crate::self_test().map_err(message)?;
            Ok("自检通过 · LSET v1 TCP 回环与 SHA-256".into())
        })
    }

    #[no_mangle]
    unsafe extern "system" fn Java_dev_localsend_easytier_app_MainActivity_nativeSendText(
        env: Env,
        _: Object,
        address: Object,
        sender: Object,
        code: Object,
        text: Object,
    ) -> Object {
        reply(env, || {
            transfer(
                string(env, address, 128)?,
                string(env, sender, 128)?,
                bytes(env, code, 256)?,
                Some(string(env, text, MAX_TEXT)?),
            )
        })
    }

    #[no_mangle]
    unsafe extern "system" fn Java_dev_localsend_easytier_app_MainActivity_nativeReceive(
        env: Env,
        _: Object,
        address: Object,
        sender: Object,
        code: Object,
    ) -> Object {
        reply(env, || {
            transfer(
                string(env, address, 128)?,
                string(env, sender, 128)?,
                bytes(env, code, 256)?,
                None,
            )
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::Ipv4Addr;

    #[test]
    fn android_self_test() {
        crate::self_test().unwrap();
    }

    #[test]
    fn invalid_inputs_fail_before_network_io() {
        let address = "localhost:0".to_owned();
        let sender = "test".to_owned();
        assert!(transfer(address.clone(), sender.clone(), Vec::new(), None).is_err());
        assert!(transfer(address, sender, vec![0; 8], Some("test".into())).is_err());
    }

    #[test]
    fn idle_receiver_times_out() {
        let transport = TcpTransport::default().with_accept_timeout(Duration::from_millis(10));
        let endpoint = Endpoint::ephemeral(Ipv4Addr::LOCALHOST.into());
        let err = receive(
            &transport,
            &endpoint,
            DeviceId::new("test").unwrap(),
            SessionCode::from_bytes([0; 8]).unwrap(),
        )
        .unwrap_err();
        assert_eq!(err, message(WireError::Io(ErrorKind::TimedOut.into())));
    }
}
