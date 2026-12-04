//! Updates (README, «Обновления»): 20 s after the start, then every hour and on
//! "Check now", the updater plugin reads the manifest, and takes a newer version
//! only with a signature by `updater.pub`'s key that names that version
//! (`requireSignedVersion`). It downloads at once and installs once the core says
//! nothing runs (no meeting, dictation, file or notes): the core quits first, then
//! Windows runs the setup passively and it restarts the app; macOS and Linux swap
//! the app and it restarts here. Each step goes to the core, which shows it in
//! Settings.

use std::time::Duration;

use serde_json::{json, Value};
use tauri::{AppHandle, Manager};
use tauri_plugin_updater::UpdaterExt;

use crate::{send, stop_core, Shell};

/// The updater's public key: one line, or the placeholder that turns updates off.
pub const PUBKEY: &str = include_str!("../updater.pub");
const FIRST_CHECK: Duration = Duration::from_secs(20);
const EVERY: Duration = Duration::from_secs(60 * 60);
const IDLE_POLL: Duration = Duration::from_secs(30);

pub fn start(app: &AppHandle) {
    let current = app.package_info().version.to_string();
    if PUBKEY.starts_with("PLACEHOLDER") {
        return report(app, json!({"state": "off", "current": current, "message": "this build has no update key"}));
    }
    report(app, json!({"state": "current", "current": current}));
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        wait(&app, FIRST_CHECK).await;
        loop {
            once(&app).await;
            wait(&app, EVERY).await;
        }
    });
}

/// This long, or until "Check now".
async fn wait(app: &AppHandle, how_long: Duration) {
    let shell = app.state::<Shell>();
    tokio::select! {
        _ = tokio::time::sleep(how_long) => {}
        _ = shell.check_now.notified() => {}
    }
}

async fn once(app: &AppHandle) {
    let current = app.package_info().version.to_string();
    report(app, json!({"state": "checking", "current": current}));
    let found = match app.updater() {
        Ok(updater) => updater.check().await,
        Err(e) => Err(e),
    };
    let update = match found {
        Ok(Some(update)) => update,
        Ok(None) => return report(app, json!({"state": "current", "current": current})),
        Err(e) => return report(app, json!({"state": "error", "current": current, "message": e.to_string()})),
    };
    let version = update.version.clone();
    let (mut got, mut shown) = (0u64, 0u64);
    let downloaded = update
        .download(
            |chunk, total| {
                got += chunk as u64;
                let percent = total.map_or(0, |t| got * 100 / t.max(1));
                if percent >= shown + 5 {
                    shown = percent;
                    report(app, json!({"state": "downloading", "current": current, "version": version, "progress": percent}));
                }
            },
            || {},
        )
        .await;
    let bytes = match downloaded {
        Ok(bytes) => bytes,
        Err(e) => return report(app, json!({"state": "error", "current": current, "message": e.to_string()})),
    };
    report(app, json!({"state": "ready", "current": current, "version": version}));
    while !idle(app).await {
        tokio::time::sleep(IDLE_POLL).await;
    }
    report(app, json!({"state": "installing", "current": current, "version": version}));
    let handle = app.clone();
    let _ = tauri::async_runtime::spawn_blocking(move || stop_core(&handle)).await;
    if let Err(e) = update.install(&bytes) {
        eprintln!("update: {e}"); // the core is gone: start again in this version
    }
    app.restart(); // Windows does not get here: the setup has taken over
}

/// Whether nothing runs in the core now (it answers {"type": "idle"}).
async fn idle(app: &AppHandle) -> bool {
    let (answer, answered) = tokio::sync::oneshot::channel();
    *app.state::<Shell>().idle.lock().unwrap() = Some(answer);
    send(app, json!({"call": "idle"}));
    matches!(tokio::time::timeout(Duration::from_secs(10), answered).await, Ok(Ok(true)))
}

fn report(app: &AppHandle, state: Value) {
    send(app, json!({"call": "update", "state": state}));
}
