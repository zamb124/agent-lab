//! Pure, exact metering. No provider, database or Python runtime in the Router build.
pub mod admission;
pub mod image;
pub mod settlement;
pub use bigdecimal::BigDecimal;
use std::{collections::HashMap, str::FromStr};

pub type Rates = [Option<BigDecimal>; 8];
pub type Counts = [Option<u64>; 6];
pub type Line = (&'static str, u64, BigDecimal, BigDecimal);

#[derive(Debug, PartialEq)]
pub enum Error {
    Invalid(&'static str),
    Missing(&'static str),
}

pub fn amount(raw: &str) -> Result<BigDecimal, Error> {
    decimal(raw, 128, false)
}

/// A posted total can contain the product of three bounded inputs (USD, FX, markup)
/// plus accumulated digits. Never apply the narrower provider limit to that product.
pub fn ledger_amount(raw: &str) -> Result<BigDecimal, Error> {
    decimal(raw, 1024, true)
}

fn decimal(raw: &str, bound: i64, signed: bool) -> Result<BigDecimal, Error> {
    let bad = || Error::Invalid("Invalid decimal amount");
    if raw.len() > bound as usize
        || !raw
            .bytes()
            .all(|b| b.is_ascii_digit() || matches!(b, b'.' | b'e' | b'E' | b'+' | b'-'))
    {
        return Err(bad());
    }
    let value = BigDecimal::from_str(raw).map_err(|_| bad())?;
    // Bound the scale before doing arithmetic on provider-controlled numbers.
    if (!signed && value < 0) || !(-bound..=bound).contains(&value.fractional_digit_count()) {
        return Err(bad());
    }
    Ok(value)
}

pub fn unit_charge(unit: &BigDecimal, quantity: u64) -> BigDecimal {
    unit * quantity
}

pub fn effective_rate(base: &str, multiplier: &str) -> Result<BigDecimal, Error> {
    Ok(amount(base)? * amount(multiplier)?)
}

/// A missing base category inherits the whole default price. A missing lifetime
/// instead inherits the effective write rate when the usage is quoted.
pub fn token_rates(
    prices: &HashMap<String, String>,
    multipliers: &HashMap<String, String>,
) -> Result<Rates, Error> {
    let names = [
        "*",
        "output",
        "cache_read",
        "cache_write",
        "cache_write_5m",
        "cache_write_1h",
        "cache_write_30m",
        "cache_write_12h",
    ];
    let mut rates: Rates = Default::default();
    for (index, key) in names.into_iter().enumerate() {
        let Some(base) = prices.get(key) else {
            if index == 0 {
                return Err(Error::Invalid("Missing default LLM token price"));
            }
            if index < 4 {
                rates[index] = rates[0].clone();
            }
            continue;
        };
        let factor = multipliers
            .get(key)
            .or_else(|| multipliers.get("*"))
            .map_or("1", String::as_str);
        rates[index] = Some(effective_rate(base, factor)?);
    }
    Ok(rates)
}

pub fn usd_charge(usd: &str, rate: &str, multiplier: &str) -> Result<BigDecimal, Error> {
    let rate = amount(rate)?;
    if rate == 0 {
        return Err(Error::Invalid("Invalid USD/RUB rate"));
    }
    Ok(effective_rate(usd, multiplier)? * rate)
}

/// Reasoning is a subset of completion tokens. An absent counter proves no quantity.
pub fn validate_totals(
    prompt: u64,
    output: Option<u64>,
    total: Option<u64>,
    reasoning: Option<u64>,
) -> Result<(), Error> {
    let computed = prompt.checked_add(output.unwrap_or_default());
    if computed.is_none() || (total.is_some() && total != computed) {
        return Err(Error::Invalid("Inconsistent total tokens"));
    }
    if reasoning.is_some() && (output.is_none() || reasoning > output) {
        return Err(Error::Invalid("Reasoning exceeds total output"));
    }
    Ok(())
}

/// Prompt includes cached reads and writes. Token lifetimes belong to one protocol only.
pub fn uncached(prompt: u64, counts: Counts) -> Result<u64, Error> {
    let [read, write, short, long, half_hour, half_day] = counts;
    let ordinary = prompt
        .checked_sub(read.unwrap_or_default())
        .and_then(|n| n.checked_sub(write.unwrap_or_default()))
        .ok_or(Error::Invalid("Invalid prompt cache counts"))?;
    let claude = short.is_some() || long.is_some();
    if half_hour.is_some() || half_day.is_some() {
        let split = half_hour.zip(half_day).and_then(|(a, b)| a.checked_add(b));
        if claude || split.is_none() || split != write {
            return Err(Error::Invalid("Invalid Responses cache lifetime counters"));
        }
    }
    if claude {
        let split = short
            .unwrap_or_default()
            .checked_add(long.unwrap_or_default());
        if split.is_none() || split != write {
            return Err(Error::Invalid("Inconsistent cache lifetime counters"));
        }
    }
    Ok(ordinary)
}

/// Rate order: input, output, cached read, default write, 5m, 1h, 30m, 12h.
pub fn quote(
    prompt: u64,
    output: u64,
    counts: Counts,
    rates: Rates,
) -> Result<(BigDecimal, Vec<Line>), Error> {
    let ordinary = uncached(prompt, counts)?;
    let [
        Some(input),
        Some(out),
        Some(read_rate),
        Some(write_rate),
        a,
        b,
        c,
        d,
    ] = rates
    else {
        return Err(Error::Invalid("Missing base token rate"));
    };
    let writes = [a, b, c, d].map(|rate| rate.unwrap_or_else(|| write_rate.clone()));
    let [read, write, ..] = counts;
    if read.is_none() && read_rate != input {
        return Err(Error::Missing("Missing cache read count"));
    }
    if write.is_none() && writes.iter().any(|v| v != &input) {
        return Err(Error::Missing("Missing cache write count"));
    }
    let mut total = BigDecimal::default();
    let mut lines = Vec::with_capacity(5);
    let mut add = |name, count: u64, price: BigDecimal| {
        if count > 0 {
            let subtotal = unit_charge(&price, count);
            total += &subtotal;
            lines.push((name, count, price, subtotal));
        }
    };
    add("input", ordinary, input);
    add("read", read.unwrap_or_default(), read_rate);
    if counts[2..].iter().all(Option::is_none) {
        if write.unwrap_or_default() > 0 && writes[1..].iter().any(|rate| rate != &writes[0]) {
            return Err(Error::Missing("Missing cache write lifetime"));
        }
        let [first, ..] = writes;
        add("write", write.unwrap_or_default(), first);
    } else {
        for ((name, count), price) in ["5m", "1h", "30m", "12h"]
            .into_iter()
            .zip(&counts[2..])
            .zip(writes)
        {
            add(name, count.unwrap_or_default(), price);
        }
    }
    add("output", output, out);
    Ok((total, lines))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_usd_and_invalid_values() {
        assert_eq!(
            usd_charge("0.1234567890123456789", "100", "1.25").unwrap(),
            amount("15.4320986265432098625").unwrap()
        );
        for v in ["NaN", "-0.01", "inf", "1e-5000000", "1e129", "1_2"] {
            assert!(amount(v).is_err());
        }
        assert!(usd_charge("1", "0", "1").is_err());
    }
    #[test]
    fn catalog_distinguishes_explicit_zero_inheritance_and_missing_rates() {
        let factors = HashMap::from([
            ("*".into(), "1.25".into()),
            ("cache_read".into(), "0".into()),
        ]);
        assert!(token_rates(&HashMap::new(), &factors).is_err());
        let prices = HashMap::from([
            ("*".into(), "0.2".into()),
            ("cache_write".into(), "0.8".into()),
            ("cache_write_5m".into(), "0".into()),
        ]);
        let rates = token_rates(&prices, &factors).unwrap();
        assert_eq!(rates[0], Some(amount("0.25").unwrap()));
        assert_eq!(rates[2], rates[0]);
        assert_eq!(rates[3], Some(BigDecimal::from(1)));
        assert_eq!(rates[4], Some(BigDecimal::from(0)));
        assert!(rates[5].is_none());
        let (cost, _) = quote(4, 0, [None, Some(4), Some(1), Some(3), None, None], rates).unwrap();
        assert_eq!(cost, 3);
    }

    #[test]
    fn totals_require_complete_non_overflowing_evidence() {
        assert!(validate_totals(u64::MAX, Some(1), None, None).is_err());
        assert!(validate_totals(1, Some(2), Some(4), None).is_err());
        assert!(validate_totals(1, None, None, Some(0)).is_err());
        assert!(validate_totals(1, Some(2), None, Some(3)).is_err());
        assert_eq!(validate_totals(1, Some(2), Some(3), Some(2)), Ok(()));
        assert_eq!(validate_totals(1, None, Some(1), None), Ok(()));
    }

    #[test]
    fn cache_invariants() {
        let max = Some(u64::MAX);
        let one = Some(1);
        for bad in [
            [max, one, None, None, None, None],
            [None, None, max, one, None, None],
            [None, None, None, None, max, one],
            [None, one, one, None, one, Some(0)],
        ] {
            assert!(uncached(u64::MAX, bad).is_err());
        }
        let rates = [1, 2, 3, 4, 5, 6, 7, 8].map(|n| Some(BigDecimal::from(n)));
        let (total, lines) = quote(
            10,
            2,
            [Some(2), Some(3), None, None, one, Some(2)],
            rates.clone(),
        )
        .unwrap();
        assert_eq!(total, 38);
        assert_eq!(lines.iter().map(|l| l.1).sum::<u64>(), 12);
        assert!(matches!(
            quote(10, 0, [one, one, None, None, None, None], rates),
            Err(Error::Missing(_))
        ));
    }
}
