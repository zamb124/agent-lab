use crate::{cache::Cache, images::Store, vm::Vm};
use anyhow::{Context, Result, bail, ensure};
use containerd_client::Client;
use sandbox_protocol::{Command, Event, Image, MESSAGE, Operation, Request, receive, send};
use serde::Deserialize;
use std::{
    collections::{HashMap, VecDeque},
    os::fd::AsRawFd,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::Duration,
};
use tokio::{
    io::AsyncReadExt,
    net::{UnixListener, UnixStream},
    sync::{Mutex, Semaphore, mpsc, oneshot},
    task::JoinSet,
    time::{Instant, timeout, timeout_at},
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Capacity {
    slots: usize,
    queue: usize,
}

struct Job {
    request: Request,
    peer: UnixStream,
    deadline: Instant,
}
struct Standby {
    image: Image,
    offer: oneshot::Sender<Job>,
    id: String,
    ready: Arc<AtomicBool>,
}

struct Reservation {
    accept: oneshot::Receiver<Job>,
    ready: Arc<AtomicBool>,
}

struct ReleasedSlot {
    id: String,
    waiting: Option<Job>,
}

impl Reservation {
    // A refill can fail or expire before it takes ownership of a waiting run.
    // Closing first makes a concurrent offer either visible here or rejected by send.
    fn withdraw(mut self) -> Option<Job> {
        self.accept.close();
        self.accept.try_recv().ok()
    }
}

#[derive(Default)]
struct Pool(VecDeque<Standby>);

impl Pool {
    fn reserve(&mut self, image: Image, id: String) -> Reservation {
        let (offer, accept) = oneshot::channel();
        let ready = Arc::new(AtomicBool::new(false));
        self.0.push_back(Standby {
            image,
            id,
            offer,
            ready: ready.clone(),
        });
        Reservation { accept, ready }
    }

    fn assign(&mut self, mut job: Job) -> Option<Job> {
        if job.request.operation != Operation::Run {
            return Some(job);
        }
        // Startup order is not readiness order. Keep FIFO within each state.
        loop {
            let index = self
                .0
                .iter()
                .enumerate()
                .filter(|(_, vm)| vm.image == job.request.image)
                .min_by_key(|(_, vm)| !vm.ready.load(Ordering::Acquire))
                .map(|(index, _)| index);
            let Some(vm) = index.and_then(|i| self.0.remove(i)) else {
                return Some(job);
            };
            match vm.offer.send(job) {
                Ok(()) => return None,
                Err(unclaimed) => job = unclaimed,
            }
        }
    }

    fn retire(&mut self, id: &str) {
        self.0.retain(|vm| vm.id != id && !vm.offer.is_closed());
    }

    fn contains(&self, image: &Image) -> bool {
        self.0
            .iter()
            .any(|vm| &vm.image == image && !vm.offer.is_closed())
    }

    fn evict(&mut self) {
        self.0.retain(|vm| !vm.offer.is_closed());
        self.0.pop_front();
    }
}

#[derive(Default)]
struct Queue {
    tenants: VecDeque<String>,
    waiting: HashMap<String, VecDeque<Job>>,
    len: usize,
}

impl Job {
    fn pending(&self) -> bool {
        if self.deadline <= Instant::now() {
            return false;
        }
        // A caller cannot send data before Ready. Check the socket directly: Tokio
        // may not have observed a disconnect yet when a slot is released.
        let mut socket = libc::pollfd {
            fd: self.peer.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        loop {
            // SAFETY: the descriptor stays owned by self, and poll borrows one live pollfd.
            match unsafe { libc::poll(&mut socket, 1, 0) } {
                0 => return true,
                -1 if std::io::Error::last_os_error().kind() == std::io::ErrorKind::Interrupted => {
                    continue;
                }
                _ => return false,
            }
        }
    }
}

impl Queue {
    // Reclaim cancelled callers at admission, even if all VMs are still busy.
    // Keep the live tenants in their current round-robin order.
    fn full(&mut self, limit: usize) -> bool {
        if self.len < limit {
            return false;
        }
        self.waiting.retain(|_, jobs| {
            jobs.retain(Job::pending);
            !jobs.is_empty()
        });
        self.tenants.retain(|key| self.waiting.contains_key(key));
        self.len = self.waiting.values().map(VecDeque::len).sum();
        self.len >= limit
    }

    fn push(&mut self, job: Job) {
        let key = job.request.image.scope.clone();
        let queue = self.waiting.entry(key.clone()).or_default();
        if queue.is_empty() {
            self.tenants.push_back(key);
        }
        queue.push_back(job);
        self.len += 1;
    }
    fn pop(&mut self) -> Option<Job> {
        while let Some(key) = self.tenants.pop_front() {
            let queue = self.waiting.get_mut(&key)?;
            let job = queue.pop_front()?;
            if queue.is_empty() {
                self.waiting.remove(&key);
            } else {
                self.tenants.push_back(key);
            }
            self.len -= 1;
            if job.pending() {
                return Some(job);
            }
        }
        None
    }
}

/// Keep at most one pending refill per image and at most one per physical slot.
/// Active attempts retain their slot until the VM has been destroyed.
#[derive(Default)]
struct Refills(VecDeque<Job>);

impl Refills {
    async fn request(&mut self, job: Job, capacity: usize) {
        self.0.retain(Job::pending);
        // Every live peer needs a terminal frame, even when its refill is superseded.
        let displaced = if let Some(index) = self
            .0
            .iter()
            .position(|old| old.request.image == job.request.image)
        {
            self.0.remove(index)
        } else if self.0.len() == capacity {
            self.0.pop_front()
        } else {
            None
        };
        self.0.push_back(job);
        if let Some(old) = displaced {
            reject(old).await;
        }
    }
    fn next(&mut self) -> Option<Job> {
        while let Some(job) = self.0.pop_front() {
            if job.pending() {
                return Some(job);
            }
        }
        None
    }
}

#[derive(Clone)]
struct Node {
    client: Arc<Client>,
    cgroup: String,
    installer: Arc<Mutex<()>>,
    cache: Arc<Cache>,
}

async fn error(peer: &mut UnixStream, e: &anyhow::Error) {
    let mut message = format!("{e:#}");
    message.truncate(message.floor_char_boundary(4096));
    let _ = timeout(Duration::from_secs(1), send(peer, &Event::Error(message))).await;
}

impl Node {
    async fn install(&self, mut job: Job) -> Result<()> {
        let image = &job.request.image;
        let mut store = Store::new(self.client.clone(), image.namespace());
        let work = async {
            let _grant = self.installer.lock().await;
            if store.lookup(image).await?.is_none() {
                store.install(image, &mut job.peer, &self.cache).await?;
            }
            self.cache.touch(image);
            send(&mut job.peer, &Event::Installed).await
        };
        let result = timeout_at(job.deadline, work)
            .await
            .map_err(anyhow::Error::from)
            .and_then(|r| r);
        store.release().await?;
        if let Err(e) = result {
            error(&mut job.peer, &e).await;
        }
        Ok(())
    }

    fn launch(&self, job: Job, active: &mut JoinSet<Result<ReleasedSlot>>, pool: &mut Pool) {
        let image = &job.request.image;
        let vm = Vm::new(
            Store::new(self.client.clone(), image.namespace()),
            &self.cgroup,
        );
        // Register the single assignment before spawning, so a run racing a refill
        // joins its startup instead of booting a second VM for the same request.
        let reservation = (job.request.operation == Operation::Warm)
            .then(|| pool.reserve(image.clone(), vm.id.clone()));
        active.spawn(Self::execute(job, vm, reservation, self.cache.clone()));
    }

    async fn execute(
        mut job: Job,
        mut vm: Vm,
        mut reservation: Option<Reservation>,
        cache: Arc<Cache>,
    ) -> Result<ReleasedSlot> {
        let image = job.request.image.clone();
        let build = job.request.operation == Operation::Build;
        let id = vm.id.clone();
        let pin = cache.pin(&image);
        let result = async {
            let setup = async {
                let runtime = if pin.is_some() {
                    vm.store.lookup(&image).await?
                } else {
                    None
                };
                let Some(runtime) = runtime else {
                    send(&mut job.peer, &Event::Missing).await?;
                    return Ok::<_, anyhow::Error>(None);
                };
                cache.touch(&image);
                let mut pipes = vm.create(&image, &runtime).await?;
                vm.start(&mut pipes, build).await?;
                Ok(Some(pipes))
            };
            let Some(mut pipes) = timeout_at(job.deadline, setup).await?? else {
                return Ok(());
            };
            let mut stderr = pipes
                .stderr
                .take()
                .context("missing stderr")?
                .take(MESSAGE as u64 + 1);
            let stderr_limit = async {
                let mut data = Vec::new();
                stderr.read_to_end(&mut data).await?;
                bail!("VM diagnostics exceeded limit")
            };
            let assign = async {
                let ready = Instant::now();
                let mut hot = false;
                if let Some(slot) = &mut reservation {
                    slot.ready.store(true, Ordering::Release);
                    send(&mut job.peer, &Event::Installed).await?;
                    job = match timeout(Duration::from_secs(15), &mut slot.accept).await {
                        Ok(Ok(next)) => next,
                        _ => return Ok(()),
                    };
                    hot = job.deadline - Duration::from_secs(job.request.seconds.into()) >= ready;
                    reservation = None;
                }
                timeout_at(job.deadline, pipes.execute(&mut job.peer, hot, build)).await?
            };
            tokio::select! {value=assign=>value,e=stderr_limit=>e}
        }
        .await;
        let waiting = reservation.and_then(Reservation::withdraw);
        if let Err(e) = result {
            error(&mut job.peer, &e).await;
        }
        drop(job);
        finish_cleanup(&id, vm.cleanup(), Duration::from_secs(45)).await?;
        Ok(ReleasedSlot { id, waiting })
    }
}

// Dropping a pending DeleteTask RPC can strand a Kata shim and its lease.
// Keep the slot occupied until destruction is confirmed. Other slots keep running.
async fn finish_cleanup(
    id: &str,
    cleanup: impl Future<Output = Result<()>>,
    warn_after: Duration,
) -> Result<()> {
    tokio::pin!(cleanup);
    match timeout(warn_after, &mut cleanup).await {
        Ok(result) => result,
        Err(_) => {
            eprintln!("slow VM cleanup: {id}, slot still reserved");
            cleanup.await
        }
    }
}

async fn reject(mut job: Job) {
    let _ = timeout(
        Duration::from_secs(1),
        send(
            &mut job.peer,
            &Event::Rejected("node capacity exhausted".into()),
        ),
    )
    .await;
}

async fn accept(
    client: Arc<Client>,
    listener: UnixListener,
    tx: mpsc::Sender<Job>,
    limit: usize,
) -> Result<()> {
    use std::os::unix::fs::MetadataExt;
    let owner = std::fs::symlink_metadata(
        listener
            .local_addr()?
            .as_pathname()
            .context("socket without path")?,
    )?
    .uid();
    let admission = Arc::new(Semaphore::new(limit));
    loop {
        let permit = admission.clone().acquire_owned().await?;
        let (mut peer, _) = listener.accept().await?;
        if peer.peer_cred()?.uid() != owner {
            continue;
        }
        let tx = tx.clone();
        let client = client.clone();
        tokio::spawn(async move {
            let _permit = permit;
            let deadline = Instant::now() + Duration::from_secs(3);
            let request = match timeout_at(deadline, receive::<Command>(&mut peer)).await {
                Ok(Ok(Command::Job(request))) => request,
                Ok(Ok(Command::Check)) => {
                    let _ = timeout_at(deadline, async {
                        client.version().version(()).await?;
                        send(&mut peer, &Event::Healthy).await
                    })
                    .await;
                    return;
                }
                _ => return,
            };
            if request.image.validate().is_ok() && (1..=600).contains(&request.seconds) {
                let deadline = Instant::now() + Duration::from_secs(request.seconds.into());
                let job = Job {
                    request,
                    peer,
                    deadline,
                };
                if let Err(e) = tx.try_send(job) {
                    reject(e.into_inner()).await;
                }
            }
        });
    }
}

pub async fn serve(client: Arc<Client>, listener: UnixListener, cgroup: String) -> Result<()> {
    let limits: Capacity = toml::from_str(&std::fs::read_to_string("/etc/linnex/capacity.toml")?)?;
    ensure!(
        (1..=256).contains(&limits.slots) && limits.queue <= 1024,
        "invalid node capacity"
    );
    let (tx, mut rx) = mpsc::channel(limits.slots + limits.queue);
    let node = Node {
        client,
        cgroup,
        installer: Arc::default(),
        cache: Arc::default(),
    };
    let ingress = accept(
        node.client.clone(),
        listener,
        tx,
        limits.slots + limits.queue,
    );
    tokio::pin!(ingress);
    let mut active = JoinSet::<Result<ReleasedSlot>>::new();
    let mut installs = JoinSet::<Result<()>>::new();
    let mut queue = Queue::default();
    let mut refills = Refills::default();
    let mut idle = Pool::default();
    let mut shutdown = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    // Never abort neighbouring VMs by dropping their JoinSet on a worker error.
    let result: Result<()> = async {
        loop {
            tokio::select! {
                result=&mut ingress=>return result,
                _=shutdown.recv()=>break,
                Some(done)=active.join_next(),if !active.is_empty()=>{
                    let ReleasedSlot { id, waiting } = done??;
                    idle.retire(&id);
                    let unassigned = waiting.filter(Job::pending).and_then(|job| idle.assign(job));
                    if let Some(job)=unassigned.or_else(||queue.pop()).or_else(||refills.next()){
                        node.launch(job,&mut active,&mut idle);
                    }
                }
                Some(done)=installs.join_next(),if !installs.is_empty()=>{done??;}
                Some(job)=rx.recv()=>{
                    let op=job.request.operation;
                    if op==Operation::Install{
                        let owner=node.clone();
                        if installs.len()>=limits.queue.max(1){reject(job).await;}
                        else{installs.spawn(async move{owner.install(job).await});}
                        continue
                    }
                    let Some(job) = idle.assign(job) else { continue };
                    if active.len()<limits.slots{
                        node.launch(job,&mut active,&mut idle);
                    }else if op==Operation::Warm{
                        if idle.contains(&job.request.image){
                            reject(job).await;
                        }else{
                            refills.request(job,limits.slots).await;
                        }
                    }else if queue.full(limits.queue){
                        reject(job).await;
                    }else{
                        queue.push(job);
                        idle.evict();
                    }
                }
            }
        }
        Ok(())
    }
    .await;
    rx.close();
    drop(refills);
    drop(idle);
    drop(queue);
    let (running, installing) = tokio::join!(drain(active), drain(installs));
    result.and(running).and(installing)
}

async fn drain<T: 'static>(mut jobs: JoinSet<Result<T>>) -> Result<()> {
    let mut result = Ok(());
    while let Some(job) = jobs.join_next().await {
        result = result.and(
            job.map_err(anyhow::Error::from)
                .and_then(|outcome| outcome.map(drop)),
        );
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    fn job(scope: &str, digest: &str) -> (Job, UnixStream) {
        let (peer, client) = UnixStream::pair().unwrap();
        let image = Image {
            scope: scope.into(),
            digest: digest.into(),
        };
        let request = Request {
            image,
            operation: Operation::Run,
            seconds: 30,
        };
        (
            Job {
                peer,
                request,
                deadline: Instant::now() + Duration::from_secs(30),
            },
            client,
        )
    }
    #[tokio::test]
    async fn drain_finishes_neighbours_after_one_failure() {
        let (send, received) = oneshot::channel();
        let mut tasks = JoinSet::new();
        tasks.spawn(async { bail!("broken") });
        tasks.spawn(async {
            tokio::task::yield_now().await;
            send.send(()).unwrap();
            Ok(())
        });
        assert_eq!(drain(tasks).await.unwrap_err().to_string(), "broken");
        received.await.unwrap();
    }

    #[tokio::test]
    async fn slow_cleanup_keeps_its_slot_and_propagates_the_original_result() {
        let (release, finished) = oneshot::channel();
        let cleanup = finish_cleanup(
            "attempt",
            async {
                finished.await?;
                bail!("delete failed")
            },
            Duration::ZERO,
        );
        tokio::pin!(cleanup);
        assert!(
            timeout(Duration::from_millis(10), &mut cleanup)
                .await
                .is_err()
        );
        release.send(()).unwrap();
        assert_eq!(cleanup.await.unwrap_err().to_string(), "delete failed");
    }

    #[tokio::test]
    async fn ready_before_starting_and_fifo_among_ready_guests() {
        let mut pool = Pool::default();
        let (first, _client) = job("a", "program");
        let image = first.request.image.clone();
        let mut starting = pool.reserve(image.clone(), "starting".into());
        let older = pool.reserve(image.clone(), "older".into());
        let newer = pool.reserve(image.clone(), "newer".into());
        newer.ready.store(true, Ordering::Release);
        older.ready.store(true, Ordering::Release);
        assert!(pool.assign(first).is_none());
        assert_eq!(older.accept.await.unwrap().request.image, image);
        assert!(starting.accept.try_recv().is_err());
        let (second, _other) = job("a", "program");
        assert!(pool.assign(second).is_none());
        assert_eq!(newer.accept.await.unwrap().request.image, image);
        let (third, _third) = job("a", "program");
        assert!(pool.assign(third).is_none());
        assert_eq!(starting.accept.await.unwrap().request.image, image);
        assert!(!pool.contains(&image));
    }

    #[tokio::test]
    async fn failed_refill_preserves_only_unassigned_runs_and_their_deadlines() {
        let mut pool = Pool::default();
        let (run, _client) = job("a", "program");
        let deadline = run.deadline;
        let image = run.request.image.clone();
        let starting = pool.reserve(image.clone(), "starting".into());
        assert!(pool.assign(run).is_none());
        let saved = starting.withdraw().unwrap();
        assert!(saved.pending());
        assert_eq!(saved.deadline, deadline);

        let mut ready = pool.reserve(image.clone(), "ready".into());
        ready.ready.store(true, Ordering::Release);
        assert!(pool.assign(saved).is_none());
        let assigned = ready.accept.try_recv().unwrap();
        assert_eq!(assigned.request.image, image);
        assert_eq!(assigned.deadline, deadline);
        assert!(ready.withdraw().is_none());
    }

    #[tokio::test]
    async fn cancelled_run_is_discarded_when_standby_expires() {
        let mut pool = Pool::default();
        let (run, client) = job("a", "program");
        let slot = pool.reserve(run.request.image.clone(), "expiring".into());
        assert!(pool.assign(run).is_none());
        drop(client);
        assert!(slot.withdraw().filter(Job::pending).is_none());
    }

    #[tokio::test]
    async fn closed_reservations_cannot_hide_a_ready_guest_or_cross_tenants() {
        let mut pool = Pool::default();
        let (run, _client) = job("a", "program");
        let image = run.request.image.clone();
        let expired = pool.reserve(image.clone(), "expired".into());
        expired.ready.store(true, Ordering::Release);
        drop(expired);
        let available = pool.reserve(image.clone(), "available".into());
        available.ready.store(true, Ordering::Release);
        let (foreign, _foreign) = job("b", "program");
        assert!(pool.assign(foreign).is_some());
        let (mut build, _build) = job("a", "program");
        build.request.operation = Operation::Build;
        assert!(pool.assign(build).is_some());
        assert!(pool.assign(run).is_none());
        assert_eq!(available.accept.await.unwrap().request.image, image);
        assert!(pool.0.is_empty());
    }

    #[tokio::test]
    async fn fair_across_tenants_fifo_within_each_tenant() {
        let mut queued = Queue::default();
        let mut clients = Vec::new();
        for (tenant, id) in [("a", "1"), ("a", "2"), ("a", "3"), ("b", "4"), ("b", "5")] {
            let (j, c) = job(tenant, id);
            clients.push(c);
            queued.push(j);
        }
        for id in ["1", "4", "2", "5", "3"] {
            assert_eq!(queued.pop().unwrap().request.image.digest, id);
        }
        assert_eq!(queued.len, 0);
        assert!(queued.waiting.is_empty() && queued.tenants.is_empty());
    }
    #[tokio::test]
    async fn saturated_queue_reclaims_dead_clients_before_a_slot_is_released() {
        let mut q = Queue::default();
        assert!(q.full(0));
        let (first, _first) = job("a", "first");
        let (cancelled, disconnect) = job("b", "cancelled");
        let (mut expired, _expired) = job("a", "expired");
        let (last, _last) = job("a", "last");
        let (other, _other) = job("c", "other");
        expired.deadline = Instant::now();
        for item in [first, cancelled, expired, last, other] {
            q.push(item);
        }
        drop(disconnect);
        assert!(!q.full(5));
        assert_eq!(q.len, 3);
        assert!(q.full(3));
        let (new, _new) = job("b", "new");
        q.push(new);
        for id in ["first", "other", "new", "last"] {
            assert_eq!(q.pop().unwrap().request.image.digest, id);
        }
        assert!(q.pop().is_none());
    }

    #[tokio::test]
    async fn expired_and_cancelled_jobs_never_receive_a_slot() {
        let mut q = Queue::default();
        let (mut expired, _c) = job("a", "expired");
        expired.deadline = Instant::now();
        let (cancelled, c) = job("b", "cancelled");
        drop(c);
        q.push(expired);
        q.push(cancelled);
        assert!(q.pop().is_none());
        assert_eq!(q.len, 0);
    }
    #[tokio::test]
    async fn refill_is_bounded_deduplicated_and_tenant_scoped() {
        let mut refills = Refills::default();
        let mut clients = Vec::new();
        for scope in ["a", "a", "b", "c"] {
            let (mut j, c) = job(scope, "same");
            j.request.operation = Operation::Warm;
            refills.request(j, 2).await;
            clients.push(c);
        }
        for peer in &mut clients[..2] {
            let reply = timeout(Duration::from_secs(1), receive::<Event>(peer))
                .await
                .unwrap()
                .unwrap();
            assert!(matches!(reply, Event::Rejected(_)));
        }
        assert_eq!(refills.0.len(), 2);
        assert_eq!(refills.next().unwrap().request.image.scope, "b");
        assert_eq!(refills.next().unwrap().request.image.scope, "c");
        assert!(refills.next().is_none());
    }
}
