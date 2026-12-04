//! Subtle's shell: the window, the tray, one running copy, starting with the
//! computer, and the installer. Everything else is the core (`subtle-core
//! --core`, the Python app packaged by PyInstaller), started here as a child:
//! its stdout tells the shell where its UI is served and what changes
//! ("ready", "status", "settings", "error" JSON lines), its stdin takes the
//! shell's commands ({"call": "toggle_meeting"}, {"call": "quit"}). The
//! window shows the page the core serves on 127.0.0.1. Updates: update.rs.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::webview::Color;
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent, Wry};
use tauri_plugin_autostart::ManagerExt;
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};

mod update;

/// Saving a meeting at Quit takes seconds: wait this long for the core.
const QUIT_WAIT: Duration = Duration::from_secs(120);

#[derive(Default)]
struct Shell {
    stdin: Mutex<Option<ChildStdin>>,
    child: Mutex<Option<Child>>,
    settings: Mutex<Value>,
    log: Mutex<String>,
    meeting: Mutex<Option<MenuItem<Wry>>>,
    quitting: AtomicBool,
    /// The answer to {"call": "idle"} goes here (update.rs).
    idle: Mutex<Option<tokio::sync::oneshot::Sender<bool>>>,
    /// Check for an update now, not at the next hour (Settings, "Check now").
    check_now: tokio::sync::Notify,
}

fn main() {
    // "Subtle", the name run.cmd's Run entry had: enabling replaces that one.
    let autostart = tauri_plugin_autostart::Builder::new().app_name("Subtle").args(["--hidden"]);
    #[cfg(target_os = "macos")]
    let autostart = autostart.macos_launcher(tauri_plugin_autostart::MacosLauncher::LaunchAgent);
    let app = tauri::Builder::default()
        // First: a second launch only shows this one's window.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| show(app)))
        .plugin(tauri_plugin_dialog::init())
        .plugin(autostart.build())
        .plugin(tauri_plugin_updater::Builder::new().pubkey(update::PUBKEY.trim()).build())
        .manage(Shell::default())
        .setup(|app| {
            let handle = app.handle().clone();
            match start_core(&handle) {
                Ok(stdout) => {
                    let hidden = std::env::args().any(|a| a == "--hidden");
                    std::thread::spawn(move || read_core(handle, stdout, hidden));
                }
                Err(e) => {
                    std::thread::spawn(move || fail(&handle, &format!("Subtle's core could not be started: {e}")));
                }
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let app = window.app_handle();
                if setting(app, "tray", true) {
                    let _ = window.hide(); // it keeps running in the tray
                } else {
                    quit(app);
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("Subtle could not start");
    app.run(|_app, event| {
        // The window is hidden, never closed, so this is a quit the shell did not
        // ask for (the OS signing out): only `app.exit` ends the shell.
        if let RunEvent::ExitRequested { code: None, api, .. } = event {
            api.prevent_exit();
        }
    });
}

/// The core's command: the packaged one next to the shell, or `SUBTLE_CORE`
/// (development: "python -P -m subtle").
fn start_core(app: &AppHandle) -> Result<ChildStdout, String> {
    let mut command = match std::env::var("SUBTLE_CORE") {
        Ok(line) => {
            let mut parts = line.split_whitespace();
            let mut c = Command::new(parts.next().ok_or("SUBTLE_CORE is empty")?);
            c.args(parts);
            c
        }
        Err(_) => {
            let name = if cfg!(windows) { "subtle-core.exe" } else { "subtle-core" };
            let dir = app.path().resource_dir().map_err(|e| e.to_string())?;
            Command::new(dir.join("core").join(name))
        }
    };
    command.arg("--core").stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: it is a console program
    }
    let mut child = command.spawn().map_err(|e| e.to_string())?;
    let stdout = child.stdout.take().ok_or("no pipe from the core")?;
    let shell = app.state::<Shell>();
    *shell.stdin.lock().unwrap() = child.stdin.take();
    *shell.child.lock().unwrap() = Some(child);
    Ok(stdout)
}

/// The core's messages, until it exits.
fn read_core(app: AppHandle, stdout: ChildStdout, hidden: bool) {
    let mut ready = false;
    for line in BufReader::new(stdout).lines() {
        let Ok(line) = line else { break };
        let Ok(message) = serde_json::from_str::<Value>(&line) else { continue };
        match message["type"].as_str() {
            Some("ready") => {
                ready = true;
                on_ready(&app, &message, hidden);
            }
            Some("status") => on_status(&app, &message),
            Some("settings") => on_settings(&app, &message),
            Some("idle") => {
                if let Some(answer) = app.state::<Shell>().idle.lock().unwrap().take() {
                    let _ = answer.send(message["idle"].as_bool().unwrap_or(false));
                }
            }
            Some("check_updates") => app.state::<Shell>().check_now.notify_one(),
            Some("error") => {
                return fail(&app, &format!("Subtle could not start: {}", message["message"].as_str().unwrap_or("")));
            }
            _ => {}
        }
    }
    let shell = app.state::<Shell>();
    if !shell.quitting.load(Ordering::SeqCst) {
        let log = shell.log.lock().unwrap().clone();
        let what = if ready { "Subtle stopped unexpectedly." } else { "Subtle's core did not start." };
        fail(&app, &if log.is_empty() { what.to_string() } else { format!("{what}\n\nDetails: {log}") });
    }
}

fn on_ready(app: &AppHandle, message: &Value, hidden: bool) {
    let shell = app.state::<Shell>();
    *shell.settings.lock().unwrap() = message["settings"].clone();
    *shell.log.lock().unwrap() = message["log"].as_str().unwrap_or("").to_string();
    let Some(url) = message["url"].as_str().and_then(|u| u.parse().ok()) else {
        return fail(app, "Subtle's core gave no address for its window.");
    };
    let tray = setting(app, "tray", true);
    // Never hidden without a tray: there would be no way back to it.
    let visible = !(tray && (hidden || setting(app, "start_hidden", false)));
    let built = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url))
        .title("Subtle")
        .inner_size(1200.0, 780.0)
        .min_inner_size(720.0, 480.0)
        .background_color(Color(0x1b, 0x1a, 0x19, 0xff))
        .always_on_top(setting(app, "on_top", false))
        .visible(visible)
        .build();
    if let Err(e) = built {
        return fail(app, &format!("Subtle's window could not open: {e}"));
    }
    if tray {
        let recording = message["status"]["recording"].as_bool().unwrap_or(false);
        let handle = app.clone();
        let _ = app.run_on_main_thread(move || {
            if let Err(e) = build_tray(&handle, recording) {
                eprintln!("tray: {e}");
            }
        });
    }
    sync_autostart(app);
    update::start(app);
}

fn build_tray(app: &AppHandle, recording: bool) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open Subtle", true, None::<&str>)?;
    let meeting = MenuItem::with_id(app, "meeting", meeting_label(recording), true, None::<&str>)?;
    let quit_item = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open, &meeting, &PredefinedMenuItem::separator(app)?, &quit_item])?;
    *app.state::<Shell>().meeting.lock().unwrap() = Some(meeting);
    let mut tray = TrayIconBuilder::with_id("subtle")
        .tooltip("Subtle")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => show(app),
            "meeting" => send(app, json!({"call": "toggle_meeting"})),
            "quit" => quit(app),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                show(tray.app_handle());
            }
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.build(app)?;
    Ok(())
}

