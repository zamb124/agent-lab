use crate::{cache::Cache, images::Store, vm::Vm};
use anyhow::{Context, Result, bail, ensure};
use containerd_client::Client;
use sandbox_protocol::{Event, Image, MESSAGE, Operation, Request, receive, send};
use serde::Deserialize;
use std::{
    collections::{HashMap, VecDeque},
    sync::Arc,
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
        // A queued client cannot send input before Ready. EOF means the caller left.
        matches!(self.peer.try_read(&mut [0]), Err(e) if e.kind() == std::io::ErrorKind::WouldBlock)
    }
}

impl Queue {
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

    fn launch(&self, job: Job, active: &mut JoinSet<Result<String>>, pool: &mut VecDeque<Standby>) {
        let image = &job.request.image;
        let vm = Vm::new(Store::new(self.client.clone(), image.namespace()));
        // Register the single assignment before spawning, so a run racing a refill
        // joins its startup instead of booting a second VM for the same request.
        let reservation = (job.request.operation == Operation::Warm).then(|| {
            let (offer, accept) = oneshot::channel();
            pool.push_back(Standby {
                image: image.clone(),
                offer,
                id: vm.id.clone(),
            });
            accept
        });
        active.spawn(Self::execute(job, vm, reservation, self.cache.clone()));
    }

    async fn execute(
        mut job: Job,
        mut vm: Vm,
        mut reservation: Option<oneshot::Receiver<Job>>,
        cache: Arc<Cache>,
    ) -> Result<String> {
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
                if let Some(accept) = &mut reservation {
                    send(&mut job.peer, &Event::Installed).await?;
                    job = match timeout(Duration::from_secs(15), accept).await {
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
        if let Some(mut slot) = reservation {
            slot.close();
            if let Ok(mut waiting) = slot.try_recv() {
                match &result {
                    Ok(()) => {
                        let _ = send(&mut waiting.peer, &Event::Missing).await;
                    }
                    Err(e) => error(&mut waiting.peer, e).await,
                }
            }
        }
        if let Err(e) = result {
            error(&mut job.peer, &e).await;
        }
        drop(job);
        timeout(Duration::from_secs(45), vm.cleanup()).await??;
        Ok(id)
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

async fn accept(listener: UnixListener, tx: mpsc::Sender<Job>, limit: usize) -> Result<()> {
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
        tokio::spawn(async move {
            let _permit = permit;
            let parsed = timeout(Duration::from_secs(3), receive::<Request>(&mut peer)).await;
            if let Ok(Ok(request)) = parsed
                && request.image.validate().is_ok()
                && (1..=600).contains(&request.seconds)
            {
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

pub async fn serve(client: Arc<Client>, listener: UnixListener) -> Result<()> {
    let limits: Capacity = toml::from_str(&std::fs::read_to_string("/etc/linnex/capacity.toml")?)?;
    ensure!(
        (1..=256).contains(&limits.slots) && limits.queue <= 1024,
        "invalid node capacity"
    );
    let (tx, mut rx) = mpsc::channel(limits.slots + limits.queue);
    let node = Node {
        client,
        installer: Arc::default(),
        cache: Arc::default(),
    };
    let ingress = accept(listener, tx, limits.slots + limits.queue);
    tokio::pin!(ingress);
    let mut active = JoinSet::<Result<String>>::new();
    let mut installs = JoinSet::<Result<()>>::new();
    let mut queue = Queue::default();
    let mut refills = Refills::default();
    let mut idle = VecDeque::<Standby>::new();
    let mut shutdown = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    loop {
        tokio::select! {
            result=&mut ingress=>return result,
            _=shutdown.recv()=>break,
            Some(done)=active.join_next(),if !active.is_empty()=>{
                let id=done??;
                idle.retain(|vm|vm.id!=id);
                if let Some(job)=queue.pop().or_else(||refills.next()){
                    node.launch(job,&mut active,&mut idle);
                }
            }
            Some(done)=installs.join_next(),if !installs.is_empty()=>{done??;}
            Some(mut job)=rx.recv()=>{
                let op=job.request.operation;
                let owner=node.clone();
                if op==Operation::Install{
                    if installs.len()>=limits.queue.max(1){reject(job).await;}
                    else{installs.spawn(async move{owner.install(job).await});}
                    continue
                }
                if op==Operation::Run && let Some(index)=idle.iter().position(|vm|vm.image==job.request.image)
                    && let Some(vm)=idle.remove(index){
                    match vm.offer.send(job){Ok(())=>continue,Err(recovered)=>job=recovered}
                }
                if active.len()<limits.slots{
                    node.launch(job,&mut active,&mut idle);
                }else if op==Operation::Warm{
                    if idle.iter().any(|vm|vm.image==job.request.image){
                        reject(job).await;
                    }else{
                        refills.request(job,limits.slots).await;
                    }
                }else if queue.len>=limits.queue{
                    reject(job).await;
                }else{
                    queue.push(job);
                    idle.pop_front();
                }
            }
        }
    }
    drop(refills);
    drop(idle);
    drop(queue);
    while let Some(job) = active.join_next().await {
        job??;
    }
    while let Some(job) = installs.join_next().await {
        job??;
    }
    Ok(())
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
    async fn expired_and_cancelled_jobs_never_receive_a_slot() {
        let mut q = Queue::default();
        let (mut expired, _c) = job("a", "expired");
        expired.deadline = Instant::now();
        let (cancelled, c) = job("b", "cancelled");
        drop(c);
        cancelled.peer.readable().await.unwrap();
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
