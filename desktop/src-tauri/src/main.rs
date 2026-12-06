use std::{
    env,
    error::Error,
    io::{self, BufRead, BufReader, Write},
    net::{Ipv4Addr, SocketAddrV4, TcpListener, TcpStream},
    os::{fd::AsRawFd, unix::process::CommandExt},
    path::PathBuf,
    process::{Child, Command, Stdio},
    thread,
    time::{Duration, Instant},
};

use tauri::{webview::NewWindowResponse, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent};

type BoxError = Box<dyn Error>;
const LOOPBACK: Ipv4Addr = Ipv4Addr::LOCALHOST;

struct Runtime(Child);

impl Drop for Runtime {
    fn drop(&mut self) {
        // Signal only the child we spawned. A short grace period allows SQLite to close.
        if self.0.try_wait().ok().flatten().is_none() {
            #[cfg(unix)]
            unsafe {
                libc::kill(self.0.id() as libc::pid_t, libc::SIGTERM);
            }
            let deadline = Instant::now() + Duration::from_secs(2);
            while Instant::now() < deadline {
                if self.0.try_wait().ok().flatten().is_some() {
                    return;
                }
                thread::sleep(Duration::from_millis(25));
            }
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }
}

fn token() -> Result<String, BoxError> {
    let mut bytes = [0_u8; 32];
    getrandom::fill(&mut bytes).map_err(|e| io::Error::other(e.to_string()))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn healthz(addr: SocketAddrV4) -> io::Result<bool> {
    let timeout = Some(Duration::from_millis(250));
    let mut stream = TcpStream::connect_timeout(&addr.into(), timeout.unwrap())?;
    stream.set_read_timeout(timeout)?;
    stream.set_write_timeout(timeout)?;
    write!(
        stream,
        "GET /healthz HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n\r\n"
    )?;
    let mut line = String::new();
    BufReader::new(stream).read_line(&mut line)?;
    Ok(line.starts_with("HTTP/1.1 200 ") || line.starts_with("HTTP/1.0 200 "))
}

fn is_same_origin(url: &tauri::Url, port: u16) -> bool {
    url.scheme() == "http"
        && url.host_str() == Some("127.0.0.1")
        && url.port() == Some(port)
        && url.username().is_empty()
        && url.password().is_none()
}

fn launch() -> Result<(Runtime, SocketAddrV4, String), BoxError> {
    let root = PathBuf::from(
        env::var_os("XIAOHE_APP_ROOT")
            .ok_or("请在仓库根目录按照 README 安装 Python 依赖，然后运行 sh desktop/launch.sh。")?,
    )
    .canonicalize()?;
    let python = root.join(".venv/bin/python");
    if !root.join("xiaohe/__main__.py").is_file() || !python.is_file() {
        return Err("找不到本项目的 Python 运行环境，请检查仓库及 .venv。".into());
    }

    let listener = TcpListener::bind((LOOPBACK, 0))?;
    let addr = SocketAddrV4::new(LOOPBACK, listener.local_addr()?.port());
    let secret = token()?;
    let fd = listener.as_raw_fd();
    let mut cmd = Command::new(python);
    cmd.arg("-m")
        .arg("xiaohe")
        .current_dir(root)
        .env_remove("PYTHONPATH")
        .env_remove("PYTHONHOME")
        .env("PYTHONNOUSERSITE", "1")
        .env("XIAOHE_PORT", addr.port().to_string())
        .env("XIAOHE_LISTEN_FD", fd.to_string())
        .env("XIAOHE_TOKEN", &secret)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::inherit());
    // Duplicate ownership across fork and clear CLOEXEC only in the child, so
    // there is never a gap in which another service could bind to this port.
    unsafe {
        cmd.pre_exec(move || {
            if libc::fcntl(fd, libc::F_SETFD, 0) == -1 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut runtime = Runtime(cmd.spawn()?);
    drop(listener);

    let deadline = Instant::now() + Duration::from_secs(25);
    while Instant::now() < deadline {
        if let Some(status) = runtime.0.try_wait()? {
            return Err(format!("本地 Python 服务启动失败（{status}）。请查看终端输出。").into());
        }
        if healthz(addr).unwrap_or(false) {
            return Ok((runtime, addr, secret));
        }
        thread::sleep(Duration::from_millis(50));
    }
    Err("本地 Python 服务启动超时，请查看终端输出。".into())
}

fn run() -> Result<(), BoxError> {
    let (runtime, addr, secret) = launch()?;
    let port = addr.port();
    let bootstrap = format!("http://{addr}/?launch_token={secret}").parse()?;
    let app = tauri::Builder::default()
        .setup(move |app| {
            WebviewWindowBuilder::new(app, "main", WebviewUrl::External(bootstrap))
                .title("小荷助手")
                .inner_size(1240.0, 800.0)
                .min_inner_size(700.0, 540.0)
                .incognito(true)
                .center()
                .on_navigation(move |url| is_same_origin(url, port))
                .on_new_window(|_, _| NewWindowResponse::Deny)
                .build()?;
            Ok(())
        })
        .build(tauri::generate_context!())?;
    let mut runtime = Some(runtime);
    app.run(move |handle, event| match event {
        RunEvent::WindowEvent {
            label,
            event: WindowEvent::Destroyed,
            ..
        } if label == "main" => {
            drop(runtime.take());
            handle.exit(0);
        }
        RunEvent::Exit => drop(runtime.take()),
        _ => (),
    });
    Ok(())
}

fn main() {
    if let Err(err) = run() {
        eprintln!("小荷助手启动失败: {err}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_exact_loopback_origin_is_allowed() {
        for (url, expected) in [
            ("http://127.0.0.1:46810/?test=1", true),
            ("http://127.0.0.1:46811/", false),
            ("http://localhost:46810/", false),
            ("https://127.0.0.1:46810/", false),
            ("http://127.0.0.1:46810@evil.invalid/", false),
            ("http://user@127.0.0.1:46810/", false),
            ("file:///tmp/index.html", false),
        ] {
            assert_eq!(
                is_same_origin(&url.parse().unwrap(), 46810),
                expected,
                "{url}"
            );
        }
    }

    #[test]
    fn tokens_are_distinct_and_url_safe() {
        let first = token().unwrap();
        assert_eq!(first.len(), 64);
        assert!(first.bytes().all(|b| b.is_ascii_hexdigit()));
        assert_ne!(first, token().unwrap());
    }
}