fn meeting_label(recording: bool) -> &'static str {
    if recording {
        "Stop meeting"
    } else {
        "Start meeting"
    }
}

fn on_status(app: &AppHandle, status: &Value) {
    if let Some(item) = app.state::<Shell>().meeting.lock().unwrap().as_ref() {
        let _ = item.set_text(meeting_label(status["recording"].as_bool().unwrap_or(false)));
    }
}

fn on_settings(app: &AppHandle, settings: &Value) {
    *app.state::<Shell>().settings.lock().unwrap() = settings.clone();
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.set_always_on_top(setting(app, "on_top", false));
    }
    sync_autostart(app);
}

/// Start with the computer as the settings say (the core leaves it to the shell).
/// Enabling always writes the entry: on Windows `is_enabled` only sees that one
/// named "Subtle" exists, and run.cmd's (the app before the installer) has that name.
fn sync_autostart(app: &AppHandle) {
    let autostart = app.autolaunch();
    let done = if setting(app, "autostart", false) {
        autostart.enable()
    } else if autostart.is_enabled().unwrap_or(true) {
        autostart.disable()
    } else {
        Ok(())
    };
    if let Err(e) = done {
        eprintln!("autostart: {e}");
    }
}

fn setting(app: &AppHandle, key: &str, default: bool) -> bool {
    app.state::<Shell>().settings.lock().unwrap()[key].as_bool().unwrap_or(default)
}

fn show(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn send(app: &AppHandle, command: Value) {
    if let Some(stdin) = app.state::<Shell>().stdin.lock().unwrap().as_mut() {
        let _ = writeln!(stdin, "{command}").and_then(|_| stdin.flush());
    }
}

/// Quit: the core saves a running meeting first, then the shell ends.
fn quit(app: &AppHandle) {
    if app.state::<Shell>().quitting.load(Ordering::SeqCst) {
        return;
    }
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.hide();
    }
    let app = app.clone();
    std::thread::spawn(move || {
        stop_core(&app);
        app.exit(0);
    });
}

/// Ask the core to quit and wait until it has (blocking): it saves a running
/// meeting first. Its going away is then no failure.
fn stop_core(app: &AppHandle) {
    let shell = app.state::<Shell>();
    shell.quitting.store(true, Ordering::SeqCst);
    send(app, json!({"call": "quit"}));
    let child = shell.child.lock().unwrap().take();
    if let Some(mut child) = child {
        let deadline = Instant::now() + QUIT_WAIT;
        while !matches!(child.try_wait(), Ok(Some(_))) {
            if Instant::now() > deadline {
                let _ = child.kill();
                break;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    }
}

/// Say what went wrong, then end (from a thread other than the main one: the
/// dialog blocks until it is closed).
fn fail(app: &AppHandle, message: &str) {
    let shell = app.state::<Shell>();
    shell.quitting.store(true, Ordering::SeqCst);
    app.dialog().message(message).title("Subtle").kind(MessageDialogKind::Error).blocking_show();
    let child = shell.child.lock().unwrap().take();
    if let Some(mut child) = child {
        let _ = child.kill();
    }
    app.exit(1);
}
