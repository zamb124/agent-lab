//! Keep the input position and vector space stable across batch responses.
use base64::{Engine as _, engine::general_purpose::STANDARD};
use serde_json::Value;

pub struct Batch {
    count: usize,
    dimensions: Option<usize>,
    encoded: bool,
}

fn token_sequence(value: &Value) -> bool {
    value.as_array().is_some_and(|tokens| {
        !tokens.is_empty() && tokens.iter().all(|token| token.as_u64().is_some())
    })
}

impl Batch {
    pub fn from_request(body: &Value) -> Option<Self> {
        let input = &body["input"];
        let count = if input.is_string() || token_sequence(input) {
            1
        } else {
            let items = input.as_array()?;
            if items.is_empty()
                || !(items.iter().all(Value::is_string) || items.iter().all(token_sequence))
            {
                return None;
            }
            items.len()
        };
        let dimensions = match body.get("dimensions") {
            Some(d) => Some(usize::try_from(d.as_u64().filter(|n| *n > 0)?).ok()?),
            None => None,
        };
        let encoded = match body.get("encoding_format") {
            None => false,
            Some(v) if v == "float" => false,
            Some(v) if v == "base64" => true,
            _ => return None,
        };
        Some(Self {
            count,
            dimensions,
            encoded,
        })
    }

    pub fn pricing_dimensions(&self) -> Value {
        serde_json::json!({"inputs":self.count, "dimensions":self.dimensions})
    }

    fn width(&self, embedding: &Value) -> Option<usize> {
        if self.encoded {
            let bytes = STANDARD.decode(embedding.as_str()?).ok()?;
            let (floats, remainder) = bytes.as_chunks::<4>();
            if !remainder.is_empty() || !floats.iter().all(|v| f32::from_le_bytes(*v).is_finite()) {
                return None;
            }
            return Some(floats.len());
        }
        let vector = embedding.as_array()?;
        vector
            .iter()
            .all(|v| v.as_f64().is_some_and(|x| (x as f32).is_finite()))
            .then_some(vector.len())
    }

    pub fn order_response(&self, reply: &mut Value) -> Option<()> {
        let items = crate::providers::ordered(reply.get_mut("data")?, self.count)?;
        let mut dimensions = self.dimensions;
        for item in items {
            let width = self.width(&item["embedding"])?;
            if width == 0 || *dimensions.get_or_insert(width) != width {
                return None;
            }
        }
        Some(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn validate_positions_and_width() {
        let batch = Batch::from_request(&json!({"input":["a","b"]})).unwrap();
        let a = json!({"index":0,"embedding":[1.0,2.0]});
        let b = json!({"index":1,"embedding":[2.0,3.0]});
        let mut response = json!({"data":[b,a]});
        batch.order_response(&mut response).unwrap();
        assert_eq!(response["data"][0], a);
        for items in [
            json!([a]),
            json!([a, a]),
            json!([a,{"index":2,"embedding":[1.0,2.0]}]),
            json!([a,{"index":1,"embedding":[2]}]),
            json!([a,{"index":1,"embedding":[false,2]}]),
        ] {
            assert!(batch.order_response(&mut json!({"data":items})).is_none());
        }
        assert!(Batch::from_request(&json!({"input":["a",0]})).is_none());
        assert!(Batch::from_request(&json!({"input":[]})).is_none());
        assert_eq!(
            Batch::from_request(&json!({"input":[1,2]})).unwrap().count,
            1
        );
        assert_eq!(
            Batch::from_request(&json!({"input":[[1],[2,3]]}))
                .unwrap()
                .count,
            2
        );
    }

    #[test]
    fn validate_encoded_vectors() {
        let batch =
            Batch::from_request(&json!({"input":"a","encoding_format":"base64","dimensions":1}))
                .unwrap();
        for (bytes, valid) in [
            (vec![0; 4], true),
            (vec![0; 8], false),
            (vec![0; 3], false),
            (f32::NAN.to_le_bytes().to_vec(), false),
        ] {
            let mut reply = json!({"data":[{"index":0,"embedding":STANDARD.encode(bytes)}]});
            assert_eq!(batch.order_response(&mut reply).is_some(), valid);
        }
    }
}
