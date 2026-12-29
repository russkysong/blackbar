//! blackbar-core — the deterministic detection engine, ported 1:1 from
//! src/redactor/detection (patterns.py, checksums.py, dates.py, precision.py).
//!
//! Design rules carried over from the Python original:
//! - capitalization-dependent patterns are CASE-SENSITIVE;
//! - no bare-number "amount" pattern; money needs a currency symbol/code
//!   or an explicit money label;
//! - multi-word entity tokens may wrap on spaces/newlines, never page breaks;
//! - over-detection is the safe direction (review trims false positives).
//!
//! The Python runtime is the reference implementation; this crate mirrors
//! its rule list, ids, groups, confidences and validators, and the parity
//! test compares span-for-span against a fixture run.

pub mod categories;
pub mod checksums;
pub mod dates;
pub mod patterns;
pub mod precision;
pub mod pytext;
pub mod rules_table;
pub mod spans;

pub use categories::Category;
pub use patterns::PatternDetector;
pub use spans::TextSpan;
