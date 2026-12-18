//! IOKit работает и в ACP без AppKit. Подписка живёт до завершения процесса.
#![allow(unsafe_code)]
use std::ffi::c_void;
use std::sync::atomic::{AtomicU32, Ordering};

type Port = *mut c_void;
static CONNECTION: AtomicU32 = AtomicU32::new(0);

#[link(name = "IOKit", kind = "framework")]
extern "C" {
    fn IORegisterForSystemPower(
        context: Port,
        port: *mut Port,
        callback: extern "C" fn(Port, u32, u32, Port),
        notifier: *mut u32,
    ) -> u32;
    fn IONotificationPortGetRunLoopSource(port: Port) -> Port;
    fn IOAllowPowerChange(connection: u32, token: isize) -> i32;
}

#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    static kCFRunLoopDefaultMode: Port;
    fn CFRunLoopGetCurrent() -> Port;
    fn CFRunLoopAddSource(run_loop: Port, source: Port, mode: Port);
    fn CFRunLoopRun();
}

// IOKit/IOMessage.h, iokit_common_msg
const CAN_SLEEP: u32 = 0xe000_0270;
const WILL_SLEEP: u32 = 0xe000_0280;
const SLEEP_CANCELLED: u32 = 0xe000_0290;
const POWERED_ON: u32 = 0xe000_0300;

extern "C" fn notify(_: Port, _: u32, message: u32, token: Port) {
    match message {
        WILL_SLEEP | CAN_SLEEP => {
            // Запрос возможности сна ещё не означает переход в сон.
            if message == WILL_SLEEP {
                super::gate().suspend();
            }
            // SAFETY: IOKit передал одноразовый идентификатор уведомления.
            unsafe { IOAllowPowerChange(CONNECTION.load(Ordering::Acquire), token as isize) };
        }
        SLEEP_CANCELLED | POWERED_ON => super::gate().resume(),
        _ => {}
    }
}

pub(super) fn start() -> bool {
    let (ready, status) = std::sync::mpsc::sync_channel(1);
    let listener = std::thread::Builder::new()
        .name("shell-power".into())
        .spawn(move || {
            let mut port = std::ptr::null_mut();
            let mut notifier = 0;
            // SAFETY: выходные указатели действительны до возврата функций.
            // Все объекты принадлежат выделенному потоку, callback не заимствует стек.
            unsafe {
                let connection = IORegisterForSystemPower(
                    std::ptr::null_mut(),
                    &mut port,
                    notify,
                    &mut notifier,
                );
                if connection == 0 || port.is_null() {
                    return;
                }
                let source = IONotificationPortGetRunLoopSource(port);
                if source.is_null() {
                    return;
                }
                CONNECTION.store(connection, Ordering::Release);
                CFRunLoopAddSource(CFRunLoopGetCurrent(), source, kCFRunLoopDefaultMode);
                let _sent = ready.send(());
                CFRunLoopRun();
            }
        });
    listener.is_ok() && status.recv_timeout(super::DRAIN).is_ok()
}
