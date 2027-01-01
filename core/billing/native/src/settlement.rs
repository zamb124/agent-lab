//! Decision for a locked Router operation. A quote is computed by Billing from the
//! frozen tariff, never copied from a client or a provider as an amount in RUB.
use crate::{BigDecimal, unit_charge};

pub enum Tariff<'a> {
    Byok,
    Free(&'a str),
    Units { quantity: u64, rate: BigDecimal },
    Managed { quote: Option<BigDecimal> },
}

pub enum Evidence {
    Tokens,
    Image,
    Units(u64),
    ProviderPause(u64),
    Missing,
}

pub struct Receipt<'a> {
    pub outcome: &'a str,
    pub evidence: Evidence,
    pub provider_usd: Option<BigDecimal>,
}

#[derive(Debug, PartialEq)]
pub enum Decision {
    Conflict,
    Release,
    Review,
    Quarantine,
    /// Zero-cost BYOK, Free and unmetered local resources are independent of funds.
    RecordZero,
    /// The caller checks live funds under the same company lock before posting.
    Charge(BigDecimal),
}

/// A live balance and an optional spending ceiling share the same exact comparison.
pub fn remaining(limit: BigDecimal, charges: &[BigDecimal]) -> Result<BigDecimal, crate::Error> {
    if charges.iter().any(|n| *n < 0) {
        return Err(crate::Error::Invalid("Negative spending or reservation"));
    }
    Ok(limit - charges.iter().sum::<BigDecimal>())
}

/// The shared PostgreSQL adapter decodes NUMERIC into a 96-bit coefficient
/// with scale 0..=28. PostgreSQL itself accepts more. Never post a value that
/// another reader would round, silently replace with zero, or fail to read.
pub fn representable(value: &BigDecimal) -> bool {
    let normalized = value.normalized();
    let scale = normalized.fractional_digit_count();
    if !(-28..=28).contains(&scale) {
        return false;
    }
    let (coefficient, _) = normalized.with_scale(scale.max(0)).as_bigint_and_exponent();
    coefficient.bits() <= 96
}

pub fn can_post(balance: BigDecimal, spent: BigDecimal, charge: &BigDecimal) -> bool {
    *charge >= 0
        && representable(charge)
        && representable(&(balance - charge))
        && representable(&(spent + charge))
}

