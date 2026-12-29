//! Span-for-span parity with the Python regex layer. The fixture comes from
//! scripts/dump_parity_fixture.py; BLACKBAR_PARITY_FIXTURE points at another one.

use blackbar_core::pytext::Doc;
use blackbar_core::{dates, precision, PatternDetector};
use serde_json::{json, Value};

fn fixture() -> Value {
    let path = std::env::var("BLACKBAR_PARITY_FIXTURE").unwrap_or_else(|_| {
        concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/parity.json").to_owned()
    });
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

fn rows<'a>(fixture: &'a Value, section: &str) -> &'a [Value] {
    let rows = fixture[section].as_array().unwrap();
    assert!(!rows.is_empty(), "{section} is empty");
    rows
}

fn offset(v: &Value) -> usize {
    v.as_u64().unwrap() as usize
}

#[test]
fn detects_the_same_spans() {
    let fixture = fixture();
    let cases = rows(&fixture, "detect");
    let mut failures = Vec::new();
    for case in cases {
        let text = case[0].as_str().unwrap();
        let found: Vec<Value> = PatternDetector
            .detect(text)
            .into_iter()
            .map(|s| json!([s.start, s.end, s.text, s.category.as_str(), s.confidence, s.rule_id]))
            .collect();
        if json!(found) != case[1] {
            failures.push(format!("{text:?}\n  python {}\n  rust   {}", case[1], json!(found)));
        }
    }
    assert!(
        failures.is_empty(),
        "{} of {} texts differ:\n{}",
        failures.len(),
        cases.len(),
        failures.join("\n")
    );
}

#[test]
fn precision_helpers_agree() {
    let fixture = fixture();
    for case in rows(&fixture, "in_context") {
        let doc = Doc::new(case[0].as_str().unwrap());
        let found = precision::person_name_in_context(&doc, offset(&case[1]), offset(&case[2]));
        assert_eq!(json!(found), case[3], "{case}");
    }
    for case in rows(&fixture, "surfaces") {
        let surface = case[0].as_str().unwrap();
        assert_eq!(json!(precision::looks_distinctive(surface)), case[1], "{case}");
        assert_eq!(json!(precision::model_person_name(surface)), case[2], "{case}");
    }
}

#[test]
fn personal_date_cues_agree() {
    let fixture = fixture();
    for case in rows(&fixture, "date_cues") {
        let doc = Doc::new(case[0].as_str().unwrap());
        assert_eq!(json!(dates::has_personal_date_cue(&doc, offset(&case[1]))), case[2], "{case}");
    }
}
