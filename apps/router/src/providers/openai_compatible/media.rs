//! Rebuild uploads from accepted fields. Filenames and media bytes never enter admission.
use axum::{body::Bytes, extract::Multipart};
use base64::{Engine as _, engine::general_purpose::STANDARD};
use reqwest::multipart::{Form, Part};
use serde_json::{Value, json};

#[derive(Debug)]
pub enum InvalidUpload {
    Large,
    Audio,
    Image,
    Fields,
}

impl InvalidUpload {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Audio => "invalid_audio",
            Self::Image => "invalid_image",
            Self::Fields => "invalid_multipart",
            Self::Large => "payload_too_large",
        }
    }
}

impl From<axum::extract::multipart::MultipartError> for InvalidUpload {
    fn from(error: axum::extract::multipart::MultipartError) -> Self {
        if error.status() == axum::http::StatusCode::PAYLOAD_TOO_LARGE {
            Self::Large
        } else {
            Self::Fields
        }
    }
}

struct FilePart {
    filename: String,
    mime: &'static str,
    bytes: Bytes,
}

pub struct Upload {
    files: Vec<(String, FilePart)>,
    len: usize,
    pub digest: String,
}

impl Upload {
    pub async fn parse(mut body: Multipart, path: &str) -> Result<(Value, Self), InvalidUpload> {
        let mut data = json!({});
        let mut files = Vec::new();
        let mut len = 0;
        let mut digest = linnex_capabilities::Fingerprint::new(b"router-files-v1");
        let (primary, fields): (&str, &[&str]) = match path {
            "audio/transcriptions" => ("file", &["language", "temperature"]),
            "images/edits" => (
                "image",
                &[
                    "n",
                    "size",
                    "quality",
                    "output_format",
                    "background",
                    "input_fidelity",
                    "user",
                ],
            ),
            _ => return Err(InvalidUpload::Fields),
        };
        // Drain rejected fields within the body limit to preserve the SDK connection.
        let mut error = None;
        while let Some(field) = body.next_field().await? {
            let name = field.name().unwrap_or_default().to_owned();
            let filename = field.file_name().map(str::to_owned);
            let declared = field.content_type().map(str::to_owned);
            let bytes = field.bytes().await?;
            if error.is_some() {
                continue;
            }
            if primary == "file" && name == "timestamp_granularities[]" && filename.is_none() {
                let levels = data
                    .as_object_mut()
                    .ok_or(InvalidUpload::Fields)?
                    .entry("timestamp_granularities")
                    .or_insert_with(|| json!([]))
                    .as_array_mut()
                    .ok_or(InvalidUpload::Fields)?;
                match std::str::from_utf8(&bytes) {
                    Ok(value @ ("word" | "segment")) if !levels.iter().any(|v| v == value) => {
                        levels.push(json!(value))
                    }
                    _ => error = Some(InvalidUpload::Fields),
                }
                continue;
            }
            let image_list = primary == "image" && name == "image[]";
            if data.get(&name).is_some() {
                error = Some(InvalidUpload::Fields);
                continue;
            }
            if image_list || name == primary || (primary == "image" && name == "mask") {
                len += bytes.len();
                digest.add(name.as_bytes());
                if let Some((_, ext)) = filename.as_deref().and_then(|s| s.rsplit_once('.')) {
                    digest.add(ext.to_ascii_lowercase().as_bytes());
                }
                digest.add(&bytes);
                let field = if image_list {
                    let images = data
                        .as_object_mut()
                        .ok_or(InvalidUpload::Fields)?
                        .entry("image")
                        .or_insert_with(|| json!([]));
                    let Some(sizes) = images.as_array_mut().filter(|sizes| sizes.len() < 16) else {
                        error = Some(InvalidUpload::Fields);
                        continue;
                    };
                    sizes.push(json!(bytes.len()));
                    "image"
                } else {
                    data[&name] = json!(bytes.len());
                    name.as_str()
                };
                if let Some(part) =
                    filename.and_then(|f| file_part(field, &f, declared.as_deref(), bytes))
                {
                    files.push((name, part));
                } else {
                    error = Some(if primary == "file" {
                        InvalidUpload::Audio
                    } else {
                        InvalidUpload::Image
                    });
                }
            } else if filename.is_none()
                && (matches!(name.as_str(), "model" | "prompt" | "response_format")
                    || fields.contains(&name.as_str()))
            {
                match std::str::from_utf8(&bytes) {
                    Ok(value) if name == "n" => match value.parse::<u64>() {
                        Ok(n) => data["n"] = json!(n),
                        Err(_) => error = Some(InvalidUpload::Fields),
                    },
                    Ok(value)
                        if name == "temperature"
                            && !value.parse::<f64>().is_ok_and(|n| (0.0..=1.0).contains(&n)) =>
                    {
                        error = Some(InvalidUpload::Fields)
                    }
                    Ok(value) => data[name] = json!(value),
                    Err(_) => error = Some(InvalidUpload::Fields),
                }
            } else {
                error = Some(InvalidUpload::Fields);
            }
        }
        if let Some(error) = error {
            return Err(error);
        }
        if data.get("timestamp_granularities").is_some()
            && data["response_format"] != "verbose_json"
        {
            return Err(InvalidUpload::Fields);
        }
        if data.get(primary).is_none() {
            return Err(InvalidUpload::Fields);
        }
        Ok((
            data,
            Self {
                files,
                len,
                digest: digest.finish(),
            },
        ))
    }

