use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::menu::{Menu, MenuItem, MenuItemKind, HELP_SUBMENU_ID};
use tauri::{Emitter, Manager};

/// The engine's port, unless another program has it (`choose_port`).
const API_PORT: u16 = 8765;

/// How long the page gets to save its last change; the app closes then, saved or not.
const LAST_SAVE_WAIT: Duration = Duration::from_millis(1500);

/// The page has been asked for its last change: once per run.
static ASKED: AtomicBool = AtomicBool::new(false);

/// Where the page says that it is saved (None: nothing to wait for).
static DOOR: Mutex<Option<TcpListener>> = Mutex::new(None);

struct ApiChild(Mutex<Option<Child>>);

impl ApiChild {
    fn stop(&self) {
        if let Ok(mut guard) = self.0.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                // Gone at once, unless it is stuck on a drive that does not answer: don't wait for that.
                let deadline = Instant::now() + Duration::from_secs(1);
                while matches!(child.try_wait(), Ok(None)) && Instant::now() < deadline {
                    std::thread::sleep(Duration::from_millis(10));
                }
            }
        }
    }
}

impl Drop for ApiChild {
    fn drop(&mut self) {
        self.stop();
    }
}

/// Ask the page to save its last change (`fpaBeforeClosing`, web/src/api.js). When the engine has
/// it, the page knocks on a port opened here. A port and not a Tauri event: on macOS the main
/// thread, which events need, stands still while the app quits. False when it was asked before.
fn ask_page_to_save(app: &tauri::AppHandle) -> bool {
    if ASKED.swap(true, Ordering::SeqCst) {
        return false;
    }
    let ask = || {
        let door = TcpListener::bind(("127.0.0.1", 0)).ok()?;
        door.set_nonblocking(true).ok()?;
        let port = door.local_addr().ok()?.port();
        app.get_webview_window("main")?
            .eval(format!(
                "Promise.resolve(window.fpaBeforeClosing?.()).catch(() => {{}})\
                 .then(() => fetch('http://127.0.0.1:{port}/', {{ mode: 'no-cors' }})).catch(() => {{}})"
            ))
            .ok()?;
        Some(door)
    };
    if let Ok(mut door) = DOOR.lock() {
        *door = ask();
    }
    true
}

/// Returns when the page has saved, or after LAST_SAVE_WAIT. Quitting again meanwhile (the close
/// button, then Cmd+Q) waits here as well, for the rest of that time.
fn wait_for_page() {
    let Ok(mut door) = DOOR.lock() else { return };
    let Some(door) = door.take() else { return };
    let deadline = Instant::now() + LAST_SAVE_WAIT;
    while door.accept().is_err() && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(10));
    }
}

/// Close the app once the page has saved. The window stays until then: the page lives in it.
fn save_and_exit(app: &tauri::AppHandle) {
    if ask_page_to_save(app) {
        let app = app.clone();
        std::thread::spawn(move || {
            wait_for_page();
            app.exit(0);
        });
    }
}

fn api_addr(port: u16) -> SocketAddr {
    SocketAddr::from(([127, 0, 0, 1], port))
}

