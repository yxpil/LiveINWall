//! Desktop wallpaper layer injection and guardian.

use std::error::Error;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use raw_window_handle::{HasWindowHandle, RawWindowHandle};
use serde::Serialize;
use tauri::{AppHandle, Manager, WebviewWindow};
use windows::core::{w, BOOL};
use windows::Win32::Foundation::{HWND, LPARAM, POINT, RECT, WPARAM};
use windows::Win32::Graphics::Gdi::ClientToScreen;
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, FindWindowExW, FindWindowW, GetAncestor, GetClassNameW, GetClientRect,
    GetCursorPos, GetForegroundWindow, GetSystemMetrics, GetWindowLongPtrW, GetWindowRect,
    IsWindow, GA_PARENT,
    SendMessageTimeoutW, SetParent, SetWindowLongPtrW, SetWindowPos, ShowWindow, GWL_EXSTYLE,
    GWL_STYLE, HWND_BOTTOM, SM_CXSCREEN, SM_CYSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SMTO_NORMAL, SW_HIDE, SW_SHOW, SWP_NOACTIVATE,
    SWP_NOZORDER, SWP_SHOWWINDOW, WS_CAPTION, WS_EX_APPWINDOW, WS_EX_TOOLWINDOW, WS_POPUP,
    WS_VISIBLE,
};

const SPAWN_WORKERW: u32 = 0x052C; // literal magic message, NOT WM_USER + 0x052C

#[derive(Serialize, Clone)]
pub struct WallpaperStatus {
    pub alive: bool,
    pub paused: bool,
    pub hwnd: String,
    pub worker: String,
    pub repairs: u32,
}

struct WallpaperState {
    hwnd: isize,
    worker: isize,
    wx: i32,
    wy: i32,
    ww: i32,
    wh: i32,
    paused: bool,
    repairs: u32,
}

/// Shared handle used by the tray menu and settings commands.
#[derive(Clone)]
pub struct WallpaperControl {
    state: Arc<Mutex<WallpaperState>>,
}

impl WallpaperControl {
    /// Toggle pause and return the new paused state.
    pub fn toggle_pause(&self) -> bool {
        let mut state = self.state.lock().unwrap();
        state.paused = !state.paused;
        let hwnd = HWND(state.hwnd as *mut std::ffi::c_void);
        unsafe {
            if state.paused {
                let _ = ShowWindow(hwnd, SW_HIDE);
            } else {
                let _ = ShowWindow(hwnd, SW_SHOW);
                let _ = SetWindowPos(
                    hwnd,
                    Some(HWND_BOTTOM),
                    state.wx,
                    state.wy,
                    state.ww,
                    state.wh,
                    SWP_NOACTIVATE | SWP_NOZORDER,
                );
            }
        }
        state.paused
    }

    pub fn status(&self) -> WallpaperStatus {
        let state = self.state.lock().unwrap();
        let alive = unsafe { IsWindow(Some(HWND(state.hwnd as *mut std::ffi::c_void))).0 != 0 };
        WallpaperStatus {
            alive,
            paused: state.paused,
            hwnd: format!("0x{:x}", state.hwnd as usize),
            worker: format!("0x{:x}", state.worker as usize),
            repairs: state.repairs,
        }
    }

    /// Guardian: keep the wallpaper parented to the *current* icon container
    /// and pinned to the bottom of it. Explorer recreates SHELLDLL_DefView on
    /// restart and on some cold boots; when that happens our window is either
    /// orphaned or left as a sibling of the new DefView (which puts it on top
    /// of the icons). Re-parent whenever the expected host is gone OR our
    /// actual parent no longer matches it.
    pub fn guard(&self) -> bool {
        let mut state = self.state.lock().unwrap();
        let hwnd = HWND(state.hwnd as *mut std::ffi::c_void);
        unsafe {
            if IsWindow(Some(hwnd)).0 == 0 {
                return false;
            }
            // Re-resolve every tick: explorer may have recreated DefView.
            let Some(new_host) = locate_desktop_layer() else {
                return false;
            };
            // Already parented to the current icon container — nothing to do.
            if GetAncestor(hwnd, GA_PARENT).0 == new_host.0 {
                return false;
            }

            let _ = SetParent(hwnd, Some(new_host));
            if let Some((wx, wy, ww, wh)) = expanded_bounds(hwnd) {
                let _ = SetWindowPos(
                    hwnd,
                    Some(HWND_BOTTOM),
                    wx,
                    wy,
                    ww,
                    wh,
                    SWP_NOACTIVATE | SWP_SHOWWINDOW,
                );
                state.wx = wx;
                state.wy = wy;
                state.ww = ww;
                state.wh = wh;
            }
            state.worker = new_host.0 as isize;
            state.repairs += 1;
            true
        }
    }
}

