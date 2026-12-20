//! Native test input for embedded editors in a different web origin.
//! The parent test owns stdin. Never send input to another foreground application.
use std::io::{self, BufRead, IsTerminal};

#[cfg(target_os = "macos")]
use objc2::MainThreadMarker;
#[cfg(target_os = "macos")]
use objc2_app_kit::{NSApplication, NSEvent, NSEventModifierFlags, NSEventType};
#[cfg(target_os = "macos")]
use objc2_foundation::{NSPoint, NSString};
use serde::Deserialize;

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Input {
    Focus {},
    Click { x: f64, y: f64 },
    Key { key: char },
}

pub fn listen(handle: tauri::AppHandle) {
    if io::stdin().is_terminal() || std::env::var_os("TAURI_WEBDRIVER_PORT").is_none() {
        return;
    }
    std::thread::spawn(move || {
        for line in io::stdin().lock().lines().map_while(Result::ok) {
            let Ok(input) = serde_json::from_str::<Input>(&line) else {
                tracing::error!("Invalid native test input");
                break;
            };
            let app = handle.clone();
            #[cfg(any(target_os = "windows", target_os = "linux"))]
            if !matches!(input, Input::Focus {}) {
                await_foreground(&handle);
            }
            if handle
                .run_on_main_thread(move || {
                    if let Err(reason) = dispatch(&app, input) {
                        tracing::error!(reason, "Native test input failed");
                    }
                })
                .is_err()
            {
                break;
            }
        }
    });
}

#[cfg(target_os = "macos")]
fn dispatch(handle: &tauri::AppHandle, input: Input) -> Result<(), &'static str> {
    let marker = MainThreadMarker::new().ok_or("not the main thread")?;
    let app = NSApplication::sharedApplication(marker);
    let window = app
        .windows()
        .iter()
        .find(|window| window.isVisible() && window.canBecomeMainWindow())
        .ok_or("no visible main window")?;
    let number = window.windowNumber();
    let flags = NSEventModifierFlags::empty();
    match input {
        Input::Focus {} => crate::lifecycle::show_main_window(handle),
        Input::Click { x, y } => {
            let size = window.contentLayoutRect().size;
            if !(0.0..size.width).contains(&x) || !(0.0..size.height).contains(&y) {
                return Err("point outside content");
            }
            window.makeKeyAndOrderFront(None);
            let point = NSPoint::new(x, size.height - y);
            for kind in [NSEventType::LeftMouseDown, NSEventType::LeftMouseUp] {
                let event = NSEvent::mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure(
                    kind, point, flags, 0.0, number, None, 0, 1, 1.0
                ).ok_or("could not create mouse event")?;
                window.sendEvent(&event);
            }
        }
        Input::Key { key } => {
            let code = match key {
                'd' => 2,
                'e' => 14,
                's' => 1,
                'k' => 40,
                ' ' => 49,
                '\r' => 36,
                _ => return Err("unsupported test key"),
            };
            let text = NSString::from_str(&key.to_string());
            for kind in [NSEventType::KeyDown, NSEventType::KeyUp] {
                let event = NSEvent::keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode(
                    kind, NSPoint::new(0.0, 0.0), flags, 0.0, number, None, &text, &text, false, code
                ).ok_or("could not create key event")?;
                window.sendEvent(&event);
            }
        }
    }
    Ok(())
}

#[cfg(any(target_os = "windows", target_os = "linux"))]
fn dispatch(handle: &tauri::AppHandle, input: Input) -> Result<(), &'static str> {
    use enigo::{Button, Coordinate, Direction, Enigo, Key, Keyboard, Mouse, Settings};
    use tauri::Manager;

    let window = handle
        .get_webview_window(crate::lifecycle::MAIN_WINDOW)
        .ok_or("main window unavailable")?;
    let focused = || {
        if matches!(window.is_focused(), Ok(true)) || foreground_is_ours() {
            Ok(())
        } else {
            Err("test window must have foreground focus")
        }
    };
    let input_device = || {
        focused()?;
        Enigo::new(&Settings::default()).map_err(|_| "input device unavailable")
    };
    match input {
        Input::Focus {} => {
            crate::lifecycle::show_main_window(handle);
            Ok(())
        }
        Input::Click { x, y } => {
            let mut driver = input_device()?;
            let origin = window.inner_position().map_err(|_| "no content origin")?;
            let size = window.inner_size().map_err(|_| "no content size")?;
            let scale = window.scale_factor().map_err(|_| "no display scale")?;
            let px = (x * scale).round();
            let py = (y * scale).round();
            if !(0.0..f64::from(size.width)).contains(&px)
                || !(0.0..f64::from(size.height)).contains(&py)
            {
                return Err("point outside content");
            }
            driver
                .move_mouse(origin.x + px as i32, origin.y + py as i32, Coordinate::Abs)
                .map_err(|_| "pointer movement failed")?;
            focused()?;
            driver
                .button(Button::Left, Direction::Click)
                .map_err(|_| "click failed")
        }
        Input::Key { key } => {
            let mut driver = input_device()?;
            let key = match key {
                '\r' => Key::Return,
                ' ' => Key::Space,
                'd' | 'e' | 's' | 'k' => Key::Unicode(key),
                _ => return Err("unsupported test key"),
            };
            focused()?;
            driver.key(key, Direction::Click).map_err(|_| "key failed")
        }
    }
}

/// Foreground после `set_focus` приходит асинхронно, а в CI его может перехватить другое окно.
/// Ждём вне главного потока и повторяем запрос фокуса, пока окно не станет активным.
#[cfg(any(target_os = "windows", target_os = "linux"))]
fn await_foreground(handle: &tauri::AppHandle) {
    use std::time::{Duration, Instant};
    use tauri::Manager;

    let Some(window) = handle.get_webview_window(crate::lifecycle::MAIN_WINDOW) else {
        return;
    };
    let deadline = Instant::now() + Duration::from_secs(8);
    while !(matches!(window.is_focused(), Ok(true)) || foreground_is_ours())
        && Instant::now() < deadline
    {
        let again = handle.clone();
        if handle
            .run_on_main_thread(move || crate::lifecycle::show_main_window(&again))
            .is_err()
        {
            return;
        }
        std::thread::sleep(Duration::from_millis(400));
    }
}

/// WebView2 держит клавиатурный фокус в дочернем окне, и флаг фокуса tao тогда ложный.
/// Достаточно, что активное окно системы принадлежит этому процессу.
#[cfg(target_os = "windows")]
#[allow(unsafe_code)]
fn foreground_is_ours() -> bool {
    #[link(name = "user32")]
    extern "system" {
        fn GetForegroundWindow() -> isize;
        fn GetWindowThreadProcessId(hwnd: isize, process: *mut u32) -> u32;
    }
    // SAFETY: оба вызова user32 только читают состояние; указатель ведёт на живую локальную переменную.
    unsafe {
        let hwnd = GetForegroundWindow();
        let mut pid = 0u32;
        hwnd != 0 && GetWindowThreadProcessId(hwnd, &mut pid) != 0 && pid == std::process::id()
    }
}

#[cfg(target_os = "linux")]
fn foreground_is_ours() -> bool {
    false
}
