use serde::Serialize;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter, Manager, RunEvent, State};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BackendInfo {
    pub status: String,
    pub base_url: Option<String>,
    pub port: Option<u16>,
    pub error: Option<String>,
    pub recent_logs: Vec<String>,
}

struct BackendInner {
    status: String,
    port: Option<u16>,
    error: Option<String>,
    child: Option<CommandChild>,
    child_pid: Option<u32>,
    recent_logs: Vec<String>,
}

#[derive(Clone)]
struct BackendState {
    inner: Arc<Mutex<BackendInner>>,
}

impl BackendState {
    fn new() -> Self {
        Self {
            inner: Arc::new(Mutex::new(BackendInner {
                status: "starting".to_string(),
                port: None,
                error: None,
                child: None,
                child_pid: None,
                recent_logs: Vec::new(),
            })),
        }
    }

    fn snapshot(&self) -> BackendInfo {
        let guard = self.inner.lock().expect("backend state poisoned");
        BackendInfo {
            status: guard.status.clone(),
            base_url: guard.port.map(|p| format!("http://127.0.0.1:{p}")),
            port: guard.port,
            error: guard.error.clone(),
            recent_logs: guard.recent_logs.clone(),
        }
    }

    fn push_log(&self, line: String) {
        let mut guard = self.inner.lock().expect("backend state poisoned");
        guard.recent_logs.push(line);
        if guard.recent_logs.len() > 80 {
            let drain = guard.recent_logs.len() - 80;
            guard.recent_logs.drain(0..drain);
        }
    }
}

fn find_free_port() -> Result<u16, String> {
    let listener = TcpListener::bind("127.0.0.1:0")
        .map_err(|e| format!("Failed to bind open localhost port: {e}"))?;
    let port = listener
        .local_addr()
        .map_err(|e| format!("Failed to read bound localhost port: {e}"))?
        .port();
    Ok(port)
}

fn resolve_backend_dir(app: &AppHandle) -> Result<PathBuf, String> {
    let mut candidates: Vec<PathBuf> = Vec::new();

    if let Ok(env_dir) = std::env::var("PYHACKS_BACKEND_DIR") {
        candidates.push(PathBuf::from(env_dir));
    }

    // Prefer bundled standalone backend in installed/release builds.
    if let Ok(resource_dir) = app.path().resource_dir() {
        candidates.push(resource_dir.join("backend"));
    }

    if let Ok(exe_path) = std::env::current_exe() {
        let mut cur = exe_path.parent().map(Path::to_path_buf);
        for _ in 0..5 {
            if let Some(dir) = cur {
                candidates.push(dir.join("backend"));
                cur = dir.parent().map(Path::to_path_buf);
            } else {
                break;
            }
        }
    }

    // Works during `tauri dev` and local builds from `src-tauri`.
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    if let Some(project_root) = manifest_dir.parent() {
        candidates.push(project_root.join("backend"));
    }

    if let Ok(cwd) = std::env::current_dir() {
        candidates.push(cwd.join("backend"));
        if let Some(parent) = cwd.parent() {
            candidates.push(parent.join("backend"));
        }
    }

    for candidate in &candidates {
        if candidate.join("run_server.py").is_file() {
            return Ok(candidate.clone());
        }
    }

    Err(format!(
        "Could not locate backend/run_server.py. Checked: {}",
        candidates
            .iter()
            .map(|p| p.display().to_string())
            .collect::<Vec<_>>()
            .join(", ")
    ))
}

fn resolve_python_executable(backend_dir: &Path) -> String {
    if let Ok(env_py) = std::env::var("PYHACKS_PYTHON") {
        if Path::new(&env_py).is_file() {
            return env_py;
        }
    }

    // Bundled standalone Windows Embeddable Python (1-click installer).
    let bundled_win = backend_dir.join("python").join("python.exe");
    if bundled_win.is_file() {
        return bundled_win.to_string_lossy().to_string();
    }

    let venv_win = backend_dir.join(".venv").join("Scripts").join("python.exe");
    if venv_win.is_file() {
        return venv_win.to_string_lossy().to_string();
    }

    let venv_unix = backend_dir.join(".venv").join("bin").join("python");
    if venv_unix.is_file() {
        return venv_unix.to_string_lossy().to_string();
    }

    "python".to_string()
}

fn check_health(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(250)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));

    let req = format!(
        "GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }

    let mut buf = [0u8; 256];
    match stream.read(&mut buf) {
        Ok(n) if n > 0 => {
            let text = String::from_utf8_lossy(&buf[..n]);
            text.starts_with("HTTP/1.1 200") || text.starts_with("HTTP/1.0 200")
        }
        _ => false,
    }
}

