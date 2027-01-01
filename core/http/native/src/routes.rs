//! Per-request policy. Transport evidence is distinct from an HTTP status or an ambiguous timeout.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Strategy {
    DirectOnly,
    ProxyOnly,
    DirectFirst,
    ProxyFirst,
    Smart,
}

impl Strategy {
    pub fn parse(name: &str) -> Option<Self> {
        Some(match name {
            "direct_only" => Self::DirectOnly,
            "proxy_only" => Self::ProxyOnly,
            "direct_first" => Self::DirectFirst,
            "proxy_first" => Self::ProxyFirst,
            "smart" => Self::Smart,
            _ => return None,
        })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Stage {
    Initial,
    Proxies(usize),
    FinalDirect,
    End,
}

pub enum Outcome<'a> {
    ConnectFailed,
    ReadTimeout,
    Response(u16, &'a str),
}

pub struct Policy {
    pub strategy: Strategy,
    pub direct_attempts: usize,
    pub oauth_final_attempts: Option<usize>,
    pub proxy_enabled: bool,
    pub remember: bool,
    pub retry_401: bool,
}

pub struct Plan {
    policy: Policy,
    remaining: usize,
    stage: Stage,
    preferred: bool,
    replayable: bool,
}

impl Plan {
    pub fn new(policy: Policy, method: &str, has_body: bool) -> Result<Self, &'static str> {
        if policy.direct_attempts == 0 || policy.oauth_final_attempts == Some(0) {
            return Err("Connection attempts must be positive");
        }
        let stage = match policy.strategy {
            Strategy::ProxyFirst | Strategy::ProxyOnly => Stage::Proxies(0),
            _ => Stage::Initial,
        };
        Ok(Self {
            remaining: policy.direct_attempts,
            policy,
            stage,
            preferred: false,
            replayable: !has_body && matches!(method, "GET" | "HEAD" | "OPTIONS"),
        })
    }

    pub fn learns(&self) -> bool {
        self.policy.remember
            && self.policy.proxy_enabled
            && matches!(
                self.policy.strategy,
                Strategy::Smart | Strategy::DirectFirst
            )
    }

    pub fn prefer_proxy(&mut self) {
        if self.learns() && self.stage == Stage::Initial {
            self.stage = Stage::Proxies(0);
            self.preferred = true;
        }
    }

    pub fn proxy_index(&self) -> Option<usize> {
        match self.stage {
            Stage::Proxies(i) => Some(i),
            _ => None,
        }
    }

    fn smart_read(&self) -> bool {
        self.replayable && self.policy.strategy == Strategy::Smart && self.policy.proxy_enabled
    }

    pub fn inspect_body(&self, status: u16) -> bool {
        self.stage == Stage::Initial && self.smart_read() && status == 400
    }

    fn retry_status(&self, status: u16, text: &str) -> bool {
        if !self.smart_read() {
            return false;
        }
        match status {
            403 | 429 | 451 => true,
            401 => self.policy.retry_401,
            400 => {
                let body = text.to_ascii_lowercase();
                body.contains("user location is not supported")
                    || body.contains("failed_precondition")
            }
            _ => false,
        }
    }

    // Return a preference change only for the path that was actually tried.
    pub fn advance(&mut self, outcome: Outcome<'_>, more_proxies: bool) -> (bool, Option<bool>) {
        use Outcome::*;
        use Stage::*;
        let connect = matches!(outcome, ConnectFailed);
        let retry = connect || (self.smart_read() && matches!(outcome, ReadTimeout));
        let mut preference = None;
        self.stage = match self.stage {
            Initial | FinalDirect if connect && self.remaining > 1 => {
                self.remaining -= 1;
                self.stage
            }
            Initial if self.policy.strategy != Strategy::DirectOnly => {
                if self.policy.proxy_enabled
                    && (retry
                        || matches!(outcome, Response(code, text) if self.retry_status(code, text)))
                {
                    Proxies(0)
                } else if connect && let Some(n) = self.policy.oauth_final_attempts {
                    self.remaining = n;
                    FinalDirect
                } else {
                    End
                }
            }
            Proxies(i)
                if more_proxies
                    && (retry || (self.replayable && matches!(outcome, Response(407, _)))) =>
            {
                Proxies(i + 1)
            }
            Proxies(_) if matches!(outcome, Response(200..=299, _)) => {
                preference = self.learns().then_some(true);
                End
            }
            Proxies(_) if self.preferred => {
                if retry || matches!(outcome, Response(..)) {
                    preference = Some(false);
                }
                if retry || (self.replayable && matches!(outcome, Response(..))) {
                    FinalDirect
                } else {
                    End
                }
            }
            Proxies(_)
                if connect
                    && matches!(
                        self.policy.strategy,
                        Strategy::ProxyFirst | Strategy::DirectFirst
                    ) =>
            {
                preference = self.learns().then_some(false);
                self.remaining = self
                    .policy
                    .oauth_final_attempts
                    .unwrap_or(self.policy.direct_attempts);
                FinalDirect
            }
            _ => End,
        };
        (self.stage != End, preference)
    }
}

#[cfg(test)]
mod tests {
    use super::{Outcome::*, *};
    use Strategy::*;