/// GET /health from whatever answers on that port (None when nothing does).
fn api_health(port: u16) -> Option<serde_json::Value> {
    let mut stream = TcpStream::connect_timeout(&api_addr(port), Duration::from_millis(300)).ok()?;
    stream.set_read_timeout(Some(Duration::from_millis(1500))).ok()?;
    stream
        .write_all(b"GET /health HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        .ok()?;
    let mut raw = String::new();
    stream.read_to_string(&mut raw).ok()?;
    let body = raw.split("\r\n\r\n").nth(1)?;
    serde_json::from_str(body).ok()
}

fn port_in_use(port: u16) -> bool {
    TcpStream::connect_timeout(&api_addr(port), Duration::from_millis(300)).is_ok()
}

/// The port for this run's engine: the usual one, or a free one when another program has that, such as
/// the engine of another copy of this app (any version). The page is told which (`window.fpaEngine`).
fn choose_port(usual: u16) -> u16 {
    if !port_in_use(usual) && TcpListener::bind(api_addr(usual)).is_ok() {
        return usual;
    }
    let free = TcpListener::bind(api_addr(0)).and_then(|l| l.local_addr());
    let port = free.map(|a| a.port()).unwrap_or(usual);
    eprintln!("Focal Point Aligner: port {usual} is taken; this app's engine uses {port}");
    port
}

fn same_dir(a: &Path, b: &Path) -> bool {
    match (a.canonicalize(), b.canonicalize()) {
        (Ok(x), Ok(y)) => x == y,
        _ => a == b,
    }
}

/// An engine from an earlier run of this checkout still holds the port (the app was killed,
/// or an older build did not stop it): stop it so this launch runs the current code.
/// Engines from another checkout, or anything else on the port, are left alone.
fn stop_leftover_api(root: &Path, port: u16) {
    let Some(health) = api_health(port) else { return };
    let pid = health.get("pid").and_then(|v| v.as_u64());
    let theirs = health.get("root").and_then(|v| v.as_str()).map(PathBuf::from);
    let (Some(pid), Some(theirs)) = (pid, theirs) else {
        eprintln!("Focal Point Aligner: port {port} is taken by an older engine; leaving it");
        return;
    };
    if !same_dir(&theirs, root) {
        eprintln!(
            "Focal Point Aligner: port {port} is used by an engine from {}; leaving it",
            theirs.display()
        );
        return;
    }
    eprintln!("Focal Point Aligner: stopping leftover engine (pid {pid})");
    #[cfg(windows)]
    let _ = Command::new("taskkill").args(["/PID", &pid.to_string(), "/T", "/F"]).status();
    #[cfg(not(windows))]
    let _ = Command::new("kill").arg(pid.to_string()).status();
    let deadline = Instant::now() + Duration::from_secs(5);
    while port_in_use(port) && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// Where the ready-made Mac app has the engine and its Python, in Contents.
const INSIDE_MAC_APP: &str = "Resources/app";

fn looks_like_project_root(dir: &Path) -> bool {
    dir.join("aligner_core.py").is_file() && dir.join("api").is_dir()
}

fn project_root() -> PathBuf {
    find_project_root(std::env::current_exe().ok())
}

fn find_project_root(exe: Option<PathBuf>) -> PathBuf {
    if let Ok(p) = std::env::var("FPA_ROOT") {
        let root = PathBuf::from(p);
        if looks_like_project_root(&root) {
            return root;
        }
        eprintln!(
            "FPA_ROOT={} does not look like the Focal Point Aligner repo (missing aligner_core.py)",
            root.display()
        );
    }

    // Walk up from the running executable (Finder / Explorer launches have a useless cwd).
    if let Some(exe) = exe {
        let mut cur = exe.parent().map(Path::to_path_buf);
        for _ in 0..10 {
            let Some(dir) = cur else { break };
            if looks_like_project_root(&dir) {
                return dir;
            }
            // Inside .app: .../Contents/MacOS → walk up looking for checkout next to the .app
            if dir.ends_with("MacOS") {
                if let Some(contents) = dir.parent() {
                    // The ready-made Mac app carries the engine inside (scripts/pack_macos_portable.sh).
                    let inside = contents.join(INSIDE_MAC_APP);
                    if looks_like_project_root(&inside) {
                        return inside;
                    }
                    if let Some(app_bundle) = contents.parent() {
                        if let Some(parent) = app_bundle.parent() {
                            if looks_like_project_root(parent) {
                                return parent.to_path_buf();
                            }
                        }
                    }
                }
            }
            // Windows NSIS / release exe: check sibling folders of the install or build dir
            #[cfg(windows)]
            {
                if let Some(parent) = dir.parent() {
                    if looks_like_project_root(parent) {
                        return parent.to_path_buf();
                    }
                    for name in ["FocalPointAligner", "focal-point-aligner"] {
                        let candidate = parent.join(name);
                        if looks_like_project_root(&candidate) {
                            return candidate;
                        }
                    }
                }
            }
            cur = dir.parent().map(Path::to_path_buf);
        }
    }

    let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    if looks_like_project_root(&cwd) {
        return cwd;
    }
    if looks_like_project_root(&cwd.join("..")) {
        return cwd.join("..");
    }
    cwd
}

/// The portable Windows folder and the ready-made Mac app bring their own Python
/// (scripts/pack_windows_portable.ps1, scripts/pack_macos_portable.sh).
fn bundled_python(root: &Path) -> Option<PathBuf> {
    let bundled = root.join(if cfg!(windows) { "python/python.exe" } else { "python/bin/python3" });
    bundled.is_file().then_some(bundled)
}

fn python_bin(root: &Path) -> Result<PathBuf, String> {
    if let Ok(p) = std::env::var("FPA_PYTHON") {
        let bin = PathBuf::from(p);
        if bin.is_file() {
            return Ok(bin);
        }
        return Err(format!("FPA_PYTHON={} is not a file", bin.display()));
    }
    if let Some(bundled) = bundled_python(root) {
        return Ok(bundled);
    }
    let venv = if cfg!(windows) {
        root.join("venv/Scripts/python.exe")
    } else {
        root.join("venv/bin/python")
    };
    if venv.is_file() {
        Ok(venv)
    } else if cfg!(windows) {
        Err(format!(
            "No project venv at {}. Create it with: python -m venv venv && .\\venv\\Scripts\\pip install -r requirements.txt",
            venv.display()
        ))
    } else {
        Err(format!(
            "No project venv at {}. Create it with: python3 -m venv venv && ./venv/bin/pip install -r requirements.txt",
            venv.display()
        ))
    }
}

fn spawn_api(port: u16, data: Option<PathBuf>) -> Result<Child, String> {
    let root = project_root();
    if !looks_like_project_root(&root) {
        return Err(format!(
            "Could not find project root (aligner_core.py). Set FPA_ROOT to the repo path. Tried: {}",
            root.display()
        ));
    }
    let py = python_bin(&root)?;
    eprintln!(
        "Starting API with {} in {} on port {port}",
        py.display(),
        root.display()
    );

    let mut cmd = Command::new(&py);
    // Before "-m": these are for Python itself.
    #[cfg(target_os = "macos")]
    if let (Some(_), Some(data)) = (bundled_python(&root), data) {
        write_outside_the_app(&data, &mut cmd)?;
    }
    #[cfg(not(target_os = "macos"))]
    let _ = data;
    cmd.current_dir(&root)
        .args(["-m", "api.app"])
        .env("FPA_API_PORT", port.to_string())
        // The engine exits by itself when this process ends (even on a crash or force quit).
        .env("FPA_PARENT_PID", std::process::id().to_string());

    // python.exe is a console program. From this windowed app, Windows would
    // open a command prompt for it. Hide that window and keep the API log.
    #[cfg(windows)]
    hide_windows_console(&root, &py, port, &mut cmd)?;

    cmd.spawn()
        .map_err(|e| format!("failed to start API: {e}"))
}

/// The ready-made Mac app: nothing is written into the .app (macOS calls a changed one damaged, and one started
/// from Downloads lies on a read-only disk). `data` gets the settings, the sorting models and the engine's log.
/// Its Python looks at nothing of another Python: no PYTHON... variables, no packages in the user's folder.
#[cfg(target_os = "macos")]
fn write_outside_the_app(data: &Path, cmd: &mut Command) -> Result<(), String> {
    let failed = |e: std::io::Error| format!("failed to write in {}: {e}", data.display());
    fs::create_dir_all(data).map_err(failed)?;
    let log = fs::File::create(data.join("fpa-api.log")).map_err(failed)?;
    cmd.args(["-E", "-s", "-B", "-u"])
        .env("FPA_DATA", data)
        // ONNX Runtime reports its use to Microsoft unless told not to, and keeps an id for that elsewhere.
        .env("ORT_DISABLE_TELEMETRY", "1")
        .stdout(log.try_clone().map_err(failed)?)
        .stderr(log);
    Ok(())
}

#[cfg(windows)]
fn hide_windows_console(root: &Path, py: &Path, port: u16, cmd: &mut Command) -> Result<(), String> {
    use std::io::Write;
    use std::os::windows::process::CommandExt;
    use std::process::Stdio;

    const CREATE_NO_WINDOW: u32 = 0x08000000;

    let log_path = root.join("fpa-api.log");
    let mut log_file = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)
        .map_err(|e| format!("failed to open {}: {e}", log_path.display()))?;
    writeln!(
        log_file,
        "\n--- Starting API with {} in {} on port {port} ---", // scripts/open-app.ps1 reads the port here
        py.display(),
        root.display()
    )
    .map_err(|e| format!("failed to write {}: {e}", log_path.display()))?;
    log_file
        .flush()
        .map_err(|e| format!("failed to write {}: {e}", log_path.display()))?;
    let log_err = log_file
        .try_clone()
        .map_err(|e| format!("failed to open {}: {e}", log_path.display()))?;

    cmd.stdout(Stdio::from(log_file))
        .stderr(Stdio::from(log_err))
        .env("PYTHONUNBUFFERED", "1")
        .creation_flags(CREATE_NO_WINDOW);
    Ok(())
}

/// Allowed doc basenames (no path separators).
fn sanitize_doc_name(name: &str) -> Result<String, String> {
    let trimmed = name.trim().trim_start_matches('/');
    if trimmed.is_empty()
        || trimmed.contains("..")
        || trimmed.contains('/')
        || trimmed.contains('\\')
    {
        return Err("invalid doc name".into());
    }
    let base = if trimmed.eq_ignore_ascii_case("index") || trimmed.eq_ignore_ascii_case("readme") {
        "README.md".to_string()
    } else if trimmed.ends_with(".md") {
        trimmed.to_string()
    } else {
        format!("{trimmed}.md")
    };
    Ok(base)
}

fn resolve_user_doc_path(app: &tauri::AppHandle, file_name: &str) -> Result<PathBuf, String> {
    let name = sanitize_doc_name(file_name)?;

    // Bundled resources (macOS Resources / Windows next to exe).
    if let Ok(resource_dir) = app.path().resource_dir() {
        for candidate in [
            resource_dir.join(&name),
            resource_dir.join("docs").join("user").join(&name),
            resource_dir.join("user").join(&name),
        ] {
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
    }

    // Dev / desktop from checkout.
    let root = project_root();
    let checkout = root.join("docs").join("user").join(&name);
    if checkout.is_file() {
        return Ok(checkout);
    }

    Err(format!("User doc not found: {name}"))
}

#[tauri::command]
fn read_user_doc(app: tauri::AppHandle, name: String) -> Result<String, String> {
    let path = resolve_user_doc_path(&app, &name)?;
    fs::read_to_string(&path).map_err(|e| format!("failed to read {}: {e}", path.display()))
}

fn install_help_menu(app: &tauri::AppHandle) -> tauri::Result<()> {
    let menu = Menu::default(app)?;
    let guide = MenuItem::with_id(app, "help-guide", "User Guide", true, None::<&str>)?;
    let keyboard =
        MenuItem::with_id(app, "help-keyboard", "Keyboard Shortcuts", true, None::<&str>)?;
    let troubleshooting =
        MenuItem::with_id(app, "help-troubleshooting", "Troubleshooting", true, None::<&str>)?;
    let about_docs = MenuItem::with_id(app, "help-about", "About Focal Point Aligner", true, None::<&str>)?;

    if let Some(MenuItemKind::Submenu(help)) = menu.get(HELP_SUBMENU_ID) {
        // Prepend so items sit above the platform About entry when present.
        help.prepend_items(&[&guide, &keyboard, &troubleshooting, &about_docs])?;
    } else {
        let help = tauri::menu::Submenu::with_id_and_items(
            app,
            HELP_SUBMENU_ID,
            "Help",
            true,
            &[&guide, &keyboard, &troubleshooting, &about_docs],
        )?;
        menu.append(&help)?;
    }

    // File > Exit on Windows ends the app on the spot; this one closes it as the window's button does.
    #[cfg(not(target_os = "macos"))]
    if let Some(MenuItemKind::Submenu(file)) = menu.items()?.first() {
        if let Some(exit) = file.items()?.last() {
            file.remove(exit)?;
        }
        file.append(&MenuItem::with_id(app, "exit", "&Exit", true, None::<&str>)?)?;
    }

    app.set_menu(menu)?;
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // Before the window opens: its page needs the port from the start.
    stop_leftover_api(&project_root(), API_PORT);
    let port = choose_port(API_PORT);
    let engine = serde_json::json!({ "port": port, "parent": std::process::id() });

    tauri::Builder::default()
        .append_invoke_initialization_script(format!("window.fpaEngine = {engine};"))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_fs::init())
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![read_user_doc])
        .setup(move |app| {
            if let Err(e) = install_help_menu(app.handle()) {
                eprintln!("Focal Point Aligner: failed to install Help menu: {e}");
            }
            match spawn_api(port, app.path().app_data_dir().ok()) {
                Ok(child) => {
                    app.manage(ApiChild(Mutex::new(Some(child))));
                }
                Err(e) => {
                    eprintln!("Focal Point Aligner: {e}");
                    app.manage(ApiChild(Mutex::new(None)));
                }
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                save_and_exit(window.app_handle());
            }
        })
        .on_menu_event(|app, event| {
            let id = event.id().as_ref();
            if id == "exit" {
                save_and_exit(app);
            }
            let page = match id {
                "help-guide" => Some("README.md"),
                "help-keyboard" => Some("keyboard.md"),
                "help-troubleshooting" => Some("troubleshooting.md"),
                "help-about" => Some("about"),
                _ => None,
            };
            if let Some(page) = page {
                let _ = app.emit("open-docs", serde_json::json!({ "page": page }));
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app, event| {
            // Managed state is not dropped when the app quits, so stop the engine here. Cmd+Q, the
            // Dock's Quit and logging out come straight here, with the window still there.
            if let tauri::RunEvent::Exit = event {
                ask_page_to_save(app);
                wait_for_page();
                if let Some(api) = app.try_state::<ApiChild>() {
                    api.stop();
                }
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Another copy's engine is left running and not used, also when it is old or does not answer.
    #[test]
    fn another_copys_engine_is_neither_used_nor_stopped() {
        let me = std::process::id(); // stopping it would end this test
        for health in [
            format!(r#"{{"ok": true, "pid": {me}, "root": "/another/copy"}}"#),
            r#"{"ok": true, "has_session": false}"#.to_string(), // an older version
            String::new(),
        ] {
            let other = TcpListener::bind(("127.0.0.1", 0)).unwrap();
            let port = other.local_addr().unwrap().port();
            std::thread::spawn(move || {
                for stream in other.incoming().flatten() {
                    let mut stream = stream;
                    let _ = stream.read(&mut [0; 512]);
                    let _ = write!(stream, "HTTP/1.0 200 OK\r\n\r\n{health}");
                }
            });
            stop_leftover_api(&std::env::temp_dir(), port);
            let ours = choose_port(port);
            assert!(ours != port && ours != 0 && !port_in_use(ours));
            assert!(port_in_use(port));
        }
        let free = TcpListener::bind(("127.0.0.1", 0)).unwrap().local_addr().unwrap().port();
        assert_eq!(choose_port(free), free);
    }

    /// The ready-made Mac app starts its own Python and writes outside itself; one without an engine inside
    /// still takes the checkout it lies in, with that one's venv.
    #[cfg(target_os = "macos")]
    #[test]
    fn the_ready_made_mac_app_uses_what_it_carries() {
        let top = std::env::temp_dir().join(format!("fpa test {}", std::process::id()));
        let _ = fs::remove_dir_all(&top);
        let engine = |root: &Path| {
            fs::create_dir_all(root.join("api")).unwrap();
            fs::write(root.join("aligner_core.py"), "").unwrap();
        };
        let python = |file: PathBuf| {
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(&file, "").unwrap();
            file
        };
        let exe = python(top.join("The App.app/Contents/MacOS/app"));
        engine(&top);
        let venv = python(top.join("venv/bin/python"));
        let root = find_project_root(Some(exe.clone()));
        assert_eq!(root, top);
        assert_eq!(python_bin(&root).unwrap(), venv);

        let inside = top.join("The App.app/Contents/Resources/app");
        engine(&inside);
        let own = python(inside.join("python/bin/python3"));
        let root = find_project_root(Some(exe));
        assert_eq!(root, inside);
        assert_eq!(python_bin(&root).unwrap(), own);

        let data = top.join("Application Support/the app");
        let mut cmd = Command::new(&own);
        write_outside_the_app(&data, &mut cmd).unwrap();
        assert!(cmd.get_args().eq(["-E", "-s", "-B", "-u"]));
        assert!(cmd.get_envs().any(|(k, v)| k == "FPA_DATA" && v == Some(data.as_os_str())));
        assert!(data.join("fpa-api.log").is_file());
        fs::remove_dir_all(&top).unwrap();
    }

    #[test]
    fn closing_waits_for_the_page_but_not_for_long() {
        let open_door = || {
            let door = TcpListener::bind(("127.0.0.1", 0)).unwrap();
            door.set_nonblocking(true).unwrap();
            let addr = door.local_addr().unwrap();
            *DOOR.lock().unwrap() = Some(door);
            addr
        };
        let timed = || {
            let start = Instant::now();
            wait_for_page();
            start.elapsed()
        };
        assert!(timed() < Duration::from_millis(500)); // nobody was asked

        let addr = open_door();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(300));
            TcpStream::connect(addr).unwrap();
        });
        let took = timed();
        assert!(took >= Duration::from_millis(250) && took < LAST_SAVE_WAIT);

        open_door(); // a page or an engine that hangs
        let took = timed();
        assert!(took >= LAST_SAVE_WAIT && took < LAST_SAVE_WAIT + Duration::from_secs(1));
    }
}