    pub fn len(&self) -> usize {
        self.len
    }

    pub(crate) fn images(&self) -> impl Iterator<Item = (&str, &[u8])> {
        self.files.iter().filter_map(|(name, part)| {
            matches!(name.as_str(), "image" | "image[]").then_some((part.mime, part.bytes.as_ref()))
        })
    }

    /// Aggregate only the bounds needed for per-image limits, without decoding pixels.
    pub fn reference_bounds(&self) -> Option<(usize, usize)> {
        let mut shortest = usize::MAX;
        let mut largest = 0;
        for (_, bytes) in self.images() {
            let (edge, area) = image_bounds(bytes)?;
            shortest = shortest.min(edge);
            largest = largest.max(area);
        }
        (largest > 0).then_some((shortest, largest))
    }

    pub fn form(&self, data: &Value) -> Option<Form> {
        let mut form = Form::new();
        for (name, file) in &self.files {
            let part = Part::stream(file.bytes.clone())
                .file_name(file.filename.clone())
                .mime_str(file.mime)
                .ok()?;
            form = form.part(name.clone(), part);
        }
        for (field, value) in data.as_object()? {
            if field == "timestamp_granularities" {
                for level in value.as_array()? {
                    form = form.text("timestamp_granularities[]", level.as_str()?.to_owned());
                }
            } else if !matches!(field.as_str(), "file" | "image" | "mask") {
                let text = if field == "n" {
                    value.as_u64()?.to_string()
                } else {
                    value.as_str()?.to_owned()
                };
                form = form.text(field.clone(), text);
            }
        }
        Some(form)
    }
}

fn image_bounds(bytes: &[u8]) -> Option<(usize, usize)> {
    let size = imagesize::blob_size(bytes).ok()?;
    let area = size.width.checked_mul(size.height)?;
    (area > 0).then_some((size.width.min(size.height), area))
}

// Match the container, declared type and extension independently of the transport.
fn image_mime(bytes: &[u8]) -> Option<&'static str> {
    if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        Some("image/png")
    } else if bytes.starts_with(b"\xff\xd8\xff") {
        Some("image/jpeg")
    } else if bytes.starts_with(b"RIFF") && bytes.get(8..12) == Some(b"WEBP") {
        Some("image/webp")
    } else {
        None
    }
}

/// Bound base64 work before allocating. Never fetch a user-supplied URL.
pub(super) fn portable_image(url: &str, remaining: usize) -> Option<usize> {
    let (mime, payload) = url.strip_prefix("data:")?.split_once(";base64,")?;
    if !matches!(mime, "image/png" | "image/jpeg" | "image/webp")
        || payload.len() > remaining.div_ceil(3) * 4
    {
        return None;
    }
    let bytes = STANDARD.decode(payload).ok()?;
    if image_mime(&bytes)? != mime || image_bounds(&bytes)?.1 > 16_777_216 {
        return None;
    }
    remaining.checked_sub(bytes.len())
}