    fn plan(strategy: Strategy, method: &str, body: bool) -> Plan {
        Plan::new(
            Policy {
                strategy,
                direct_attempts: 1,
                oauth_final_attempts: None,
                proxy_enabled: true,
                retry_401: false,
                remember: true,
            },
            method,
            body,
        )
        .unwrap()
    }

    #[test]
    fn ambiguous_delivery_never_replays_a_write() {
        for strategy in [DirectOnly, ProxyOnly, Smart, DirectFirst, ProxyFirst] {
            for (method, body) in [("POST", false), ("GET", true), ("PUT", true)] {
                for prefer in [false, true] {
                    for event in [
                        ReadTimeout,
                        Response(403, ""),
                        Response(407, ""),
                        Response(429, ""),
                        Response(400, "FAILED_PRECONDITION"),
                    ] {
                        let mut p = plan(strategy, method, body);
                        if prefer {
                            p.prefer_proxy();
                        }
                        assert!(!p.advance(event, true).0);
                        assert!(!p.advance(ConnectFailed, true).0);
                    }
                }
            }
        }
    }

    #[test]
    fn one_way_fallback_and_sticky_learning() {
        let mut p = plan(Smart, "GET", false);
        assert!(p.inspect_body(400));
        assert_eq!(
            p.advance(Response(400, "FAILED_PRECONDITION"), true),
            (true, None)
        );
        assert_eq!(p.proxy_index(), Some(0));
        assert_eq!(p.advance(ReadTimeout, true), (true, None));
        assert_eq!(p.proxy_index(), Some(1));
        assert_eq!(p.advance(Response(200, ""), false), (false, Some(true)));
        let mut p = plan(Smart, "GET", false);
        p.prefer_proxy();
        assert_eq!(p.advance(Response(403, ""), false), (true, Some(false)));
        assert_eq!(p.proxy_index(), None);
        assert!(!p.advance(Response(403, ""), false).0);
    }

    #[test]
    fn mandatory_proxy_and_oauth_budgets_are_bounded() {
        let mut p = plan(ProxyOnly, "POST", true);
        assert_eq!(p.proxy_index(), Some(0));
        assert!(p.advance(ConnectFailed, true).0);
        assert_eq!(p.proxy_index(), Some(1));
        assert!(!p.advance(ConnectFailed, false).0);
        for enabled in [false, true] {
            let mut p = Plan::new(
                Policy {
                    strategy: DirectFirst,
                    direct_attempts: 3,
                    oauth_final_attempts: Some(2),
                    proxy_enabled: enabled,
                    remember: false,
                    retry_401: false,
                },
                "POST",
                true,
            )
            .unwrap();
            let mut routes = Vec::new();
            loop {
                routes.push(p.proxy_index());
                if !p.advance(ConnectFailed, false).0 {
                    break;
                }
                assert!(routes.len() <= 6);
            }
            assert_eq!(routes.iter().filter(|x| x.is_none()).count(), 5);
            assert_eq!(
                routes.iter().filter(|x| x.is_some()).count(),
                usize::from(enabled)
            );
        }
    }
}
