//! Share only concurrent publications. A later request must recheck the installed image.
use anyhow::Result;
use std::{
    collections::HashMap,
    sync::{Arc, Weak},
};
use tokio::sync::{Mutex, Semaphore, SemaphorePermit};

type Entry<T> = Mutex<Option<T>>;

pub(super) struct Publications<T> {
    slots: Semaphore,
    active: Mutex<HashMap<String, Weak<Entry<T>>>>,
}

impl<T: Clone> Publications<T> {
    pub fn new(limit: usize) -> Self {
        Self {
            slots: Semaphore::new(limit),
            active: Mutex::default(),
        }
    }

    pub async fn reserve(&self) -> Result<SemaphorePermit<'_>> {
        Ok(self.slots.acquire().await?)
    }

    pub async fn publish(
        &self,
        permit: SemaphorePermit<'_>,
        id: &str,
        build: impl Future<Output = Result<T>>,
    ) -> Result<T> {
        // Program identity already includes the company and the complete build key.
        let entry = {
            let mut active = self.active.lock().await;
            active.retain(|_, slot| slot.strong_count() != 0);
            match active.get(id).and_then(Weak::upgrade) {
                Some(slot) => slot,
                None => {
                    let slot = Arc::new(Entry::default());
                    active.insert(id.to_owned(), Arc::downgrade(&slot));
                    slot
                }
            }
        };
        let (mut result, reservation) = match entry.try_lock() {
            Ok(guard) => (guard, Some(permit)),
            Err(_) => {
                // A duplicate must not block other builds or open a second DB session.
                drop(permit);
                (entry.lock().await, None)
            }
        };
        if let Some(record) = result.as_ref() {
            return Ok(record.clone());
        }
        // Reacquire only when taking over a failed or cancelled publication.
        let _permit = match reservation {
            Some(permit) => permit,
            None => self.reserve().await?,
        };
        let record = build.await?;
        *result = Some(record.clone());
        Ok(record)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::future::{pending, ready};

    #[tokio::test]
    async fn duplicate_releases_capacity_and_shares_only_the_active_result() -> Result<()> {
        let queue = Publications::new(2);
        let (send, receive) = tokio::sync::oneshot::channel();
        let first = queue.publish(queue.reserve().await?, "a", async { Ok(receive.await?) });
        let second = queue.publish(queue.reserve().await?, "a", ready(Ok(2)));
        tokio::pin!(first, second);
        tokio::select! {
            biased;
            _ = &mut first => panic!("publisher finished before deployment"),
            _ = &mut second => panic!("duplicate bypassed publisher"),
            _ = ready(()) => {}
        }
        let permit = queue.slots.try_acquire()?;
        assert_eq!(queue.publish(permit, "b", ready(Ok(3))).await?, 3);
        send.send(1).unwrap();
        assert_eq!(tokio::try_join!(first, second)?, (1, 1));
        assert_eq!(
            queue
                .publish(queue.reserve().await?, "a", ready(Ok(4)))
                .await?,
            4
        );
        Ok(())
    }

    #[tokio::test]
    async fn cancellation_hands_publication_to_waiter() -> Result<()> {
        let queue = Publications::new(2);
        let first = queue.publish(queue.reserve().await?, "a", pending());
        let next = queue.publish(queue.reserve().await?, "a", async {
            assert_eq!(queue.slots.available_permits(), 1);
            Ok(2)
        });
        tokio::pin!(next);
        tokio::select! {
            biased;
            _ = first => panic!("unexpected completion"),
            _ = &mut next => panic!("duplicate bypassed publisher"),
            _ = ready(()) => {}
        }
        assert_eq!(next.await?, 2);
        assert_eq!(queue.slots.available_permits(), 2);
        Ok(())
    }
}