// Validate container signatures without decoding user media in the gateway.
fn file_part(
    field: &str,
    filename: &str,
    declared: Option<&str>,
    bytes: Bytes,
) -> Option<FilePart> {
    let extension = filename.rsplit_once('.')?.1.to_ascii_lowercase();
    let riff = bytes.starts_with(b"RIFF");
    let mime = match (field, extension.as_str()) {
        ("image" | "mask", "png") => image_mime(&bytes).filter(|m| *m == "image/png")?,
        ("image", "jpg" | "jpeg") => image_mime(&bytes).filter(|m| *m == "image/jpeg")?,
        ("image", "webp") => image_mime(&bytes).filter(|m| *m == "image/webp")?,
        ("file", "wav") if riff && bytes.get(8..12) == Some(b"WAVE") => "audio/wav",
        ("file", "webm") if bytes.starts_with(b"\x1a\x45\xdf\xa3") => "audio/webm",
        ("file", "mp3" | "mpeg" | "mpga")
            if bytes.starts_with(b"ID3")
                || bytes.first() == Some(&0xff)
                    && bytes.get(1).is_some_and(|v| v & 0xe0 == 0xe0) =>
        {
            "audio/mpeg"
        }
        ("file", "m4a" | "mp4") if bytes.get(4..8) == Some(b"ftyp") => "audio/mp4",
        ("file", "ogg") if bytes.starts_with(b"OggS") => "audio/ogg",
        ("file", "flac") if bytes.starts_with(b"fLaC") => "audio/flac",
        _ => return None,
    };
    if let Some(raw) = declared {
        let actual = raw.split(';').next()?.trim().to_ascii_lowercase();
        if actual != "application/octet-stream"
            && actual != mime
            && !matches!(
                (mime, actual.as_str()),
                ("audio/wav", "audio/x-wav" | "audio/wave")
                    | ("audio/mpeg", "audio/mp3" | "video/mpeg")
                    | ("audio/mp4", "audio/x-m4a" | "audio/m4a" | "video/mp4")
                    | ("audio/webm", "video/webm")
                    | ("audio/ogg", "application/ogg")
                    | ("audio/flac", "audio/x-flac")
                    | ("image/jpeg", "image/jpg")
            )
        {
            return None;
        }
    }
    let stem = if field == "file" { "audio" } else { field };
    Some(FilePart {
        filename: format!("{stem}.{extension}"),
        mime,
        bytes,
    })
}

pub fn audio_response_type(content_type: &str) -> Option<&'static str> {
    match content_type.split(';').next()?.trim() {
        "audio/mpeg" | "audio/mp3" => Some("audio/mpeg"),
        "audio/wav" | "audio/x-wav" => Some("audio/wav"),
        "audio/ogg" => Some("audio/ogg"),
        "audio/opus" => Some("audio/opus"),
        "audio/aac" => Some("audio/aac"),
        "audio/flac" => Some("audio/flac"),
        "audio/L16" => Some("audio/L16"),
        "audio/pcm" => Some("audio/pcm"),
        "application/octet-stream" => Some("application/octet-stream"),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reference_bounds_cover_each_file_without_counting_masks() {
        fn png(w: u32, h: u32) -> FilePart {
            let mut header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR".to_vec();
            header.extend(w.to_be_bytes());
            header.extend(h.to_be_bytes());
            FilePart {
                filename: "test.png".into(),
                mime: "image/png",
                bytes: header.into(),
            }
        }
        let mut upload = Upload {
            files: vec![
                ("image[]".into(), png(512, 256)),
                ("image[]".into(), png(128, 512)),
                ("mask".into(), png(1, 1)),
            ],
            len: 72,
            digest: String::new(),
        };
        assert_eq!(upload.reference_bounds(), Some((128, 512 * 256)));
        upload.files.reverse();
        assert_eq!(upload.reference_bounds(), Some((128, 512 * 256)));
        upload.files[1].1 = png(0, 128);
        assert!(upload.reference_bounds().is_none());
        upload.files[1].1.bytes = Bytes::from_static(b"\x89PNG\r\n\x1a\n");
        assert!(upload.reference_bounds().is_none());
    }

    #[test]
    fn upload_signatures_and_declared_types_must_agree() {
        let cases: &[(&str, &str, &str, &[u8])] = &[
            ("image", "TEST.PNG", "image/png", b"\x89PNG\r\n\x1a\n"),
            ("mask", "m.png", "image/png", b"\x89PNG\r\n\x1a\n"),
            ("image", "a.jpg", "image/jpeg", b"\xff\xd8\xff"),
            ("image", "a.jpeg", "image/jpg", b"\xff\xd8\xff"),
            ("image", "a.webp", "image/webp", b"RIFF....WEBP"),
            ("file", "a.wav", "audio/x-wav", b"RIFF....WAVE"),
            ("file", "a.mp3", "audio/mp3", b"ID3"),
            ("file", "a.mpga", "audio/mpeg", b"\xff\xfb"),
            ("file", "a.mpeg", "video/mpeg", b"ID3"),
            ("file", "a.ogg", "application/ogg", b"OggS"),
            ("file", "a.flac", "audio/x-flac", b"fLaC"),
            ("file", "a.mp4", "video/mp4", b"....ftyp"),
            ("file", "a.m4a", "audio/x-m4a", b"....ftyp"),
            ("file", "a.webm", "video/webm", b"\x1a\x45\xdf\xa3"),
        ];
        for &(field, name, mime, signature) in cases {
            let data = Bytes::copy_from_slice(signature);
            for declared in [Some(mime), None, Some("application/octet-stream")] {
                assert!(
                    file_part(field, name, declared, data.clone()).is_some(),
                    "{name}"
                );
            }
            assert!(file_part(field, name, Some("text/plain"), data).is_none());
            assert!(file_part(field, name, Some(mime), Bytes::new()).is_none());
        }
    }
}