/// Locate the wallpaper host WorkerW.
///
/// Windows creates a dedicated WorkerW when Progman receives 0x052C. That
/// WorkerW sits *below* SHELLDLL_DefView in Progman's child Z order and is the
/// correct wallpaper host: the wallpaper becomes a child of it, so the desktop
/// icons (inside DefView) stay on top, while the WebView still renders (unlike
/// parenting into DefView itself, whose opaque background hides the WebView).
unsafe fn locate_desktop_layer() -> Option<HWND> {
    // Fast path: use the WorkerW explorer already created.
    if let Some(worker) = find_workerw_host() {
        return Some(worker);
    }

    // Missing (e.g. cold boot or explorer restart): ask explorer to spawn it.
    let progman = FindWindowW(w!("Progman"), w!("Program Manager")).ok()?;
    let mut result: usize = 0;
    let _ = SendMessageTimeoutW(
        progman,
        SPAWN_WORKERW,
        WPARAM(0),
        LPARAM(0),
        SMTO_NORMAL,
        1000,
        Some(&mut result),
    );
    find_workerw_host()
}

/// Find the WorkerW that shares Progman's child list with SHELLDLL_DefView.
/// It is created just after DefView and sits below it in Z order, making it
/// the correct wallpaper host. Does not mutate desktop state.
unsafe fn find_workerw_host() -> Option<HWND> {
    let progman = FindWindowW(w!("Progman"), w!("Program Manager")).ok()?;
    if let Ok(defview) = FindWindowExW(Some(progman), None, w!("SHELLDLL_DefView"), None) {
        if !defview.0.is_null() {
            // WorkerW created right after DefView (below it in Z order).
            if let Ok(worker) = FindWindowExW(Some(progman), Some(defview), w!("WorkerW"), None) {
                if !worker.0.is_null() {
                    return Some(worker);
                }
            }
            // Fall back to any Progman child WorkerW.
            if let Ok(worker) = FindWindowExW(Some(progman), None, w!("WorkerW"), None) {
                if !worker.0.is_null() {
                    return Some(worker);
                }
            }
        }
    }

    // Some builds parent DefView under a top-level WorkerW instead of Progman.
    let mut found: Option<HWND> = None;
    let _ = EnumWindows(
        Some(find_workerw),
        LPARAM(&mut found as *mut Option<HWND> as isize),
    );
    found
}

unsafe extern "system" fn find_workerw(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let found = &mut *(lparam.0 as *mut Option<HWND>);
    if let Ok(defview) = FindWindowExW(Some(hwnd), None, w!("SHELLDLL_DefView"), None) {
        if !defview.0.is_null() {
            // WorkerW that is a sibling of DefView under the same host.
            if let Ok(worker) = FindWindowExW(Some(hwnd), Some(defview), w!("WorkerW"), None) {
                if !worker.0.is_null() {
                    *found = Some(worker);
                    return BOOL(0);
                }
            }
            // Or the top-level WorkerW following the DefView host.
            if let Ok(worker) = FindWindowExW(None, Some(hwnd), w!("WorkerW"), None) {
                if !worker.0.is_null() {
                    *found = Some(worker);
                    return BOOL(0);
                }
            }
        }
    }
    BOOL(1)
}