fn request_graceful_shutdown(port: u16) {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(250)) {
        let _ = stream.set_write_timeout(Some(Duration::from_millis(250)));
        let req = format!(
            "POST /api/shutdown HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        );
        let _ = stream.write_all(req.as_bytes());
        let _ = stream.flush();
    }
}

fn shutdown_backend(state: &BackendState) {
    let (port, pid, child) = {
        let mut guard = state.inner.lock().expect("backend state poisoned");
        guard.status = "stopped".to_string();
        (guard.port.take(), guard.child_pid.take(), guard.child.take())
    };

    if let Some(p) = port {
        request_graceful_shutdown(p);
        std::thread::sleep(Duration::from_millis(120));
    }

    #[cfg(target_os = "windows")]
    if let Some(p) = pid {
        let _ = std::process::Command::new("taskkill")
            .args(["/F", "/T", "/PID", &p.to_string()])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
    }

    if let Some(c) = child {
        let _ = c.kill();
    }
}

fn emit_status(app: &AppHandle, state: &BackendState) {
    let info = state.snapshot();
    let _ = app.emit("backend-status", info);
}

fn start_backend(app: AppHandle, state: BackendState) {
    shutdown_backend(&state);

    {
        let mut guard = state.inner.lock().expect("backend state poisoned");
        guard.status = "starting".to_string();
        guard.error = None;
        guard.recent_logs.clear();
    }
    emit_status(&app, &state);

    let backend_dir = match resolve_backend_dir(&app) {
        Ok(dir) => dir,
        Err(err) => {
            {
                let mut guard = state.inner.lock().expect("backend state poisoned");
                guard.status = "error".to_string();
                guard.error = Some(err);
            }
            emit_status(&app, &state);
            return;
        }
    };

    let port = match find_free_port() {
        Ok(p) => p,
        Err(err) => {
            {
                let mut guard = state.inner.lock().expect("backend state poisoned");
                guard.status = "error".to_string();
                guard.error = Some(err);
            }
            emit_status(&app, &state);
            return;
        }
    };

    let python_exe = resolve_python_executable(&backend_dir);
    state.push_log(format!(
        "Launching FastAPI backend on 127.0.0.1:{port} via {python_exe}"
    ));

    let spawn_result = app
        .shell()
        .command(&python_exe)
        .args([
            "run_server.py",
            "--host",
            "127.0.0.1",
            "--port",
            &port.to_string(),
        ])
        .current_dir(&backend_dir)
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONNOUSERSITE", "1")
        .spawn();

    let (mut rx, child) = match spawn_result {
        Ok(pair) => pair,
        Err(err) => {
            {
                let mut guard = state.inner.lock().expect("backend state poisoned");
                guard.status = "error".to_string();
                guard.error = Some(format!(
                    "Failed to spawn Python backend ({python_exe}): {err}"
                ));
            }
            emit_status(&app, &state);
            return;
        }
    };

    let pid = child.pid();
    {
        let mut guard = state.inner.lock().expect("backend state poisoned");
        guard.port = Some(port);
        guard.child_pid = Some(pid);
        guard.child = Some(child);
    }

    let log_state = state.clone();
    let log_app = app.clone();
    tauri::async_runtime::spawn(async move {
        while let Some(event) = rx.recv().await {
            match event {
                CommandEvent::Stdout(bytes) => {
                    let line = String::from_utf8_lossy(&bytes).trim().to_string();
                    if !line.is_empty() {
                        log_state.push_log(line);
                    }
                }
                CommandEvent::Stderr(bytes) => {
                    let line = String::from_utf8_lossy(&bytes).trim().to_string();
                    if !line.is_empty() {
                        log_state.push_log(line);
                    }
                }
                CommandEvent::Error(err) => {
                    log_state.push_log(format!("Backend process error: {err}"));
                }
                CommandEvent::Terminated(payload) => {
                    let mut should_emit = false;
                    {
                        let mut guard = log_state.inner.lock().expect("backend state poisoned");
                        if guard.status != "stopped" {
                            guard.status = "error".to_string();
                            guard.error = Some(format!(
                                "Backend process exited unexpectedly (code: {:?}).",
                                payload.code
                            ));
                            should_emit = true;
                        }
                    }
                    if should_emit {
                        emit_status(&log_app, &log_state);
                    }
                }
                _ => {}
            }
        }
    });

    // Wait for /health in a dedicated thread so the window opens immediately.
    let wait_state = state.clone();
    let wait_app = app.clone();
    std::thread::spawn(move || {
        let deadline = Instant::now() + Duration::from_secs(20);
        while Instant::now() < deadline {
            {
                let guard = wait_state.inner.lock().expect("backend state poisoned");
                if guard.status != "starting" {
                    return;
                }
            }
            if check_health(port) {
                {
                    let mut guard = wait_state.inner.lock().expect("backend state poisoned");
                    if guard.status == "starting" {
                        guard.status = "ready".to_string();
                        guard.error = None;
                    }
                }
                emit_status(&wait_app, &wait_state);
                return;
            }
            std::thread::sleep(Duration::from_millis(150));
        }

        {
            let mut guard = wait_state.inner.lock().expect("backend state poisoned");
            if guard.status == "starting" {
                guard.status = "error".to_string();
                guard.error = Some(format!(
                    "Timed out waiting for FastAPI backend /health on 127.0.0.1:{port}."
                ));
            }
        }
        emit_status(&wait_app, &wait_state);
    });
}

