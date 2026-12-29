//! Tell a distinctive entity name apart from a common-word defined term or
//! section heading. Port of src/redactor/detection/precision.py.

use crate::patterns::{is_stopword_name, trailing_org_name};
use crate::pytext::{hit, is_space, re, rstrip, split_ws, Doc};
use crate::rules_table::{_GIVEN_NAMES, _ORG_SUFFIX_WORDS};
use std::collections::HashSet;
use std::io::Read;
use std::sync::OnceLock;

static COMMON_WORDS_GZ: &[u8] =
    include_bytes!("../../../src/redactor/detection/data/common_words.txt.gz");

/// Market, statute, and form acronyms. They are not coined organization names.
const DOC_ACRONYMS: &[&str] = &[
    "MSA", "NDA", "SOW", "SLA", "MOU", "LOI", "RFP", "DPA", "BAA", "EULA", "POC", "IP", "IT",
    "PDF", "ITAR", "CEO", "CFO", "COO", "CLO", "SEC", "IRS", "FDA", "EMA", "GAAP", "ERISA",
    "HIPAA", "SOX", "COBRA", "ADEA", "FICA", "DGCL", "SOFR", "RFR", "LLC", "INC", "LTD",
];

const ORDINARY_COMPOUNDS: &[&str] = &["childcare", "majeure"];

fn common_words() -> &'static HashSet<String> {
    static WORDS: OnceLock<HashSet<String>> = OnceLock::new();
    WORDS.get_or_init(|| {
        let mut text = String::new();
        flate2::read::GzDecoder::new(COMMON_WORDS_GZ)
            .read_to_string(&mut text)
            .expect("bundled word list");
        text.lines()
            .map(|line| line.trim_matches(is_space))
            .filter(|word| !word.is_empty())
            .map(str::to_owned)
            .collect()
    })
}

/// The last two characters are the same consonant ("shipp", "runn").
fn doubled_consonant(stem: &str) -> bool {
    let b = stem.as_bytes();
    b.len() >= 2 && b[b.len() - 1] == b[b.len() - 2] && !b"aeiou".contains(&b[b.len() - 1])
}

/// The word, its singular, or its base verb is in the dictionary. `token` is
/// lowercase ASCII (it comes from `[a-z]+`).
fn is_common(token: &str) -> bool {
    let words = common_words();
    let known = |w: &str| words.contains(w);
    if ORDINARY_COMPOUNDS.contains(&token) || known(token) {
        return true;
    }
    if token.strip_suffix("ies").is_some_and(|stem| known(&format!("{stem}y"))) {
        return true;
    }
    if token.strip_suffix("es").is_some_and(known) || token.strip_suffix('s').is_some_and(known) {
        return true;
    }
    if let Some(stem) = token.strip_suffix("ing") {
        if known(stem) || known(&format!("{stem}e")) {
            return true;
        }
        // Gated on a doubled consonant: ungated, "keating" and "goldring"
        // would lose real surnames.
        if doubled_consonant(stem) && known(&stem[..stem.len() - 1]) {
            return true;
        }
    }
    // Short tokens ("Reed") are not past participles.
    if token.len() >= 5 {
        if token.strip_suffix("ied").is_some_and(|stem| known(&format!("{stem}y"))) {
            return true;
        }
        if let Some(stem) = token.strip_suffix("ed") {
            return known(stem)
                || known(&format!("{stem}e"))
                || (doubled_consonant(stem) && known(&stem[..stem.len() - 1]));
        }
    }
    false
}

/// A letter outside the ASCII Latin range (CJK, Cyrillic, accented Latin).
fn has_non_latin_letter(text: &str) -> bool {
    re!(r"\p{L}").find_iter(text).any(|m| {
        let lower = m.expect("regex run").as_str().to_lowercase();
        !("a" <= lower.as_str() && lower.as_str() <= "z")
    })
}

fn name_shaped(token: &str) -> bool {
    hit(re!(r"\A[A-Z](?:[a-z]+|\.)(?:[-'][A-Z]?[a-z]+)*\z"), token)
}

/// Validate the shape of a typed PERSON proposal, without guessing its role phrase.
pub fn model_person_name(surface: &str) -> bool {
    let tokens = split_ws(surface);
    !surface.contains(['\n', '\r', '\x0c'])
        && (2..=4).contains(&tokens.len())
        && !is_stopword_name(surface)
        && tokens.iter().all(|t| name_shaped(t))
}

