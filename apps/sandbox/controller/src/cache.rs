//! Only containerd's local replicas are evictable. Publication pins live in Sandbox.
use crate::images::{MAX_IMAGE_BYTES, Store, absent_ok};
use anyhow::{Result, ensure};
use containerd_client::{Client, services::v1 as rpc, types::Descriptor};
use sandbox_protocol::{Image, MANIFEST};
use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
    time::{Instant, SystemTime},
};

// One image can require both its OCI blobs and an unpacked snapshot.
const MIN_FREE: u128 = MAX_IMAGE_BYTES as u128 * 3;
const TARGET_FREE: u128 = MIN_FREE + MAX_IMAGE_BYTES as u128 * 2;
const BATCH: usize = 32;

fn available() -> Result<u128> {
    let mut stat = std::mem::MaybeUninit::uninit();
    // SAFETY: the path is NUL-terminated and statvfs initializes stat on success.
    let rc = unsafe { libc::statvfs(c"/var/lib/linnex/containerd".as_ptr(), stat.as_mut_ptr()) };
    if rc != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    // SAFETY: statvfs succeeded.
    let stat = unsafe { stat.assume_init() };
    Ok(u128::from(stat.f_frsize) * u128::from(stat.f_bavail))
}

#[derive(Default)]
struct Index {
    // A zero count reserves a replica exclusively for deletion.
    holders: HashMap<Image, usize>,
    used: HashMap<Image, Instant>,
}

#[derive(Default)]
pub struct Cache(Mutex<Index>);

pub struct Pin<'a> {
    cache: &'a Cache,
    image: Image,
}

impl Drop for Pin<'_> {
    fn drop(&mut self) {
        let mut index = self.cache.0.lock().unwrap();
        let count = index.holders.get_mut(&self.image).unwrap();
        if *count <= 1 {
            index.holders.remove(&self.image);
        } else {
            *count -= 1;
        }
    }
}

fn replica(scope: &str, record: &rpc::Image) -> Option<Image> {
    let target = record.target.as_ref()?;
    let image = Image {
        scope: scope.into(),
        digest: target.digest.clone(),
    };
    (target.media_type == MANIFEST && image.validate().is_ok() && record.name == image.reference())
        .then_some(image)
}

impl Cache {
    pub fn pin(&self, image: &Image) -> Option<Pin<'_>> {
        let mut index = self.0.lock().unwrap();
        if index.holders.get(image) == Some(&0) {
            return None;
        }
        *index.holders.entry(image.clone()).or_default() += 1;
        Some(Pin {
            cache: self,
            image: image.clone(),
        })
    }

    pub fn touch(&self, image: &Image) {
        self.0
            .lock()
            .unwrap()
            .used
            .insert(image.clone(), Instant::now());
    }

    fn reserve(&self, image: Image, started: Instant) -> Option<Pin<'_>> {
        let mut index = self.0.lock().unwrap();
        if index.holders.contains_key(&image)
            || index.used.get(&image).is_some_and(|time| *time >= started)
        {
            return None;
        }
        index.holders.insert(image.clone(), 0);
        Some(Pin { cache: self, image })
    }

    // Called only by the serialized installer, before it starts uploading layers.
    pub async fn make_room(&self, client: &Arc<Client>, incoming: &Image) -> Result<()> {
        if available()? >= MIN_FREE {
            return Ok(());
        }
        let started = Instant::now();
        let mut candidates = Vec::new();
        for scope in crate::scopes(client).await? {
            let store = Store::new(client.clone(), crate::namespace(&scope)?);
            let records = client
                .images()
                .max_decoding_message_size(32 << 20)
                .list(store.req(rpc::ListImagesRequest::default())?)
                .await?
                .into_inner()
                .images;
            for record in records {
                if let Some(image) = replica(&scope, &record)
                    && &image != incoming
                {
                    let created = record
                        .created_at
                        .and_then(|ts| SystemTime::try_from(ts).ok());
                    candidates.push((image, created));
                }
            }
        }
        {
            let index = self.0.lock().unwrap();
            candidates.sort_unstable_by_key(|(image, created)| {
                (index.used.get(image).copied(), *created)
            });
        }
        for chunk in candidates.chunks(BATCH) {
            let pins: Vec<_> = chunk
                .iter()
                .filter_map(|(image, _)| self.reserve(image.clone(), started))
                .collect();
            for (i, pin) in pins.iter().enumerate() {
                let image = &pin.image;
                let store = Store::new(client.clone(), image.namespace());
                absent_ok(
                    client
                        .images()
                        .delete(store.req(rpc::DeleteImageRequest {
                            name: image.reference(),
                            target: Some(Descriptor {
                                digest: image.digest.clone(),
                                ..Default::default()
                            }),
                            sync: i + 1 == pins.len(),
                        })?)
                        .await,
                )?;
                self.0.lock().unwrap().used.remove(image);
            }
            if available()? >= TARGET_FREE {
                return Ok(());
            }
        }
        ensure!(
            available()? >= MIN_FREE,
            "insufficient node storage for image installation"
        );
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn image() -> Image {
        Image {
            scope: "a".repeat(64),
            digest: format!("sha256:{}", "b".repeat(64)),
        }
    }

    #[test]
    fn only_exact_program_references_are_evictable() {
        let image = image();
        let mut record = rpc::Image {
            name: image.reference(),
            target: Some(Descriptor {
                digest: image.digest.clone(),
                media_type: MANIFEST.into(),
                ..Default::default()
            }),
            ..Default::default()
        };
        assert_eq!(replica(&image.scope, &record), Some(image.clone()));
        assert!(replica("other", &record).is_none());
        record.name.push_str(".other");
        assert!(replica(&image.scope, &record).is_none());
        record.name = image.reference();
        record.target.as_mut().unwrap().digest = format!("sha256:{}", "c".repeat(64));
        assert!(replica(&image.scope, &record).is_none());
        record.target = None;
        assert!(replica(&image.scope, &record).is_none());
    }

    #[test]
    fn active_and_warming_attempts_hold_independent_pins() {
        let cache = Cache::default();
        let image = image();
        let run = cache.pin(&image).unwrap();
        let warm = cache.pin(&image).unwrap();
        assert!(cache.reserve(image.clone(), Instant::now()).is_none());
        drop(run);
        assert!(cache.reserve(image.clone(), Instant::now()).is_none());
        drop(warm);
        let deletion = cache.reserve(image.clone(), Instant::now()).unwrap();
        assert!(cache.pin(&image).is_none());
        assert!(cache.reserve(image.clone(), Instant::now()).is_none());
        let mut other = image.clone();
        other.scope = "d".repeat(64);
        assert!(cache.pin(&other).is_some());
        drop(deletion);
        assert!(cache.pin(&image).is_some());
        assert!(cache.0.lock().unwrap().holders.is_empty());
    }

    #[test]
    fn a_new_use_invalidates_an_earlier_scan() {
        let cache = Cache::default();
        let image = image();
        let started = Instant::now();
        cache.touch(&image);
        assert!(cache.reserve(image, started).is_none());
    }
}
