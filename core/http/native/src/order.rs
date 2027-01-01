//! Server-approved order for one model invocation. Direct fallback is opt-in.
use Route::*;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Route {
    Direct,
    Proxy,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Order {
    pub primary: Route,
    pub alternate: Option<Route>,
}

const POLICIES: [(&str, Route, Option<Route>); 4] = [
    ("direct", Direct, None),
    ("proxy", Proxy, Some(Proxy)),
    ("direct_then_proxy", Direct, Some(Proxy)),
    ("proxy_then_direct", Proxy, Some(Direct)),
];

fn policy(mode: &str) -> Option<(&'static str, Route, Option<Route>)> {
    POLICIES.iter().copied().find(|p| p.0 == mode)
}

/// A narrower company setting cannot reopen transports forbidden by System.
pub fn choices(mode: &str, flexible: bool) -> Vec<&'static str> {
    let Some((name, primary, alternate)) = policy(mode) else {
        return vec!["blocked"];
    };
    if flexible || alternate.is_some_and(|route| route != primary) {
        POLICIES.iter().map(|p| p.0).chain(["blocked"]).collect()
    } else {
        vec![name, "blocked"]
    }
}

/// Apply recipient ownership and an explicit proxy requirement to the scoped policy.
pub fn restrict(mode: &str, owner_matches: bool, proxy_required: bool) -> &'static str {
    let Some((name, primary, alternate)) = policy(mode) else {
        return "blocked";
    };
    if !owner_matches {
        return "blocked";
    }
    if !proxy_required {
        return name;
    }
    if primary == Proxy || alternate == Some(Proxy) {
        "proxy"
    } else {
        "blocked"
    }
}

impl Order {
    pub fn from_policy(mode: &str) -> Option<Self> {
        let (_, primary, alternate) = policy(mode)?;
        Some(Self { primary, alternate })
    }

    /// The issuer can withdraw a fallback if there are no other routes.
    /// A direct backup of a direct route is never a separate transport.
    pub fn from_grant(primary: Route, can_replace: bool, direct_backup: bool) -> Option<Self> {
        if direct_backup && (!can_replace || primary != Proxy) {
            return None;
        }
        let alternate = can_replace.then_some(if direct_backup { Direct } else { Proxy });
        Some(Self { primary, alternate })
    }

    pub fn allows_replacement(self, next: Route, distinct: bool) -> bool {
        distinct && self.alternate == Some(next)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn published_order_is_the_upper_bound_on_grants() {
        for name in ["blocked", "unknown", ""] {
            assert!(Order::from_policy(name).is_none());
        }
        for mode in ["direct", "direct_then_proxy", "proxy", "proxy_then_direct"] {
            let rule = Order::from_policy(mode).unwrap();
            let grant = Order::from_grant(
                rule.primary,
                rule.alternate.is_some(),
                rule.alternate == Some(Direct),
            );
            assert_eq!(grant, Some(rule));
            let narrowed = Order::from_grant(rule.primary, false, false).unwrap();
            for next in [Direct, Proxy] {
                assert!(!narrowed.allows_replacement(next, true));
                assert!(!rule.allows_replacement(next, false));
                assert_eq!(
                    rule.allows_replacement(next, true),
                    rule.alternate == Some(next)
                );
            }
        }
        assert!(Order::from_grant(Direct, true, true).is_none());
        assert!(Order::from_grant(Proxy, false, true).is_none());
    }

    #[test]
    fn recipient_and_deployment_constraints_only_narrow_permissions() {
        for mode in ["unknown", "blocked", ""] {
            assert_eq!(choices(mode, true), ["blocked"]);
            assert_eq!(restrict(mode, true, false), "blocked");
        }
        for (mode, _, _) in POLICIES {
            assert_eq!(restrict(mode, false, false), "blocked");
            assert_eq!(restrict(mode, false, true), "blocked");
            assert_eq!(restrict(mode, true, false), mode);
            assert_eq!(choices(mode, true).len(), 5);
            let forced = restrict(mode, true, true);
            if mode == "direct" {
                assert_eq!(forced, "blocked");
            } else {
                assert_eq!(forced, "proxy");
                assert_eq!(choices(forced, false), ["proxy", "blocked"]);
            }
        }
    }
}
