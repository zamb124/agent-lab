//! Authenticated context for an encrypted Router publication. Both the issuer
//! and the reader must reproduce these exact bytes, including for old records.
pub enum PublicationScope<'a> {
    Readiness {
        release: &'a str,
    },
    Route {
        company: &'a str,
        project: &'a str,
        principal: &'a str,
        release: &'a str,
        model: &'a str,
        method: &'a str,
        target: &'a str,
        revision: &'a str,
    },
}

impl PublicationScope<'_> {
    pub fn encode(self) -> serde_json::Result<Vec<u8>> {
        match self {
            Self::Readiness { release } => serde_json::to_vec(&["router-readiness-v1", release]),
            Self::Route {
                company,
                project,
                principal,
                release,
                model,
                method,
                target,
                revision,
            } => serde_json::to_vec(&[
                "router-publication-v1",
                company,
                project,
                principal,
                release,
                model,
                method,
                target,
                revision,
            ]),
        }
    }
}