pub fn decide(
    origin: &str,
    endpoint: &str,
    held: BigDecimal,
    tariff: Tariff<'_>,
    receipt: Receipt<'_>,
) -> Decision {
    use Decision::*;
    use Evidence::*;
    if held < 0 {
        return Review;
    }
    if let ProviderPause(seconds) = receipt.evidence {
        // A Free pool cooldown must never release a paid reservation.
        return if matches!(tariff, Tariff::Free(provider) if !provider.is_empty())
            && origin == "platform"
            && held == 0
            && receipt.outcome == "rejected"
            && receipt.provider_usd.is_none()
            && (1..=86400).contains(&seconds)
        {
            Release
        } else {
            Conflict
        };
    }
    if receipt.outcome == "rejected" {
        return if matches!(receipt.evidence, Missing) && receipt.provider_usd.is_none() {
            Release
        } else {
            Review
        };
    }
    // A broken stream may still contain proof of a positive upstream charge.
    // Stop offering the model, but never turn an uncertain outcome into a debit.
    if origin == "platform"
        && matches!(tariff, Tariff::Free(provider) if !provider.is_empty())
        && receipt.provider_usd.as_ref().is_some_and(|usd| *usd > 0)
    {
        return Quarantine;
    }
    if receipt.outcome != "completed" {
        return Review;
    }
    if let Tariff::Units { quantity, rate } = tariff {
        if !matches!(receipt.evidence, Units(n) if n == quantity)
            || receipt.provider_usd.is_some()
            || unit_charge(&rate, quantity) != held
        {
            return Review;
        }
        return match origin {
            "company" if held == 0 => RecordZero,
            "platform" if rate == 0 => RecordZero,
            "platform" => Charge(held),
            _ => Review,
        };
    }
    match receipt.evidence {
        Tokens => {}
        Image
            if matches!(endpoint, "images/generations" | "images/edits")
                && receipt.provider_usd.is_some() => {}
        _ => return Review,
    }
    match (origin, tariff) {
        ("company", Tariff::Byok) if held == 0 => RecordZero,
        ("platform", Tariff::Free(provider))
            if held == 0
                && !provider.is_empty()
                && (provider == "inference" || receipt.provider_usd.is_some_and(|v| v == 0)) =>
        {
            RecordZero
        }
        ("platform", Tariff::Managed { quote: Some(price) }) if price >= 0 && price <= held => {
            Charge(price)
        }
        _ => Review,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::amount;
    use Decision::*;
    use Evidence::*;

    fn receipt<'a>(outcome: &'a str, evidence: Evidence, cost: Option<&str>) -> Receipt<'a> {
        Receipt {
            outcome,
            evidence,
            provider_usd: cost.map(|v| amount(v).unwrap()),
        }
    }

    #[test]
    fn exact_headroom_includes_all_posted_digits() {
        let spent = amount("0.99999999999999999999999999999").unwrap();
        assert_eq!(
            remaining(1.into(), &[spent.clone(), amount("1e-29").unwrap()]).unwrap(),
            BigDecimal::from(0)
        );
        assert_eq!(
            remaining(1.into(), &[spent, amount("2e-29").unwrap()]).unwrap(),
            -amount("1e-29").unwrap()
        );
        assert_eq!(
            remaining((-1).into(), &[0.into()]).unwrap(),
            BigDecimal::from(-1)
        );
        assert!(remaining(1.into(), &[0.into(), (-1).into()]).is_err());
    }

    #[test]
    fn exact_postings_require_readable_debit_balance_and_expense() {
        let fits = |s| representable(&amount(s).unwrap());
        assert!(fits("79228162514264337593543950335"));
        assert!(!fits("79228162514264337593543950336"));
        assert!(!fits("1e29"));
        assert!(fits("1e-28"));
        assert!(!fits("1e-29"));
        assert!(fits("1.00000000000000000000000000000000000000"));
        let small = amount("1e-28").unwrap();
        assert!(can_post(1.into(), 0.into(), &small));
        assert!(!can_post(10.into(), 0.into(), &small));
        assert!(!can_post(1.into(), 10.into(), &small));
    }

    #[test]
    fn lost_stream_never_charges_and_still_reports_free_spend() {
        for outcome in ["unknown", "completed"] {
            for cost in ["1e-100", "0.001000000000000000000001"] {
                assert_eq!(
                    decide(
                        "platform",
                        "messages",
                        0.into(),
                        Tariff::Free("vendor"),
                        receipt(outcome, Tokens, Some(cost))
                    ),
                    Quarantine
                );
            }
        }
        for outcome in ["unknown", "unexpected"] {
            assert_eq!(
                decide(
                    "platform",
                    "messages",
                    1.into(),
                    Tariff::Managed {
                        quote: Some(1.into())
                    },
                    receipt(outcome, Tokens, Some("1"))
                ),
                Review
            );
        }
        assert_eq!(
            decide(
                "platform",
                "messages",
                1.into(),
                Tariff::Managed { quote: None },
                receipt("rejected", Missing, None)
            ),
            Release
        );
        assert_eq!(
            decide(
                "platform",
                "messages",
                1.into(),
                Tariff::Managed { quote: None },
                receipt("rejected", Tokens, Some("1"))
            ),
            Review
        );
    }

    #[test]
    fn only_a_rejected_free_request_can_pause_the_pool() {
        let pause = |origin, held, terms, outcome, delay| {
            decide(
                origin,
                "chat/completions",
                BigDecimal::from(held),
                terms,
                receipt(outcome, ProviderPause(delay), None),
            )
        };
        let pool = || Tariff::Free("vendor");
        for delay in [1, 86400] {
            assert_eq!(pause("platform", 0, pool(), "rejected", delay), Release);
        }
        for delay in [0, 86401] {
            assert_eq!(pause("platform", 0, pool(), "rejected", delay), Conflict);
        }
        assert_eq!(pause("platform", 1, pool(), "rejected", 3), Conflict);
        assert_eq!(pause("platform", 0, pool(), "unknown", 3), Conflict);
        assert_eq!(pause("company", 0, Tariff::Byok, "rejected", 3), Conflict);
        assert_eq!(
            pause(
                "platform",
                1,
                Tariff::Managed { quote: None },
                "rejected",
                3
            ),
            Conflict
        );
    }

    #[test]
    fn payer_price_and_evidence_cannot_be_substituted() {
        let quoted = |price| Tariff::Managed {
            quote: Some(amount(price).unwrap()),
        };
        let tokens = || receipt("completed", Tokens, None);
        let image = || receipt("completed", Image, Some("1"));
        assert_eq!(
            decide(
                "platform",
                "messages",
                1.into(),
                quoted("1.00000000000000000000000000001"),
                tokens()
            ),
            Review
        );
        assert_eq!(
            decide("platform", "messages", 1.into(), quoted("1"), tokens()),
            Charge(1.into())
        );
        assert_eq!(
            decide("platform", "messages", 1.into(), quoted("1"), image()),
            Review
        );
        assert_eq!(
            decide("platform", "images/edits", 1.into(), quoted("1"), image()),
            Charge(1.into())
        );
        assert_eq!(
            decide("company", "messages", 0.into(), quoted("0"), tokens()),
            Review
        );
        assert_eq!(
            decide("company", "messages", 1.into(), Tariff::Byok, tokens()),
            Review
        );
        assert_eq!(
            decide("company", "messages", 0.into(), Tariff::Byok, tokens()),
            RecordZero
        );
        assert_eq!(
            decide(
                "platform",
                "messages",
                0.into(),
                Tariff::Free("vendor"),
                tokens()
            ),
            Review
        );
        assert_eq!(
            decide(
                "platform",
                "messages",
                0.into(),
                Tariff::Free("inference"),
                tokens()
            ),
            RecordZero
        );
        assert_eq!(
            decide("platform", "messages", 0.into(), Tariff::Byok, tokens()),
            Review
        );
        assert_eq!(
            decide(
                "company",
                "messages",
                0.into(),
                Tariff::Byok,
                receipt("completed", Units(0), None)
            ),
            Review
        );
    }

    #[test]
    fn exact_local_quantity_is_required_even_at_zero_price() {
        for (rate, held, quantity, expected) in [
            (0, 0, 2, RecordZero),
            (0, 0, 3, Review),
            (1, 2, 2, Charge(2.into())),
            (1, 2, 1, Review),
            (1, 3, 2, Review),
        ] {
            let tariff = Tariff::Units {
                quantity: 2,
                rate: rate.into(),
            };
            assert_eq!(
                decide(
                    "platform",
                    "embeddings",
                    held.into(),
                    tariff,
                    receipt("completed", Units(quantity), None)
                ),
                expected
            );
        }
    }
}
