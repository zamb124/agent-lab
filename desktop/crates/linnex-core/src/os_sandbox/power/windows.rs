//! Подписка на время жизни процесса, включая консольный ACP без HWND.
#![allow(unsafe_code)]
use std::ffi::c_void;
use windows_sys::Win32::System::Power::{
    PowerRegisterSuspendResumeNotification, DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    DEVICE_NOTIFY_CALLBACK, PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND, PBT_APMSUSPEND,
};

unsafe extern "system" fn notify(_: *const c_void, event: u32, _: *const c_void) -> u32 {
    match event {
        PBT_APMSUSPEND => super::gate().suspend(),
        PBT_APMRESUMEAUTOMATIC | PBT_APMRESUMESUSPEND => super::gate().resume(),
        _ => {}
    }
    0
}

pub(super) fn start() -> bool {
    let mut registration = std::ptr::null_mut();
    let mut params = DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS {
        Callback: Some(notify),
        Context: std::ptr::null_mut(),
    };
    // SAFETY: функция копирует адрес статического callback и нулевой контекст.
    unsafe {
        PowerRegisterSuspendResumeNotification(
            DEVICE_NOTIFY_CALLBACK,
            std::ptr::addr_of_mut!(params).cast(),
            &mut registration,
        ) == 0
    }
}

#[cfg(test)]
pub(super) fn simulate_power_event(suspend: bool) {
    let event = if suspend {
        PBT_APMSUSPEND
    } else {
        PBT_APMRESUMEAUTOMATIC
    };
    // SAFETY: the callback only reads the event number and ignores both pointers.
    unsafe { notify(std::ptr::null(), event, std::ptr::null()) };
}
