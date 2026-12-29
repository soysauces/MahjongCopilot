//! Mahjong Copilot desktop shell.
//!
//! Responsibilities:
//! 1. Resolve and spawn the Python backend (bundled sidecar, `MC_BACKEND_CMD`, or the
//!    development virtualenv at `backend/.venv`).
//! 2. Wait until `GET /api/health` answers, then open the main window on the local UI.
//! 3. Terminate the backend process when the app exits (polite `/api/app/exit` first,
//!    then a hard kill as a fallback).
//!
//! The UI is served by the backend itself (`frontend/dist`), so the same UI can be opened
//! directly in a browser during development (`pnpm dev` + `python -m mahjong_copilot`).

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};

const DEFAULT_PORT: u16 = 8765;

/// Child handle of the backend managed by this shell.
struct BackendProcess(Mutex<Option<Child>>);

fn backend_port() -> u16 {
    std::env::var("MC_PORT")
        .ok()
        .and_then(|raw| raw.parse::<u16>().ok())
        .filter(|port| *port >= 1024)
        .unwrap_or(DEFAULT_PORT)
}

fn backend_args(port: u16) -> Vec<String> {
    vec![
        "--host".to_string(),
        "127.0.0.1".to_string(),
        "--port".to_string(),
        port.to_string(),
    ]
}

fn dev_python_candidates(backend_dir: &Path) -> Vec<PathBuf> {
    if cfg!(windows) {
        vec![
            backend_dir.join(".venv").join("Scripts").join("python.exe"),
            backend_dir.join(".venv").join("Scripts").join("pythonw.exe"),
        ]
    } else {
        vec![backend_dir.join(".venv").join("bin").join("python")]
    }
}

/// Walk upwards from `start` looking for `backend/.venv` (development checkout layout).
fn find_dev_backend(start: &Path) -> Option<(PathBuf, PathBuf)> {
    let mut current = Some(start.to_path_buf());
    while let Some(dir) = current {
        let backend_dir = dir.join("backend");
        if backend_dir.is_dir() {
            for python in dev_python_candidates(&backend_dir) {
                if python.is_file() {
                    return Some((python, backend_dir));
                }
            }
        }
        current = dir.parent().map(Path::to_path_buf);
    }
    None
}

fn sidecar_candidates() -> Vec<PathBuf> {
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(Path::to_path_buf))
        .unwrap_or_else(|| PathBuf::from("."));
    let names: &[&str] = if cfg!(windows) {
        &["mahjong-copilot-backend.exe", "mahjong-copilot.exe"]
    } else {
        &["mahjong-copilot-backend", "mahjong-copilot"]
    };
    let mut out: Vec<PathBuf> = names.iter().map(|name| exe_dir.join(name)).collect();
    let resource_dir = exe_dir.join("resources");
    out.extend(names.iter().map(|name| resource_dir.join(name)));
    out
}

/// Resolve the backend command: `MC_BACKEND_CMD` > bundled sidecar > dev virtualenv.
fn resolve_backend(port: u16) -> Option<(PathBuf, Vec<String>)> {
    if let Ok(custom) = std::env::var("MC_BACKEND_CMD") {
        let mut parts = custom.split_whitespace();
        if let Some(program) = parts.next() {
            let mut args: Vec<String> = parts.map(str::to_string).collect();
            args.extend(backend_args(port));
            return Some((PathBuf::from(program), args));
        }
    }
    for candidate in sidecar_candidates() {
        if candidate.is_file() {
            return Some((candidate, backend_args(port)));
        }
    }
    let mut starts: Vec<PathBuf> = Vec::new();
    if let Ok(cwd) = std::env::current_dir() {
        starts.push(cwd);
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            starts.push(dir.to_path_buf());
        }
    }
    for start in starts {
        if let Some((python, _backend_dir)) = find_dev_backend(&start) {
            let mut args = vec!["-m".to_string(), "mahjong_copilot".to_string()];
            args.extend(backend_args(port));
            return Some((python, args));
        }
    }
    None
}

fn spawn_backend(port: u16) -> Option<Child> {
    let (program, args) = resolve_backend(port)?;
    let mut command = Command::new(&program);
    command
        .args(&args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    if let Some(backend_dir) = find_backend_root(&program) {
        // Make `-m mahjong_copilot` work even when the package is not installed editable.
        let src = backend_dir.join("src");
        if src.is_dir() {
            let mut paths = vec![src];
            if let Some(existing) = std::env::var_os("PYTHONPATH") {
                paths.extend(std::env::split_paths(&existing));
            }
            if let Ok(joined) = std::env::join_paths(paths) {
                command.env("PYTHONPATH", joined);
            }
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    match command.spawn() {
        Ok(child) => Some(child),
        Err(err) => {
            eprintln!("[mahjong-copilot] failed to spawn backend {:?}: {err}", program);
            None
        }
    }
}

fn find_backend_root(python: &Path) -> Option<PathBuf> {
    // <repo>/backend/.venv/Scripts/python.exe -> <repo>/backend
    let mut current = python.parent();
    while let Some(dir) = current {
        if dir.file_name().and_then(|name| name.to_str()) == Some("backend") {
            return Some(dir.to_path_buf());
        }
        current = dir.parent();
    }
    None
}

fn health_url_ok(port: u16) -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(300)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(800)));
    let request = format!(
        "GET /api/health HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut buffer = [0u8; 128];
    match stream.read(&mut buffer) {
        Ok(n) if n > 0 => String::from_utf8_lossy(&buffer[..n]).contains(" 200 "),
        _ => false,
    }
}

fn wait_for_backend(port: u16, timeout: Duration) -> bool {
    let start = Instant::now();
    while start.elapsed() < timeout {
        if health_url_ok(port) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    false
}

/// Ask the backend to shut down gracefully, then make sure the process is gone.
fn shutdown_backend(port: u16, state: &BackendProcess) {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(300)) {
        let request =
            format!("POST /api/app/exit HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 0\r\n\r\n");
        let _ = stream.write_all(request.as_bytes());
        let _ = stream.flush();
    }
    let child = state.0.lock().ok().and_then(|mut guard| guard.take());
    let Some(mut child) = child else {
        return;
    };
    for _ in 0..15 {
        match child.try_wait() {
            Ok(Some(_)) => return,
            Ok(None) => std::thread::sleep(Duration::from_millis(100)),
            Err(_) => break,
        }
    }
    let _ = child.kill();
    let _ = child.wait();
}

fn main() {
    let port = backend_port();

    let app = tauri::Builder::default()
        .setup(move |app| {
            let child = spawn_backend(port);
            app.manage(BackendProcess(Mutex::new(child)));

            if !wait_for_backend(port, Duration::from_secs(25)) {
                eprintln!(
                    "[mahjong-copilot] backend did not become healthy on 127.0.0.1:{port} in time"
                );
            }

            let url = format!("http://127.0.0.1:{port}/");
            let parsed = url
                .parse()
                .map_err(|err| format!("invalid backend url {url}: {err}"))?;
            WebviewWindowBuilder::new(app, "main", WebviewUrl::External(parsed))
                .title("Mahjong Copilot")
                .inner_size(1320.0, 900.0)
                .min_inner_size(960.0, 640.0)
                .build()?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Mahjong Copilot desktop shell");

    app.run(move |app_handle, event| {
        if let RunEvent::ExitRequested { .. } | RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<BackendProcess>() {
                shutdown_backend(port, &state);
            }
        }
    });
}
