#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod wallpaper;

use std::error::Error;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use serde::{Deserialize, Serialize};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{App, AppHandle, Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder, Wry};
use windows::core::w;
use windows::Win32::Foundation::ERROR_SUCCESS;
use windows::Win32::System::Registry::{
    RegCloseKey, RegDeleteValueW, RegOpenKeyExW, RegQueryValueExW, RegSetValueExW, HKEY,
    HKEY_CURRENT_USER, KEY_QUERY_VALUE, KEY_SET_VALUE, REG_SZ,
};

use wallpaper::WallpaperStatus;

const DEFAULT_SOURCE: &str = "index.html";
static DEFAULT_URL: OnceLock<Url> = OnceLock::new();

#[derive(Serialize, Deserialize, Clone)]
struct Config {
    source: String,
    #[serde(default = "default_acceleration")]
    acceleration: String,
    #[serde(default = "default_hover")]
    hover: bool,
}

fn default_acceleration() -> String {
    "auto".to_string()
}

fn default_hover() -> bool {
    true
}

#[derive(Serialize)]
struct WallpaperItem {
    name: String,
    source: String,
}

#[derive(Serialize)]
struct PanelState {
    current: String,
    acceleration: String,
    hover: bool,
    wallpapers: Vec<WallpaperItem>,
    autostart: bool,
    status: WallpaperStatus,
    config_path: String,
    wallpapers_dir: String,
}

struct TrayStatus {
    wallpaper: MenuItem<Wry>,
    guard: MenuItem<Wry>,
    autostart: MenuItem<Wry>,
    acceleration: MenuItem<Wry>,
    hover: MenuItem<Wry>,
}

fn prepare_environment() {
    for key in [
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
    ] {
        std::env::remove_var(key);
    }

    // --no-sandbox is required by WebView2 on this machine. Acceleration mode
    // is applied at process start; changes take effect after a restart.
    let cfg = load_config();
    // The wallpaper WebView sits below the desktop icon layer, so Chromium
    // considers it occluded and throttles/stops requestAnimationFrame. Keep it
    // rendering at full speed or animations and mouse parallax freeze.
    let mut args = vec![
        "--no-sandbox".to_string(),
        "--disable-backgrounding-occluded-windows".to_string(),
        "--disable-renderer-backgrounding".to_string(),
        "--disable-background-timer-throttling".to_string(),
        "--disable-features=CalculateNativeWinOcclusion".to_string(),
    ];
    match cfg.acceleration.as_str() {
        "compatible" => args.push("--disable-gpu".to_string()),
        "power" => {
            args.push("--disable-gpu".to_string());
            args.push("--disable-accelerated-2d-canvas".to_string());
            args.push("--disable-renderer-backgrounding".to_string());
        }
        _ => {}
    }
    let existing = std::env::var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS").unwrap_or_default();
    let merged = format!("{} {}", existing, args.join(" ")).trim().to_string();
    std::env::set_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", merged);
}

fn exe_dir() -> PathBuf {
    std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .unwrap_or_else(|| PathBuf::from("."))
}

fn config_path() -> PathBuf {
    exe_dir().join("config.json")
}

fn wallpapers_dir() -> PathBuf {
    exe_dir().join("wallpapers")
}

fn default_config() -> Config {
    Config {
        source: DEFAULT_SOURCE.to_string(),
        acceleration: default_acceleration(),
        hover: default_hover(),
    }
}

fn load_config() -> Config {
    let Ok(text) = fs::read_to_string(config_path()) else {
        return default_config();
    };
    serde_json::from_str::<Config>(&text).unwrap_or_else(|_| default_config())
}

fn save_config(cfg: &Config) -> Result<(), String> {
    let json = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    fs::write(config_path(), json).map_err(|e| e.to_string())
}

