//! Detection categories — mirrors redactor.models.Category.

use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Category {
    Person,
    Org,
    Address,
    Phone,
    Email,
    Amount,
    /// Personal date (DOB, signature date) — auto-redact.
    Date,
    /// Operative date (effective/term/maturity/expiration) — detected but
    /// routed to human review, not auto-redacted.
    DateOperative,
    Id,
    Ssn,
    CreditCard,
    Bank,
    GovId,
    Ip,
    Url,
    Crypto,
    /// Governing-law/venue place — detected, routed to review.
    Jurisdiction,
    Other,
}

impl Category {
    pub fn as_str(self) -> &'static str {
        match self {
            Category::Person => "person",
            Category::Org => "org",
            Category::Address => "address",
            Category::Phone => "phone",
            Category::Email => "email",
            Category::Amount => "amount",
            Category::Date => "date",
            Category::DateOperative => "date_operative",
            Category::Id => "id",
            Category::Ssn => "ssn",
            Category::CreditCard => "credit_card",
            Category::Bank => "bank",
            Category::GovId => "gov_id",
            Category::Ip => "ip",
            Category::Url => "url",
            Category::Crypto => "crypto",
            Category::Jurisdiction => "jurisdiction",
            Category::Other => "other",
        }
    }
}

impl fmt::Display for Category {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}
