//! Одна проверка остановки для async-операций, shell и блокирующих задач.
use crate::auth_store;
use crate::prefs::{Binding, WorkspaceScope};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant, SystemTime};

pub(crate) const CLAIM_TTL: Duration = Duration::from_secs(crate::contract::CLAIM_TTL_SECONDS);

/// Пропуск пяти секунд при секундной проверке требует повторного подтверждения.
pub(crate) const RESUME_GAP: Duration = Duration::from_secs(5);

/// Монотонные часы защищают от перевода времени назад. Системные учитывают сон ОС.
/// При расхождении в опасную сторону прекращаем работу до нового захвата.
#[derive(Clone, Copy, Debug)]
pub(crate) struct LeaseClock {
    monotonic: Instant,
    wall: SystemTime,
}

impl LeaseClock {
    pub(crate) fn start() -> Self {
        Self {
            monotonic: Instant::now(),
            wall: SystemTime::now(),
        }
    }

    pub(crate) fn elapsed(self) -> Duration {
        self.wall
            .elapsed()
            .unwrap_or(CLAIM_TTL)
            .max(self.monotonic.elapsed())
    }

    pub(crate) fn remaining(self) -> Duration {
        CLAIM_TTL.saturating_sub(self.elapsed())
    }

    #[cfg(test)]
    pub(crate) fn after_sleep(duration: Duration) -> Self {
        Self {
            wall: SystemTime::now() - duration,
            ..Self::start()
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LocalStop {
    Cancelled,
    Interrupted,
    WorkspaceRevoked,
    RecoveryFailed,
}

#[derive(Default, Debug)]
struct State {
    stop: Option<LocalStop>,
    lease: Option<LeaseClock>,
    observed: Option<LeaseClock>,
}

/// Только снимок выданного доступа. Проверки не открывают связку ключей и не меняют журнал.
#[derive(Debug)]
pub(crate) struct WorkspaceGrant {
    pub scope: WorkspaceScope,
    pub source: WorkspaceSource,
    pub session: u64,
}

#[derive(Debug)]
pub(crate) enum WorkspaceSource {
    Desktop(Option<Binding>),
    Ide(Binding),
}

impl WorkspaceGrant {
    pub fn binding(&self) -> Option<&Binding> {
        match &self.source {
            WorkspaceSource::Desktop(binding) => binding.as_ref(),
            WorkspaceSource::Ide(binding) => Some(binding),
        }
    }

    fn current(&self) -> bool {
        let authorized = match &self.source {
            WorkspaceSource::Desktop(binding) => self
                .scope
                .binding()
                .is_ok_and(|current| current == *binding),
            WorkspaceSource::Ide(binding) => binding.current(),
        };
        self.session == auth_store::session_generation() && authorized
    }
}

#[derive(Default, Clone, Debug)]
pub struct CancelFlag {
    state: Arc<Mutex<State>>,
    workspace: Option<Arc<WorkspaceGrant>>,
}

impl CancelFlag {
    pub(crate) fn with_workspace(&self, grant: Arc<WorkspaceGrant>) -> Self {
        Self {
            workspace: Some(grant),
            state: self.state.clone(),
        }
    }

    pub(crate) fn revoked(&self) -> bool {
        self.stop_reason() == Some(LocalStop::WorkspaceRevoked)
    }

    /// До проверки аренды у Flows учитываем только прямую отмену. При потере
    /// папки нужно вернуть результат вызова по живой аренде и закрыть ход.
    pub(crate) async fn wait_for_stop_request(&self) {
        while self.stop_reason().is_none() {
            tokio::time::sleep(Duration::from_millis(30)).await;
        }
    }

    fn state(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|err| {
            let mut state = err.into_inner();
            state.stop.get_or_insert(LocalStop::Cancelled);
            state
        })
    }

    pub(crate) fn interrupt(&self) {
        self.state().stop = Some(LocalStop::Interrupted);
    }

    pub(crate) fn recovery_failed(&self) {
        self.state().stop.get_or_insert(LocalStop::RecoveryFailed);
    }

    pub fn stop_reason(&self) -> Option<LocalStop> {
        self.state().stop
    }

    pub fn cancel(&self) {
        self.state().stop.get_or_insert(LocalStop::Cancelled);
    }

    pub fn is_cancelled(&self) -> bool {
        self.stopped_since(None)
    }

    /// Внешний процесс исполняется вне Future. Ответ Flows не устраняет
    /// паузу в наблюдении за ним, даже если монитор успел обновить аренду.
    pub(crate) fn shell_stopped(&self, last_check: &mut LeaseClock) -> bool {
        let previous = std::mem::replace(last_check, LeaseClock::start());
        self.stopped_since(Some(previous))
    }

    fn stopped_since(&self, last_check: Option<LeaseClock>) -> bool {
        let revoked = self
            .workspace
            .as_ref()
            .is_some_and(|grant| !grant.current());
        let mut state = self.state();
        if revoked && state.stop != Some(LocalStop::Interrupted) {
            state.stop = Some(LocalStop::WorkspaceRevoked);
        }
        // Блокирующий исполнитель может проснуться раньше монитора аренды.
        if last_check
            .into_iter()
            .chain(state.observed)
            .any(|clock| clock.elapsed() >= RESUME_GAP)
        {
            state.stop = Some(LocalStop::Interrupted);
        }
        if state.lease.is_some_and(|clock| clock.remaining().is_zero()) {
            state.stop.get_or_insert(LocalStop::Cancelled);
        }
        state.stop.is_some()
    }

    /// Проверяем паузу до каждого poll операции, в том числе если таймер
    /// монотонных часов ещё не проснулся, а ответ уже готов.
    pub(crate) async fn wait_for_resume(&self, confirmed: LeaseClock) {
        use std::task::Poll;
        let mut tick = tokio::time::interval(Duration::from_secs(1));
        tick.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
        std::future::poll_fn(|cx| {
            let mut state = self.state();
            if state.observed.unwrap_or(confirmed).elapsed() >= RESUME_GAP {
                return Poll::Ready(());
            }
            state.observed = Some(LeaseClock::start());
            while tick.poll_tick(cx).is_ready() {}
            Poll::Pending
        })
        .await;
    }

    /// Продление после истечения предыдущего срока не воскрешает работу.
    /// Отмена пользователем при живой аренде всё ещё разрешает вернуть cancelled.
    pub(crate) fn set_lease(&self, next: Option<LeaseClock>) -> bool {
        let mut state = self.state();
        if next.is_none()
            && state
                .observed
                .is_some_and(|clock| clock.elapsed() >= RESUME_GAP)
        {
            state.stop = Some(LocalStop::Interrupted);
        }
        if state.stop == Some(LocalStop::Interrupted)
            || state
                .lease
                .into_iter()
                .chain(next)
                .any(|clock| clock.remaining().is_zero())
        {
            state.stop.get_or_insert(LocalStop::Cancelled);
            return false;
        }
        state.observed = None;
        state.lease = next;
        true
    }

    /// Exercise the same lease boundary on a regular test run and on a suspend bench.
    #[cfg(test)]
    pub(crate) fn suspend_past_lease(&self) {
        let probe = std::env::var_os("LINNEX_TEST_SUSPEND").is_some();
        let remaining = if probe {
            Duration::from_secs(10)
        } else {
            Duration::from_millis(100)
        };
        assert!(self.set_lease(Some(LeaseClock::after_sleep(CLAIM_TTL - remaining))));
        if probe {
            self.wait_for_suspend(remaining);
        } else {
            std::thread::sleep(remaining);
        }
    }

    #[cfg(test)]
    pub(crate) fn suspend_during_lease(&self) {
        if std::env::var_os("LINNEX_TEST_SUSPEND").is_some() {
            self.wait_for_suspend(RESUME_GAP);
        } else {
            self.simulate_pause();
        }
    }

    #[cfg(test)]
    pub(crate) fn simulate_pause(&self) {
        self.state().observed = Some(LeaseClock::after_sleep(RESUME_GAP));
    }

    #[cfg(test)]
    fn wait_for_suspend(&self, remaining: Duration) {
        use std::io::Write;
        println!("SUSPEND_READY");
        std::io::stdout().flush().unwrap();
        loop {
            assert!(!self.is_cancelled(), "lease expired before suspension");
            let before = SystemTime::now();
            let monotonic = std::time::Instant::now();
            std::thread::sleep(Duration::from_millis(100));
            let gap = before.elapsed().unwrap();
            if gap >= remaining {
                println!(
                    "RESUMED os={} wall={gap:?} monotonic={:?}",
                    std::env::consts::OS,
                    monotonic.elapsed()
                );
                break;
            }
        }
    }

    pub(crate) fn check(&self) -> std::io::Result<()> {
        if self.is_cancelled() {
            return Err(std::io::ErrorKind::Interrupted.into());
        }
        Ok(())
    }

    pub(crate) async fn interruptible<T, E: From<std::io::Error>>(
        &self,
        operation: impl std::future::Future<Output = Result<T, E>>,
    ) -> Result<T, E> {
        tokio::select! {
            biased;
            () = self.wait() => Err(std::io::Error::from(std::io::ErrorKind::Interrupted).into()),
            result = operation => result,
        }
    }

    pub(crate) async fn wait(&self) {
        while !self.is_cancelled() {
            tokio::time::sleep(Duration::from_millis(30)).await;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn elapsed_sleep_and_clock_adjustments_cannot_extend_a_lease() {
        for clock in [
            LeaseClock::after_sleep(CLAIM_TTL),
            LeaseClock {
                monotonic: Instant::now() - CLAIM_TTL,
                ..LeaseClock::start()
            },
            LeaseClock {
                wall: SystemTime::now() + Duration::from_secs(60),
                ..LeaseClock::start()
            },
        ] {
            let flag = CancelFlag::default();
            flag.state().lease = Some(clock);
            assert!(flag.clone().is_cancelled());
            assert!(!flag.set_lease(Some(LeaseClock::start())));
            assert!(!flag.set_lease(None));
        }
    }

    #[test]
    fn early_worker_and_result_cannot_bypass_revalidation() {
        let flag = CancelFlag::default();
        assert!(flag.set_lease(Some(LeaseClock::start())));
        flag.simulate_pause();
        assert!(flag.clone().is_cancelled());
        assert!(!flag.set_lease(Some(LeaseClock::start())));
        let ready = CancelFlag::default();
        assert!(ready.set_lease(Some(LeaseClock::start())));
        ready.simulate_pause();
        assert!(!ready.set_lease(None));
        ready.cancel();
        assert_eq!(ready.stop_reason(), Some(LocalStop::Interrupted));
    }

    #[test]
    fn renewed_lease_does_not_restart_an_unobserved_shell() {
        let flag = CancelFlag::default();
        let mut last_check = LeaseClock::after_sleep(RESUME_GAP);
        assert!(flag.set_lease(Some(LeaseClock::start())));
        assert!(!flag.is_cancelled());
        assert!(flag.shell_stopped(&mut last_check));
        assert!(flag.is_cancelled());
        assert!(!flag.set_lease(None));
    }

    #[test]
    fn lease_ends_between_rounds_but_explicit_cancel_lasts_the_turn() {
        let flag = CancelFlag::default();
        assert!(flag.set_lease(Some(LeaseClock::start())));
        assert!(flag.set_lease(None));
        assert!(!flag.is_cancelled());
        assert!(flag.set_lease(Some(LeaseClock::start())));
        flag.cancel();
        assert_eq!(flag.stop_reason(), Some(LocalStop::Cancelled));
        assert!(flag.set_lease(None));
        assert!(flag.is_cancelled());
    }
}