fn source_to_url(source: &str) -> Result<Option<Url>, String> {
    if source.is_empty() || source == DEFAULT_SOURCE {
        return Ok(DEFAULT_URL.get().cloned());
    }
    let lower = source.to_ascii_lowercase();
    if lower.starts_with("http://") || lower.starts_with("https://") || lower.starts_with("file://") {
        let url = Url::parse(source).map_err(|e| format!("网址格式错误: {e}"))?;
        return Ok(Some(url));
    }
    if lower.contains("://") {
        return Err(format!(
            "不支持的网址协议: {}",
            source.split("://").next().unwrap_or("")
        ));
    }
    let path = Path::new(source);
    let path = if path.is_absolute() {
        path.to_path_buf()
    } else {
        exe_dir().join(path)
    };
    let path = fs::canonicalize(&path).map_err(|e| format!("找不到网页文件: {e}"))?;
    if !path.is_file() {
        return Err("选择的不是文件".to_string());
    }
    Url::from_file_path(path)
        .map(Some)
        .map_err(|_| "路径无法转换为网址".to_string())
}

fn list_wallpapers() -> Vec<WallpaperItem> {
    let dir = wallpapers_dir();
    let Ok(entries) = fs::read_dir(dir) else {
        return Vec::new();
    };
    let mut items: Vec<WallpaperItem> = entries
        .filter_map(Result::ok)
        .filter_map(|entry| {
            let path = entry.path();
            if !path.is_file() {
                return None;
            }
            let ext = path
                .extension()
                .and_then(|e| e.to_str())
                .unwrap_or("")
                .to_ascii_lowercase();
            if ext != "html" && ext != "htm" {
                return None;
            }
            Some(WallpaperItem {
                name: path.file_name()?.to_string_lossy().into_owned(),
                source: path.to_string_lossy().into_owned(),
            })
        })
        .collect();
    items.sort_by(|a, b| a.name.cmp(&b.name));
    items
}

fn open_run_key() -> Result<HKEY, Box<dyn Error>> {
    let mut key = Default::default();
    let code = unsafe {
        RegOpenKeyExW(
            HKEY_CURRENT_USER,
            w!("Software\\Microsoft\\Windows\\CurrentVersion\\Run"),
            None,
            KEY_SET_VALUE | KEY_QUERY_VALUE,
            &mut key,
        )
    };
    if code != ERROR_SUCCESS {
        return Err(format!("RegOpenKeyExW: {code:?}").into());
    }
    Ok(key)
}

fn set_autostart(enable: bool) -> Result<(), Box<dyn Error>> {
    let key = open_run_key()?;
    let result = unsafe {
        if enable {
            let exe = std::env::current_exe()?;
            let quoted = format!("\"{}\"", exe.to_string_lossy());
            let wide: Vec<u16> = quoted.encode_utf16().chain(std::iter::once(0)).collect();
            let bytes = std::slice::from_raw_parts(wide.as_ptr() as *const u8, wide.len() * 2);
            RegSetValueExW(key, w!("LiveINWall"), None, REG_SZ, Some(bytes))
        } else {
            RegDeleteValueW(key, w!("LiveINWall"))
        }
    };
    unsafe {
        let _ = RegCloseKey(key);
    }
    if result != ERROR_SUCCESS {
        return Err(format!("autostart registry write: {result:?}").into());
    }
    Ok(())
}

fn autostart_enabled() -> bool {
    let Ok(key) = open_run_key() else {
        return false;
    };
    let result = unsafe { RegQueryValueExW(key, w!("LiveINWall"), None, None, None, None) };
    unsafe {
        let _ = RegCloseKey(key);
    }
    result == ERROR_SUCCESS
}

fn short(text: &str, limit: usize) -> String {
    if text.chars().count() <= limit {
        return text.to_string();
    }
    let head: String = text.chars().take(limit - 1).collect();
    format!("{head}…")
}

fn apply_hover(app: &AppHandle, hover: bool) {
    if let Some(window) = app.get_webview_window("main") {
        let js = format!(
            "window.LIVEINWALL_HOVER={hover};window.dispatchEvent(new CustomEvent('liveinwall-hover',{{detail:{hover}}}));"
        );
        let _ = window.eval(js);
    }
}

