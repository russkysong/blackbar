//! A detected span as character offsets into the canonical document string.
//! Mirrors redactor.models.TextSpan (regex layer only).

#[derive(Debug, Clone, PartialEq)]
pub struct TextSpan {
    pub start: usize,
    pub end: usize,
    pub text: String,
    pub category: crate::categories::Category,
    pub confidence: f64,
    /// Which registered rule produced this span; None for NER/structure spans.
    pub rule_id: Option<String>,
}