/// Expand the window so its *client* area covers the virtual desktop exactly.
unsafe fn expanded_bounds(hwnd: HWND) -> Option<(i32, i32, i32, i32)> {
    let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
    let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
    let vw = GetSystemMetrics(SM_CXVIRTUALSCREEN);
    let vh = GetSystemMetrics(SM_CYVIRTUALSCREEN);

    let mut wr = RECT::default();
    let mut cr = RECT::default();
    let mut origin = POINT { x: 0, y: 0 };
    GetWindowRect(hwnd, &mut wr).ok()?;
    GetClientRect(hwnd, &mut cr).ok()?;
    if ClientToScreen(hwnd, &mut origin).0 == 0 {
        return None;
    }
    let ml = (origin.x - wr.left).max(0);
    let mt = (origin.y - wr.top).max(0);
    let mr = (wr.right - origin.x - cr.right).max(0);
    let mb = (wr.bottom - origin.y - cr.bottom).max(0);
    Some((vx - ml, vy - mt, vw + ml + mr, vh + mt + mb))
}

/// True for windows that belong to the desktop shell itself. These windows
/// cover the whole screen (Progman / WorkerW / DefView / icon list) but are
/// NOT fullscreen applications — hiding the wallpaper for them would black out
/// the desktop the moment the user clicks an empty spot.
unsafe fn is_desktop_window(hwnd: HWND) -> bool {
    let mut buf = [0u16; 256];
    let n = GetClassNameW(hwnd, &mut buf);
    if n <= 0 {
        return false;
    }
    let name = String::from_utf16_lossy(&buf[..n as usize]);
    matches!(
        name.as_str(),
        "Progman"
            | "WorkerW"
            | "SHELLDLL_DefView"
            | "SysListView32"
            | "Shell_TrayWnd"
            | "Shell_SecondaryTrayWnd"
    )
}

fn webview_hwnd(window: &WebviewWindow) -> Result<HWND, Box<dyn Error>> {
    let handle = window
        .window_handle()
        .map_err(|e| -> Box<dyn Error> { format!("window_handle: {e}").into() })?;
    match handle.as_raw() {
        RawWindowHandle::Win32(w) => Ok(HWND(w.hwnd.get() as *mut std::ffi::c_void)),
        other => Err(format!("unsupported window handle: {other:?}").into()),
    }
}