fn update_tray_status(app: &AppHandle) {
    let Some(handles) = app.try_state::<Arc<Mutex<TrayStatus>>>() else {
        return;
    };
    let cfg = load_config();
    let status = app.state::<wallpaper::WallpaperControl>().status();
    let handles = handles.lock().unwrap();
    let _ = handles.wallpaper.set_text(format!("壁纸：{}", short(&cfg.source, 24)));
    let _ = handles.guard.set_text(format!(
        "守护：{} · 修复 {} 次",
        if status.alive { "运行中" } else { "壁纸窗口丢失" },
        status.repairs
    ));
    let _ = handles
        .autostart
        .set_text(format!("开机自启：{}", if autostart_enabled() { "开" } else { "关" }));
    let _ = handles.acceleration.set_text(format!(
        "加速方式：{}",
        match cfg.acceleration.as_str() {
            "compatible" => "兼容（禁用 GPU）",
            "power" => "省电",
            "gpu" => "GPU 加速",
            _ => "自动",
        }
    ));
    let _ = handles
        .hover
        .set_text(format!("悬浮感知：{}", if cfg.hover { "开" } else { "关" }));
}

fn open_control_panel(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("control") {
        let _ = window.show();
        let _ = window.set_focus();
        return;
    }
    let result = WebviewWindowBuilder::new(
        app,
        "control",
        WebviewUrl::App("control.html".into()),
    )
    .title("LiveINWall 控制台")
    .inner_size(860.0, 660.0)
    .min_inner_size(720.0, 540.0)
    .center()
    .decorations(false)
    .resizable(true)
    .skip_taskbar(false)
    .build();
    if let Err(e) = result {
        eprintln!("LiveINWall: failed to open control panel: {e}");
    }
}

#[tauri::command]
fn panel_state(app: AppHandle) -> Result<PanelState, String> {
    let dir = wallpapers_dir();
    let _ = fs::create_dir_all(&dir);
    let cfg = load_config();
    Ok(PanelState {
        current: cfg.source,
        acceleration: cfg.acceleration,
        hover: cfg.hover,
        wallpapers: list_wallpapers(),
        autostart: autostart_enabled(),
        status: app.state::<wallpaper::WallpaperControl>().status(),
        config_path: config_path().to_string_lossy().into_owned(),
        wallpapers_dir: dir.to_string_lossy().into_owned(),
    })
}

#[tauri::command]
fn pick_html() -> Option<String> {
    rfd::FileDialog::new()
        .add_filter("网页文件", &["html", "htm"])
        .pick_file()
        .map(|p| p.to_string_lossy().into_owned())
}

#[tauri::command]
fn set_wallpaper(source: String, app: AppHandle) -> Result<(), String> {
    let url = source_to_url(&source)?;
    let mut cfg = load_config();
    cfg.source = source;
    save_config(&cfg)?;
    let window = app
        .get_webview_window("main")
        .ok_or_else(|| "壁纸窗口不存在".to_string())?;
    match url {
        Some(url) => window.navigate(url).map_err(|e| e.to_string())?,
        None => window.reload().map_err(|e| e.to_string())?,
    }
    apply_hover(&app, cfg.hover);
    update_tray_status(&app);
    Ok(())
}

#[tauri::command]
fn preview_wallpaper(source: String, app: AppHandle) -> Result<(), String> {
    let url = source_to_url(&source)?;
    let window = app
        .get_webview_window("main")
        .ok_or_else(|| "壁纸窗口不存在".to_string())?;
    match url {
        Some(url) => window.navigate(url).map_err(|e| e.to_string())?,
        None => window.reload().map_err(|e| e.to_string())?,
    }
    Ok(())
}

#[tauri::command]
fn end_preview(restore: String, app: AppHandle) -> Result<(), String> {
    set_wallpaper(restore, app)
}