#[tauri::command]
fn get_backend_info(state: State<'_, BackendState>) -> BackendInfo {
    state.snapshot()
}

#[tauri::command]
fn restart_backend(app: AppHandle, state: State<'_, BackendState>) -> BackendInfo {
    start_backend(app, state.inner().clone());
    state.snapshot()
}

#[tauri::command]
fn reveal_in_explorer(path: String) -> Result<(), String> {
    let target = PathBuf::from(&path);
    if !target.exists() {
        return Err(format!("Path does not exist: {path}"));
    }

    #[cfg(target_os = "windows")]
    {
        let mut cmd = std::process::Command::new("explorer.exe");
        if target.is_file() {
            cmd.arg(format!("/select,{}", target.display()));
        } else {
            cmd.arg(&target);
        }
        cmd.spawn()
            .map_err(|e| format!("Failed to open Explorer: {e}"))?;
        Ok(())
    }

    #[cfg(not(target_os = "windows"))]
    {
        Err("reveal_in_explorer is only implemented on Windows".to_string())
    }
}

#[tauri::command]
fn open_path(path: String) -> Result<(), String> {
    let target = PathBuf::from(&path);
    if !target.exists() {
        return Err(format!("Path does not exist: {path}"));
    }

    #[cfg(target_os = "windows")]
    {
        std::process::Command::new("cmd")
            .args(["/C", "start", "", &target.to_string_lossy()])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map_err(|e| format!("Failed to open file: {e}"))?;
        Ok(())
    }

    #[cfg(not(target_os = "windows"))]
    {
        Err("open_path is only implemented on Windows".to_string())
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let backend_state = BackendState::new();
    let exit_state = backend_state.clone();

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_shell::init())
        .manage(backend_state.clone())
        .invoke_handler(tauri::generate_handler![
            get_backend_info,
            restart_backend,
            reveal_in_explorer,
            open_path
        ])
        .setup(move |app| {
            start_backend(app.handle().clone(), backend_state.clone());
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building PyHacks Desktop Suite");

    app.run(move |_app_handle, event| {
        if let RunEvent::Exit = event {
            shutdown_backend(&exit_state);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_free_ephemeral_port() {
        let port = find_free_port().expect("should bind ephemeral localhost port");
        assert!(port > 0);
    }

    #[test]
    fn backend_log_buffer_caps_at_80_lines() {
        let state = BackendState::new();
        for i in 0..120 {
            state.push_log(format!("line {i}"));
        }
        let snap = state.snapshot();
        assert_eq!(snap.recent_logs.len(), 80);
        assert_eq!(snap.recent_logs.first().map(String::as_str), Some("line 40"));
        assert_eq!(snap.recent_logs.last().map(String::as_str), Some("line 119"));
    }

    #[test]
    fn check_health_handles_closed_and_ok_ports() {
        let closed_port = find_free_port().expect("port");
        assert!(!check_health(closed_port));

        let listener = TcpListener::bind("127.0.0.1:0").expect("mock server bind");
        let port = listener.local_addr().unwrap().port();
        let handle = std::thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut req = [0u8; 256];
                let _ = stream.read(&mut req);
                let _ = stream.write_all(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 15\r\nConnection: close\r\n\r\n{\"status\":\"ok\"}",
                );
            }
        });
        assert!(check_health(port));
        let _ = handle.join();
    }

    #[test]
    fn resolves_venv_python_when_present() {
        let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let backend_dir = manifest_dir.parent().unwrap().join("backend");
        let py = resolve_python_executable(&backend_dir);
        assert!(!py.is_empty());
        if backend_dir.join(".venv").join("Scripts").join("python.exe").is_file() {
            assert!(py.to_lowercase().ends_with("python.exe"));
        }
    }
}