/// Attach the window to the desktop wallpaper layer and start watching for
/// fullscreen apps (hide ourselves so games/videos are not covered).
pub fn attach_to_desktop(window: &WebviewWindow) -> Result<WallpaperControl, Box<dyn Error>> {
    unsafe {
        let hwnd = webview_hwnd(window)?;
        // On cold boot explorer may not have created SHELLDLL_DefView yet.
        // Retry briefly instead of panicking and leaving no wallpaper at all.
        let mut worker = None;
        for _ in 0..30 {
            worker = locate_desktop_layer();
            if worker.is_some() {
                break;
            }
            std::thread::sleep(Duration::from_millis(200));
        }
        let Some(worker) = worker else {
            return Err("no desktop wallpaper layer found (SHELLDLL_DefView)".into());
        };

        // Strip window chrome and taskbar presence.
        SetWindowLongPtrW(hwnd, GWL_STYLE, (WS_POPUP | WS_VISIBLE).0 as isize);
        let old_ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        let exstyle = (old_ex & !WS_EX_APPWINDOW.0 as isize) | WS_EX_TOOLWINDOW.0 as isize;
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, exstyle);
        SetParent(hwnd, Some(worker))
            .map_err(|e| -> Box<dyn Error> { format!("SetParent: {e}").into() })?;

        let (wx, wy, ww, wh) = expanded_bounds(hwnd).ok_or("failed to measure window margins")?;
        SetWindowPos(
            hwnd,
            Some(HWND_BOTTOM),
            wx,
            wy,
            ww,
            wh,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        .map_err(|e| -> Box<dyn Error> { format!("SetWindowPos: {e}").into() })?;

        eprintln!(
            "LiveINWall: attached hwnd={hwnd:?} into WorkerW={worker:?}; client covers {ww}x{wh} at {wx},{wy}"
        );

        let state = Arc::new(Mutex::new(WallpaperState {
            hwnd: hwnd.0 as isize,
            worker: worker.0 as isize,
            wx,
            wy,
            ww,
            wh,
            paused: false,
            repairs: 0,
        }));

        // Fullscreen avoidance runs on its own loop and reads shared state.
        let watcher = state.clone();
        let primary_w = GetSystemMetrics(SM_CXSCREEN);
        let primary_h = GetSystemMetrics(SM_CYSCREEN);
        std::thread::spawn(move || {
            let mut hidden = false;
            loop {
                std::thread::sleep(Duration::from_millis(400));
                let (hwnd_raw, wx, wy, ww, wh, paused) = {
                    let s = watcher.lock().unwrap();
                    (s.hwnd, s.wx, s.wy, s.ww, s.wh, s.paused)
                };
                let hwnd = HWND(hwnd_raw as *mut std::ffi::c_void);
                if paused {
                    if !hidden {
                        let _ = ShowWindow(hwnd, SW_HIDE);
                        hidden = true;
                    }
                    continue;
                }
                let fg = GetForegroundWindow();
                if fg.0.is_null() {
                    continue;
                }
                // Clicking the desktop makes Progman/WorkerW the foreground
                // window. They are screen-sized but are not fullscreen apps.
                if fg.0 as isize == hwnd_raw || is_desktop_window(fg) {
                    if hidden {
                        let _ = ShowWindow(hwnd, SW_SHOW);
                        let _ = SetWindowPos(
                            hwnd,
                            Some(HWND_BOTTOM),
                            wx,
                            wy,
                            ww,
                            wh,
                            SWP_NOACTIVATE | SWP_NOZORDER,
                        );
                        hidden = false;
                    }
                    continue;
                }
                let mut rect = RECT::default();
                if GetWindowRect(fg, &mut rect).is_err() {
                    continue;
                }
                // A maximized window keeps its caption bar; only borderless
                // windows that fill the primary screen are treated as fullscreen.
                let style = GetWindowLongPtrW(fg, GWL_STYLE) as u32;
                let fullscreen = (style & WS_CAPTION.0) == 0
                    && rect.right - rect.left >= primary_w
                    && rect.bottom - rect.top >= primary_h;
                if fullscreen && !hidden {
                    let _ = ShowWindow(hwnd, SW_HIDE);
                    hidden = true;
                } else if !fullscreen && hidden {
                    let _ = ShowWindow(hwnd, SW_SHOW);
                    let _ = SetWindowPos(
                        hwnd,
                        Some(HWND_BOTTOM),
                        wx,
                        wy,
                        ww,
                        wh,
                        SWP_NOACTIVATE | SWP_NOZORDER,
                    );
                    hidden = false;
                }
            }
        });

        Ok(WallpaperControl { state })
    }
}

/// Feed the physical cursor position into the wallpaper page.
///
/// The wallpaper window is parented below the desktop icon layer, so pointer
/// events land on Progman / SysListView32 and never reach the WebView. Polling
/// the real cursor and injecting normalized coordinates is the only reliable
/// way to make interactive wallpapers follow the mouse.
pub fn start_mouse_pulse(app: AppHandle) {
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_millis(40));
        unsafe {
            let mut pt = POINT::default();
            if GetCursorPos(&mut pt).is_err() {
                continue;
            }
            let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
            let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
            let vw = GetSystemMetrics(SM_CXVIRTUALSCREEN);
            let vh = GetSystemMetrics(SM_CYVIRTUALSCREEN);
            if vw <= 0 || vh <= 0 {
                continue;
            }
            let nx = ((pt.x - vx) as f64 / vw as f64 - 0.5) * 2.0;
            let ny = ((pt.y - vy) as f64 / vh as f64 - 0.5) * 2.0;
            if let Some(window) = app.get_webview_window("main") {
                let js = format!(
                    "(function(x,y){{if(window.LIVEINWALL_HOVER!==false){{if(window.__LIVEINWALL_MOUSE__)window.__LIVEINWALL_MOUSE__(x,y);var cx=(x+1)*window.innerWidth/2,cy=(y+1)*window.innerHeight/2;window.dispatchEvent(new PointerEvent('pointermove',{{clientX:cx,clientY:cy,bubbles:true,pointerId:1}}));window.dispatchEvent(new MouseEvent('mousemove',{{clientX:cx,clientY:cy,bubbles:true}}));}}}})({nx:.4},{ny:.4})"
                );
                let _ = window.eval(js);
            }
        }
    });
}