#[tauri::command]
fn add_to_library() -> Result<Option<String>, String> {
    let Some(picked) = rfd::FileDialog::new()
        .add_filter("网页文件", &["html", "htm"])
        .pick_file()
    else {
        return Ok(None);
    };
    let dir = wallpapers_dir();
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let name = picked
        .file_name()
        .ok_or_else(|| "文件名无效".to_string())?
        .to_string_lossy()
        .into_owned();
    let mut dest = dir.join(&name);
    if dest.exists() {
        let stem = picked.file_stem().unwrap_or_default().to_string_lossy();
        let ext = picked.extension().unwrap_or_default().to_string_lossy();
        let stamp = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs();
        dest = dir.join(format!("{stem}_{stamp}.{ext}"));
    }
    fs::copy(&picked, &dest).map_err(|e| e.to_string())?;
    Ok(Some(dest.to_string_lossy().into_owned()))
}

#[tauri::command]
fn edit_wallpaper(source: String) -> Result<(), String> {
    let path = Path::new(&source);
    let path = if path.is_absolute() {
        path.to_path_buf()
    } else {
        exe_dir().join(path)
    };
    let path = fs::canonicalize(path).map_err(|e| e.to_string())?;
    std::process::Command::new("notepad.exe")
        .arg(path)
        .spawn()
        .map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
fn reload_wallpaper(app: AppHandle) -> Result<(), String> {
    let window = app
        .get_webview_window("main")
        .ok_or_else(|| "壁纸窗口不存在".to_string())?;
    window.reload().map_err(|e| e.to_string())
}

#[tauri::command]
fn toggle_pause(app: AppHandle) -> bool {
    let paused = app.state::<wallpaper::WallpaperControl>().toggle_pause();
    update_tray_status(&app);
    paused
}

#[tauri::command]
fn toggle_autostart(app: AppHandle) -> Result<bool, String> {
    let next = !autostart_enabled();
    set_autostart(next).map_err(|e| e.to_string())?;
    update_tray_status(&app);
    Ok(next)
}

#[tauri::command]
fn set_settings(acceleration: String, hover: bool, app: AppHandle) -> Result<(), String> {
    if !matches!(acceleration.as_str(), "auto" | "gpu" | "compatible" | "power") {
        return Err("未知加速方式".to_string());
    }
    let mut cfg = load_config();
    cfg.acceleration = acceleration;
    cfg.hover = hover;
    save_config(&cfg)?;
    apply_hover(&app, hover);
    update_tray_status(&app);
    Ok(())
}

#[tauri::command]
fn open_wallpapers_dir() -> Result<(), String> {
    let dir = wallpapers_dir();
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    std::process::Command::new("explorer.exe")
        .arg(&dir)
        .spawn()
        .map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
fn window_minimize(window: WebviewWindow) -> Result<(), String> {
    window.minimize().map_err(|e| e.to_string())
}

#[tauri::command]
fn window_maximize(window: WebviewWindow) -> Result<(), String> {
    let full = window.is_fullscreen().unwrap_or(false);
    window.set_fullscreen(!full).map_err(|e| e.to_string())
}

#[tauri::command]
fn window_close(window: WebviewWindow) -> Result<(), String> {
    window.close().map_err(|e| e.to_string())
}

fn build_tray(app: &App) -> Result<(), Box<dyn Error>> {
    let wallpaper_status = MenuItem::with_id(app, "status_wallpaper", "壁纸：—", false, None::<&str>)?;
    let guard_status = MenuItem::with_id(app, "status_guard", "守护：—", false, None::<&str>)?;
    let autostart_status =
        MenuItem::with_id(app, "status_autostart", "开机自启：—", false, None::<&str>)?;
    let accel_status = MenuItem::with_id(app, "status_accel", "加速方式：—", false, None::<&str>)?;
    let hover_status = MenuItem::with_id(app, "status_hover", "悬浮感知：—", false, None::<&str>)?;

    let panel = MenuItem::with_id(app, "panel", "打开控制台", true, None::<&str>)?;
    let toggle = MenuItem::with_id(app, "toggle", "暂停 / 恢复", true, None::<&str>)?;
    let reload = MenuItem::with_id(app, "reload", "重载壁纸", true, None::<&str>)?;
    let autostart = MenuItem::with_id(app, "autostart", "切换开机自启", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;

    let menu = Menu::with_items(
        app,
        &[
            &wallpaper_status,
            &guard_status,
            &autostart_status,
            &accel_status,
            &hover_status,
            &panel,
            &toggle,
            &reload,
            &autostart,
            &quit,
        ],
    )?;
    let icon = app
        .default_window_icon()
        .expect("app icon is configured in tauri.conf.json")
        .clone();

    app.manage(Arc::new(Mutex::new(TrayStatus {
        wallpaper: wallpaper_status,
        guard: guard_status,
        autostart: autostart_status,
        acceleration: accel_status,
        hover: hover_status,
    })));

    TrayIconBuilder::new()
        .icon(icon)
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app: &AppHandle, event| match event.id.as_ref() {
            "panel" => open_control_panel(app),
            "toggle" => {
                let state = app.state::<wallpaper::WallpaperControl>();
                state.toggle_pause();
                update_tray_status(app);
            }
            "reload" => {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.reload();
                }
            }
            "autostart" => {
                if let Err(e) = set_autostart(!autostart_enabled()) {
                    eprintln!("LiveINWall: autostart toggle failed: {e}");
                }
                update_tray_status(app);
            }
            "quit" => app.exit(0),
            _ => {}
        })
        .build(app)?;
    Ok(())
}

fn main() {
    prepare_environment();

    // In this environment Tauri never emits RuntimeRunEvent::Ready, so the
    // Builder::setup hook never fires. Build explicitly, inject the wallpaper,
    // then enter the event loop.
    let app = tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            panel_state,
            pick_html,
            set_wallpaper,
            preview_wallpaper,
            end_preview,
            add_to_library,
            edit_wallpaper,
            reload_wallpaper,
            toggle_pause,
            toggle_autostart,
            set_settings,
            open_wallpapers_dir,
            window_minimize,
            window_maximize,
            window_close,
        ])
        .build(tauri::generate_context!())
        .expect("failed to build Tauri app");

    let app_handle = app.handle();
    let cfg = load_config();
    let window = WebviewWindowBuilder::new(
        &app,
        "main",
        WebviewUrl::App(DEFAULT_SOURCE.into()),
    )
    .title("LiveINWall")
    .decorations(false)
    .skip_taskbar(true)
    .resizable(false)
    .visible(true)
    .initialization_script(format!("window.LIVEINWALL_HOVER = {};", cfg.hover))
    .build()
    .expect("failed to create webview window");

    if let Ok(url) = window.url() {
        let _ = DEFAULT_URL.set(url);
    }

    let control = wallpaper::attach_to_desktop(&window).expect("wallpaper attach failed");
    app.manage(control);

    match source_to_url(&cfg.source) {
        Ok(Some(url)) => {
            if let Err(e) = window.navigate(url) {
                eprintln!("LiveINWall: failed to load saved wallpaper: {e}");
            }
        }
        Ok(None) => {}
        Err(e) => eprintln!("LiveINWall: invalid saved wallpaper: {e}"),
    }
    apply_hover(&app_handle, cfg.hover);
    wallpaper::start_mouse_pulse(app_handle.clone());

    if let Err(e) = set_autostart(true) {
        eprintln!("LiveINWall: failed to enable autostart: {e}");
    }
    build_tray(&app).expect("failed to build tray");
    update_tray_status(&app_handle);

    // Guardian: repair the wallpaper layer if explorer recreates WorkerW.
    let guard_app = app_handle.clone();
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(1));
        if guard_app.state::<wallpaper::WallpaperControl>().guard() {
            eprintln!("LiveINWall: guardian repaired wallpaper layer");
        }
        update_tray_status(&guard_app);
    });

    if std::env::var_os("LIVEINWALL_SHOW_PANEL").is_some() {
        let handle = app.handle();
        open_control_panel(&handle);
    }

    app.run(|_, _| {});
}
