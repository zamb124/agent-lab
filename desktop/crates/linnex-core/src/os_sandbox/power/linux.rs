//! logind: удерживаем только короткую задержку на остановку, не блокируем сон.
use dbus::arg::OwnedFd;
use dbus::blocking::{stdintf::org_freedesktop_dbus::Properties as _, Connection};
use dbus::message::MatchRule;
use std::time::Duration;

const LOGIN: &str = "org.freedesktop.login1";
const PATH: &str = "/org/freedesktop/login1";
const MANAGER: &str = "org.freedesktop.login1.Manager";

fn inhibit(bus: &Connection) -> Option<OwnedFd> {
    let result: Result<(OwnedFd,), _> = bus.with_proxy(LOGIN, PATH, super::DRAIN).method_call(
        MANAGER,
        "Inhibit",
        (
            "sleep",
            crate::brand::PRODUCT_NAME,
            "Stop active local commands",
            "delay",
        ),
    );
    match result {
        Ok((fd,)) => Some(fd),
        Err(error) => {
            tracing::warn!(%error, "logind did not grant sleep delay");
            None
        }
    }
}

fn listen(ready: &std::sync::mpsc::SyncSender<bool>) -> Result<(), dbus::Error> {
    let bus = Connection::new_system()?;
    let rule = MatchRule::new_signal(MANAGER, "PrepareForSleep")
        .with_path(PATH)
        .with_sender(LOGIN);
    let mut delay = None;
    // Обработчик регистрируется до получения блокировки. Начальное состояние
    // проверяем отдельно на случай запуска во время подготовки ко сну.
    let (send, receive) = std::sync::mpsc::channel();
    bus.add_match(rule, move |(sleeping,): (bool,), _, _| {
        send.send(sleeping).is_ok()
    })?;
    let mut sleeping: bool = bus
        .with_proxy(LOGIN, PATH, super::DRAIN)
        .get(MANAGER, "PreparingForSleep")?;
    loop {
        if sleeping {
            super::gate().suspend();
            drop(delay.take());
        } else {
            delay = inhibit(&bus);
            super::gate().resume();
        }
        let _sent = ready.try_send(true);
        sleeping = loop {
            if let Ok(value) = receive.try_recv() {
                break value;
            }
            bus.process(Duration::from_secs(30))?;
        };
    }
}

pub(super) fn start() -> bool {
    let (ready, status) = std::sync::mpsc::sync_channel(1);
    let listener = std::thread::Builder::new()
        .name("shell-power".into())
        .spawn(move || loop {
            if let Err(error) = listen(&ready) {
                let _sent = ready.try_send(false);
                tracing::debug!(%error, "logind sleep subscription unavailable");
            }
            super::gate().resume();
            std::thread::sleep(Duration::from_secs(30));
        });
    listener.is_ok() && status.recv_timeout(super::DRAIN).unwrap_or(false)
}