/// Port of korean.py `has_korean_person_context`, which this module calls:
/// nearby Korean syntax identifies the span as a person.
fn has_korean_person_context(doc: &Doc, start: usize, end: usize) -> bool {
    let page = |s: &'_ str| s.rsplit('\x0c').next().unwrap_or("").to_owned();
    let before = page(doc.slice(start.saturating_sub(24), start));
    let after = doc.slice(end, end + 16).split('\x0c').next().unwrap_or("");
    if hit(re!(r"(?:^|\n)[ \t]*\d{1,3}[ \t]*\r?\n[ \t]*$"), &before)
        && hit(re!(r"\A[ \t]*(?:\r?\n|$)"), after)
        && !doc.slice(start, end).contains(['\r', '\n', '\x0c'])
    {
        let above = page(doc.slice(start.saturating_sub(4000), start));
        let table = re!(r"\r?\n[ \t]*\r?\n")
            .find_iter(&above)
            .last()
            .map_or(above.as_str(), |m| &above[m.expect("regex run").end()..]);
        if hit(re!(r"(?:^|\n)[ \t]*(?:성\s*명|의원명|위원명)[ \t]*(?:\r?\n|$)"), table) {
            return true;
        }
    }
    hit(
        re!(concat!(
            r"(?:수상후보자|후보자|성\s*명|이\s*름|성함|신청인|신청자|민원인|청구인|",
            r"기안자|결재자|검토자|보고자|보호자|대리인|참석자|",
            r"당사자|원고|피고|고소인|수신자|발신자|수신인|",
            r"피의자|피해자|용의자|목격자|참고인|증인|",
            r"신고자|신고인|추천인|환자|",
            r"대표자|담당자|작성자|",
            r"계약자|임차인|임대인|보증인|피보험자|가입자|근로자|사원|",
            r"예금주|수령인|수취인|입금자|송금인|",
            r"아내|남편|딸|아들|배우자|부친|모친|자녀)\s*[:：]?\s*$"
        )),
        &before,
    ) || hit(
        re!(r"\A\s*(?:교수님|교수|여사|사모님|변호사|회장|대표|이사장|판사|목사|박사|씨)\b"),
        after,
    )
}

/// Keep dictionary names with person-role, action or signature evidence.
pub fn person_name_in_context(doc: &Doc, start: usize, end: usize) -> bool {
    let surface = doc.slice(start, end);
    let tokens = split_ws(surface);
    if hit(re!(r"\A[가-힣]{3,4}\z"), &tokens.concat()) {
        if has_korean_person_context(doc, start, end) {
            return true;
        }
    } else if !(2..=4).contains(&tokens.len())
        || is_stopword_name(surface)
        || !tokens.iter().all(|t| name_shaped(t))
    {
        return false;
    }
    let before = doc.slice(start.saturating_sub(120), start).rsplit('\x0c').next().unwrap_or("");
    if hit(
        re!(i concat!(
            r"(?:\b(?:name|contact|reviewer|counsel|attorney|representative|signatory|witness|signed)",
            r"|성명|담당자|서명)\s*:\s*[A-Za-z가-힣.,; \t]*$|\b(?:Mr|Mrs|Ms|Dr)\.\s*$"
        )),
        before,
    ) || hit(
        re!(i concat!(
            r"\b(?:counsel|witness|reviewer|adviser|agent|representative|signatory|signed|reviewed|",
            r"certification|acknowledgement|notice|copy|copies|appoints|retains|designates)(?:\s+(?:by|to|for))?\s*[:：]?\s*$",
            r"|\b(?:forwarded|delivered|sent)\s+(?:[^.;:\n]{0,60}\s+)?to\s*$",
            r"|(?:수권\s*대리인|입회인|검토인|확인\s*담당자|증인)\s*[:：]\s*$"
        )),
        before,
    ) {
        return true;
    }
    let after = doc.slice(end, end + 120).split('\x0c').next().unwrap_or("");
    if hit(
        re!(r"\A(?:에게|은|는|이|가|의)[ \t]+(?:전달|교부|서명|검토|입회|확인|증명|작성|보관|인도)"),
        after,
    ) || hit(
        re!(i r"\A\s+(?:signed|reviewed|represents|witnessed|records|certifies|approved|confirms|maintains)\b"),
        after,
    ) {
        return true;
    }
    let last_line = before.rsplit('\n').next().unwrap_or("");
    if hit(re!(r"\s[—–-]\s*$"), before)
        && trailing_org_name(last_line.trim_end_matches([' ', '\t', '—', '–', '-']))
    {
        return true;
    }
    (start == 0 || doc.at(start - 1) == '\n')
        && hit(re!(r"\A[ \t]*\n"), after)
        && trailing_org_name(after.trim_start_matches(is_space).split('\n').next().unwrap_or(""))
}

/// True when `text` looks like a real name/org rather than a common-word
/// defined term or heading. Recall-leaning: any distinctive token keeps it.
pub fn looks_distinctive(text: &str) -> bool {
    let stripped = rstrip(text.trim_start_matches(is_space));
    if stripped.is_empty() {
        return false;
    }
    // Non-Latin scripts cannot be judged against the English dictionary.
    if has_non_latin_letter(stripped) {
        return true;
    }
    // Dotted legal forms ("N.V.", "L.L.C.") split into one-letter tokens below.
    let dotted = re!(r"\b[A-Za-z](?:\.[A-Za-z])+\.?").find_iter(stripped).any(|m| {
        let form = m.expect("regex run").as_str().to_lowercase().replace('.', "");
        _ORG_SUFFIX_WORDS.contains(&form.as_str())
    });
    dotted
        || stripped
            .to_lowercase()
            .split(|c: char| !c.is_ascii_lowercase())
            // Short connectors ("of", "to") are not in the base dictionary.
            .filter(|t| t.len() >= 3)
            .any(|t| {
                _GIVEN_NAMES.contains(&t)
                    || _ORG_SUFFIX_WORDS.contains(&t)
                    || (!is_common(t) && !DOC_ACRONYMS.contains(&t.to_uppercase().as_str()))
            })
}
