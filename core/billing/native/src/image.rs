//! Price-affecting image bounds. Only normalized dimensions cross this boundary.
use serde_json::Value;

pub fn validate(
    editing: bool,
    fields: &[Value],
    dimensions: &Value,
    rules: &Value,
) -> Result<(), &'static str> {
    let present = |name: &str| fields.iter().any(|field| field == name);
    if editing {
        let rule = &rules["image"];
        if present("mask")
            || present("input_fidelity")
            || !within(&dimensions["input_images"], rule)
        {
            return Err("image");
        }
        if let Some(min) = rule["min_edge"].as_u64()
            && dimensions["smallest_input_edge"]
                .as_u64()
                .is_none_or(|v| v < min)
        {
            return Err("min_edge");
        }
        if let Some(max) = rule["max_pixels"].as_u64()
            && dimensions["largest_input_pixels"]
                .as_u64()
                .is_none_or(|v| v == 0 || v > max)
        {
            return Err("max_pixels");
        }
    }
    let count = &dimensions["images"];
    if !matches!(count.as_u64(), Some(1..=10)) {
        return Err("n");
    }
    if present("size") && (present("resolution") || present("aspect_ratio")) {
        return Err("size");
    }
    for name in [
        "n",
        "size",
        "quality",
        "output_format",
        "resolution",
        "aspect_ratio",
        "background",
        "output_compression",
        "seed",
    ] {
        if name != "n" && !present(name) {
            continue;
        }
        if name == "n" && rules[name].is_null() && count == 1 {
            continue;
        }
        let value = if name == "n" {
            count
        } else {
            &dimensions[name]
        };
        let rule = if name == "size" && value.as_str().is_some_and(|s| !s.contains('x')) {
            &rules["resolution"]
        } else {
            &rules[name]
        };
        let permitted = match rule["type"].as_str() {
            Some("range") => within(value, rule),
            Some("enum") => {
                value.is_string() && rule["values"].as_array().is_some_and(|v| v.contains(value))
            }
            Some("boolean") if name == "seed" => value.is_i64() || value.is_u64(),
            Some("boolean") if name == "size" => value
                .as_str()
                .and_then(|s| s.split_once('x'))
                .is_some_and(|(x, y)| {
                    [x, y].into_iter().all(|n| {
                        n.bytes().all(|c| c.is_ascii_digit()) && n.bytes().any(|c| c != b'0')
                    })
                }),
            _ => false,
        };
        if !permitted {
            return Err(name);
        }
    }
    Ok(())
}

fn within(value: &Value, rule: &Value) -> bool {
    matches!((rule["min"].as_i64(),value.as_i64(),rule["max"].as_i64()),
        (Some(lo), Some(v), Some(hi)) if lo <= v && v <= hi)
}

pub fn validate_wire(editing: bool, raw: &str) -> Result<Option<&'static str>, serde_json::Error> {
    let (fields, dimensions, rules): (Vec<Value>, Value, Value) = serde_json::from_str(raw)?;
    Ok(validate(editing, &fields, &dimensions, &rules).err())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn exact_boundaries_and_types_only() {
        let rules = json!({"image":{"min":1,"max":2,"min_edge":16,"max_pixels":1024},
            "n":{"type":"range","min":1,"max":2},"size":{"type":"boolean"},
            "quality":{"type":"enum","values":["high"]},"seed":{"type":"boolean"}});
        let fields = [json!("size"), json!("quality"), json!("seed")];
        let good = json!({"images":2,"size":"16x32","seed":0,"quality":"high",
            "input_images":2,"smallest_input_edge":16,"largest_input_pixels":1024});
        assert_eq!(validate(true, &fields, &good, &rules), Ok(()));
        for (field, value, reason) in [
            ("images", json!(true), "n"),
            ("images", json!(3), "n"),
            ("largest_input_pixels", json!(1025), "max_pixels"),
            ("smallest_input_edge", json!(15), "min_edge"),
            ("input_images", json!(3), "image"),
            ("size", json!("16x0"), "size"),
            ("seed", json!(true), "seed"),
            ("quality", json!("auto"), "quality"),
        ] {
            let mut bad = good.clone();
            bad[field] = value;
            assert_eq!(validate(true, &fields, &bad, &rules), Err(reason));
        }
    }
}
