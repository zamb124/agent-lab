//! Bounded SSE decoding for all provider streams.
use axum::body::Bytes;

const MAX_EVENT: usize = 1024 * 1024;

#[derive(Default)]
pub struct Decoder {
    line: Vec<u8>,
    name: Option<String>,
    data: String,
    size: usize,
    after_cr: bool,
}

pub struct Event {
    pub name: Option<String>,
    pub data: String,
}

impl Event {
    pub fn json(&self) -> Option<serde_json::Value> {
        let frame: serde_json::Value = serde_json::from_str(&self.data).ok()?;
        (frame.is_object() && frame["error"].is_null()).then_some(frame)
    }
}

impl Decoder {
    // The next chunk may start in the middle of a codepoint or of a CRLF pair.
    pub fn next(&mut self, chunk: &mut Bytes) -> Result<Option<Event>, ()> {
        while !chunk.is_empty() {
            if self.after_cr {
                self.after_cr = false;
                if chunk[0] == b'\n' {
                    let _ = chunk.split_to(1);
                    continue;
                }
            }
            let end = chunk.iter().position(|b| matches!(b, b'\n' | b'\r'));
            let len = end.unwrap_or(chunk.len());
            self.size += len;
            if self.size > MAX_EVENT {
                return Err(());
            }
            self.line.extend_from_slice(&chunk.split_to(len));
            if end.is_none() {
                break;
            }
            self.after_cr = chunk.split_to(1)[0] == b'\r';
            let line = std::str::from_utf8(&self.line).map_err(|_| ())?;
            if line.is_empty() {
                self.size = 0;
                let name = self.name.take();
                if !self.data.is_empty() {
                    self.data.pop();
                    return Ok(Some(Event {
                        name,
                        data: std::mem::take(&mut self.data),
                    }));
                }
            } else {
                let (key, value) = line.split_once(':').unwrap_or((line, ""));
                let value = value.strip_prefix(' ').unwrap_or(value);
                match key {
                    "data" => {
                        self.data.push_str(value);
                        self.data.push('\n');
                    }
                    "event" => self.name = Some(value.to_owned()),
                    _ => {}
                }
            }
            self.line.clear();
        }
        Ok(None)
    }
}

pub enum Frame {
    Delta(Bytes),
    Terminal(Bytes, bool),
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_split_including_utf8_crlf_and_multiline_data() {
        let input = ": heartbeat\r\nevent: response.created\r\ndata: {\r\ndata: \"text\":\"ответ\"}\r\n\r\n".as_bytes();
        for split in 0..=input.len() {
            let mut decoder = Decoder::default();
            let mut events = vec![];
            for part in [&input[..split], &input[split..]] {
                let mut bytes = Bytes::copy_from_slice(part);
                while let Some(evt) = decoder.next(&mut bytes).unwrap() {
                    events.push(evt);
                }
            }
            assert_eq!(events.len(), 1);
            assert_eq!(events[0].name.as_deref(), Some("response.created"));
            assert_eq!(events[0].data, "{\n\"text\":\"ответ\"}");
        }
    }

    #[test]
    fn refuse_oversized_multiline_event() {
        let mut bytes = Bytes::from("data: a\n".repeat(MAX_EVENT / 6));
        assert!(Decoder::default().next(&mut bytes).is_err());
    }
}
