//! Deterministic regex recognizers over the canonical document string.
//! Port of src/redactor/detection/patterns.py; the rule list and the word
//! sets are generated into rules_table.rs.

use crate::categories::Category;
use crate::checksums;
use crate::dates::classify_date;
use crate::precision::{looks_distinctive, person_name_in_context};
use crate::pytext::{
    clen, compile, compile_plain, hit, is_space, plain_words, re, rstrip, split_ws, strip_set, Doc,
};
use crate::rules_table::*;
use crate::spans::TextSpan;
use fancy_regex::Regex;
use std::sync::OnceLock;

type Span = (usize, usize);

#[derive(Debug)]
pub struct Rule {
    pub id: &'static str,
    pub pattern: &'static str,
    pub category: Category,
    pub group: usize,
    pub ignore_case: bool,
    pub multiline: bool,
    pub confidence: f64,
    pub validator: Validator,
}

/// Named as the generator emits them.
#[allow(non_camel_case_types)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Validator {
    None,
    aba_ok,
    account_digits_ok,
    btc_ok,
    dotted_dmy_ok,
    iban_ok,
    intl_phone_ok,
    ipv4_ok,
    ipv6_plausible,
    itin_ok,
    ko_cell_ok,
    ko_comma_name_ok,
    ko_labeled_comma_ok,
    ko_labeled_inline_ok,
    korean_given_name_ok,
    kr_resident_or_foreigner_plausible,
    labeled_person_ok,
    luhn_ok,
    org_weak_suffix_ok,
    phone_digit_count_ok,
    ssn_ok,
    year_range_ok,
}

impl Validator {
    pub fn accepts(self, s: &str) -> bool {
        use Validator as V;
        match self {
            V::None => true,
            V::aba_ok => checksums::aba_ok(&ascii_digits(s)),
            V::account_digits_ok => {
                (6..=20).contains(&s.chars().filter(|&c| digit_value(c).is_some()).count())
            }
            V::btc_ok => checksums::btc_ok(s),
            V::dotted_dmy_ok => {
                let s = ascii_digits(s);
                let mut parts = s.split('.').map(|p| p.parse::<u32>().unwrap_or(u32::MAX));
                parts.next().is_some_and(|d| d <= 31) && parts.next().is_some_and(|m| m <= 12)
            }
            V::iban_ok => checksums::iban_ok(s),
            V::intl_phone_ok => checksums::intl_phone_ok(&masked_digits(s)),
            V::ipv4_ok => checksums::ipv4_ok(&ascii_digits(s)),
            V::ipv6_plausible => checksums::ipv6_plausible(s),
            V::itin_ok => checksums::itin_ok(&ascii_digits(s)),
            V::ko_comma_name_ok | V::ko_labeled_comma_ok => {
                split_ws(s).last().is_some_and(|w| korean_given_word(w))
            }
            V::ko_labeled_inline_ok | V::ko_cell_ok => {
                split_ws(s).first().is_some_and(|w| korean_given_word(w))
            }
            V::korean_given_name_ok => korean_given_name_ok(s),
            V::kr_resident_or_foreigner_plausible => {
                checksums::korean_resident_or_foreigner_plausible(&ascii_digits(s))
            }
            V::labeled_person_ok => looks_distinctive(s) && !is_stopword_name(s),
            V::luhn_ok => checksums::luhn_ok(&ascii_digits(s)),
            V::org_weak_suffix_ok => {
                let tokens = split_ws(s);
                !is_stopword_name(&tokens[..tokens.len() - 1].join(" "))
                    && !s.contains(|c: char| c.is_ascii_digit())
            }
            V::phone_digit_count_ok => checksums::phone_digit_count_ok(&masked_digits(s)),
            V::ssn_ok => checksums::ssn_ok(&masked_digits(s)),
            V::year_range_ok => {
                let s = ascii_digits(s);
                let years: Vec<u32> = re!(r"\d{4}")
                    .find_iter(&s)
                    .map(|m| m.expect("regex run").as_str().parse().expect("four digits"))
                    .collect();
                years.len() == 2 && years.iter().all(|y| (1800..=2200).contains(y))
            }
        }
    }
}

/// `int(c)` for any Unicode decimal digit. Digit sets are runs of ten.
fn digit_value(c: char) -> Option<u32> {
    if c.is_ascii() {
        return c.to_digit(10);
    }
    let is_digit = |cp: u32| {
        char::from_u32(cp).is_some_and(|c| hit(re!(r"\d"), c.encode_utf8(&mut [0; 4])))
    };
    let cp = c as u32;
    is_digit(cp).then(|| (1..).take_while(|n| is_digit(cp - n)).count() as u32 % 10)
}

/// Full-width and other Unicode digits as ASCII: Python's `\d` and `int()`
/// read them, the checksum functions only see ASCII.
fn ascii_digits(s: &str) -> String {
    s.chars()
        .map(|c| digit_value(c).map_or(c, |d| char::from_digit(d, 10).expect("one digit")))
        .collect()
}

/// Same, for the checks that compare digits as text: there a non-ASCII digit
/// counts as a digit but equals no ASCII one and sorts after "9".
fn masked_digits(s: &str) -> String {
    s.chars()
        .map(|c| if !c.is_ascii() && digit_value(c).is_some() { '9' } else { c })
        .collect()
}

fn ko_syllable(s: &str) -> bool {
    hit(
        re!(concat!(
            r"\A(?:kk|tt|pp|ss|jj|ch|[bdghjkmnprstwy])?",
            r"(?:yae|yeo|wae|ae|ya|eo|ye|wa|oe|yo|wo|we|wi|yu|eu|ui|oo|ee|ou|a|e|i|o|u)",
            r"(?:ng|n|k|l|m|p|t)?\z"
        )),
        s,
    )
}

/// The hyphenated token reads as two romanized Korean syllables.
fn korean_given_name_ok(s: &str) -> bool {
    split_ws(s).into_iter().find(|t| t.contains('-')).is_some_and(|given| {
        let given = given.to_lowercase();
        let (first, second) = given.split_once('-').expect("hyphenated");
        !_EN_HYPHEN_PREFIXES.contains(&first) && ko_syllable(first) && ko_syllable(second)
    })
}

/// "Minsoo", "Youngjae", "Ji-woo": a given name of two romanized syllables.
fn korean_two_syllables(word: &str) -> bool {
    if word.matches('-').count() == 1 {
        return korean_given_name_ok(word);
    }
    hit(
        re!(concat!(
            r"\A(?:(?:kk|tt|pp|ss|jj|ch|[bdghjkmnprstwy])?",
            r"(?:yae|yeo|wae|ae|ya|eo|ye|wa|oe|yo|wo|we|wi|yu|eu|ui|oo|ee|ou|a|e|i|o|u)",
            r"(?:ng|n|k|l|m|p|t)?){2}\z"
        )),
        &word.to_lowercase(),
    )
}

fn korean_given_word(word: &str) -> bool {
    korean_two_syllables(word) && !_KO_PLACE_WORDS.contains(&word.to_lowercase().as_str())
}

fn name_candidate_re() -> &'static Regex {
    re!(concat!(
        r"\b[A-Z][a-z]+(?:-[A-Z][a-z]+)?(?:[ \t\n](?:[A-Z]\.|[A-Z][a-z]+(?:-[A-Z][a-z]+)?)){1,3}",
        r"(?:,[ \t\n]*(?:M\.D\.|Ph\.D\.|Ed\.D\.|J\.D\.|Esq\.|Jr\.|Sr\.|II|III|IV))?\b"
    ))
}

fn next_field_re() -> &'static Regex {
    re!(i concat!(
        r"(?:^|\n|\t)[ \t]*(?:contact|reviewer|name|title|counsel|signatory|organisation|",
        r"organization|company|origin|destination|phone|telephone|fax|facsimile|e-?mail|",
        r"account[ \t]+number|담당자|성명|서명|주소|법인|소속|",
        r"(?:(?:notice|delivery|records|mailing|registered|billing|shipping)[ \t]+)?address)",
        r"[ \t]*(?::|\|)"
    ))
}

/// Shave whitespace and obvious punctuation off span edges. Parentheses are
/// only shaved when unbalanced: "(503) 555-0147" keeps its leading paren.
fn trim(doc: &Doc, mut start: usize, mut end: usize) -> Span {
    const EDGE: &str = " \t\n\x0c\"',;:";
    while start < end && EDGE.contains(doc.at(start)) {
        start += 1;
    }
    while end > start && EDGE.contains(doc.at(end - 1)) {
        end -= 1;
    }
    while start < end && doc.at(start) == '(' && !doc.slice(start, end).contains(')') {
        start += 1;
    }
    while end > start && doc.at(end - 1) == ')' && !doc.slice(start, end).contains('(') {
        end -= 1;
    }
    (start, end)
}

fn closing(open: char) -> Option<char> {
    match open {
        '(' => Some(')'),
        '[' => Some(']'),
        '{' => Some('}'),
        _ => None,
    }
}

fn opening(close: char) -> Option<char> {
    "([{".chars().find(|&open| closing(open) == Some(close))
}

/// Length of `span` once its last `token` and the space before it are cut.
fn len_before_last(span: &str, token: &str) -> usize {
    clen(rstrip(&span[..span.rfind(token).expect("token of the span")]))
}

/// Drop trailing label tokens that a line-wrapping name match swallowed
/// ("Margaret Ellison\nBy" -> "Margaret Ellison").
pub fn shrink_person(doc: &Doc, mut start: usize, mut end: usize) -> Span {
    while end - start > 2 {
        let (open, close) = (doc.at(start), doc.at(end - 1));
        let piece = doc.slice(start, end);
        if closing(open) != Some(close)
            || piece.matches(open).count() != 1
            || piece.matches(close).count() != 1
        {
            break;
        }
        (start, end) = trim(doc, start + 1, end - 1);
    }
    // An unmatched bracket at either edge is the surrounding punctuation.
    while end.saturating_sub(start) > 1
        && opening(doc.at(end - 1)).is_some_and(|open| !doc.slice(start, end).contains(open))
    {
        end = start + clen(rstrip(doc.slice(start, end - 1)));
    }
    while end.saturating_sub(start) > 1
        && closing(doc.at(start)).is_some_and(|close| !doc.slice(start, end).contains(close))
    {
        (start, end) = trim(doc, start + 1, end);
    }
    if let Some((field, _)) = doc.search(next_field_re(), start.saturating_sub(1), end + 40) {
        if field < end {
            end = start + clen(rstrip(doc.slice(start, field)));
        }
    }
    let title = re!(i r"\A(?:Mr|Mrs|Ms|Dr|Prof)\.[ \t]+")
        .find(doc.slice(start, end))
        .expect("regex run")
        .map(|m| clen(m.as_str()));
    if let Some(title) = title {
        let tokens = split_ws(doc.slice(start + title, end));
        if tokens.len() >= 2 && !token_is_org_suffix(tokens[tokens.len() - 1]) {
            start += title;
        }
    }
    loop {
        let span = doc.slice(start, end);
        let tokens = split_ws(span);
        if tokens.len() <= 1 {
            break;
        }
        let last = tokens[tokens.len() - 1];
        if !_TRAILING_LABELS.contains(&strip_set(&last.to_lowercase(), ".:,")) {
            break;
        }
        end = start + len_before_last(span, last);
    }
    // Signature blocks repeat the leading name after the surname.
    let span = doc.slice(start, end);
    let tokens = split_ws(span);
    if let [first, .., prev, last] = tokens[..] {
        let key = |t: &str| strip_set(&t.to_lowercase(), ".,").to_owned();
        if !hit(re!(r"\A[A-Z]\.?\z"), prev) && key(last) == key(first) {
            end = start + len_before_last(span, last);
        }
    }
    (start, end)
}

/// A line that already holds "Given Surname" is the whole name; the word
/// opening the next line is a new field ("Tessa Quill\nRecords").
fn end_name_at_line(doc: &Doc, start: usize, end: usize) -> Span {
    let span = doc.slice(start, end);
    let head = rstrip(span.split('\n').next().unwrap_or(""));
    let tokens = split_ws(head);
    if head != span
        && tokens.len() >= 2
        && _GIVEN_NAMES.contains(&strip_set(&tokens[0].to_lowercase(), ".,"))
    {
        return (start, start + clen(head));
    }
    (start, end)
}

fn token_is_org_suffix(token: &str) -> bool {
    let key = token.trim_end_matches(['.', ',']).to_lowercase().replace('.', "");
    let key = key.as_str();
    _ORG_SUFFIX_WORDS.contains(&key)
        || _ORG_WEAK_SUFFIX_WORDS.contains(&key)
        || _KO_CORPORATE_FORMS.contains(&key)
}

/// True only when the last line is itself an org-shaped name. A heading blob
/// plus the next sentence must not count: that would manufacture a seed.
pub fn trailing_org_name(value: &str) -> bool {
    let last = value.rsplit('\n').next().unwrap_or("");
    let last = last.trim_matches(is_space).trim_end_matches(',');
    !last.is_empty()
        && !is_det_alias(last)
        && split_ws(&last.replace(',', " ")).last().is_some_and(|t| token_is_org_suffix(t))
        && org_stem_is_distinctive(last)
}

/// Drop a glued determiner+suffix tail ("…THE COMPANY The Company"). The
/// two-token alias itself is left intact so the caller can reject it.
fn strip_trailing_det_alias(doc: &Doc, start: usize, end: usize) -> Span {
    let span = doc.slice(start, end);
    let tokens = split_ws(span);
    if tokens.len() > 2 {
        let tail = span.rfind(tokens[tokens.len() - 2]).expect("token of the span");
        if is_det_alias(&span[tail..]) {
            return (start, start + clen(rstrip(&span[..tail])));
        }
    }
    (start, end)
}

/// Drop leading role-title lines glued onto an organization name, and a
/// heading separated from a trailing org by a blank line. A single wrapped
/// line ("Maritime\nLogistics Corporation") stays intact.
pub fn shrink_org(doc: &Doc, mut start: usize, mut end: usize, trim_template_cell: bool) -> Span {
    // Offset, inside the current span, of a match's start or end.
    let find = |re: &Regex, span: &str| {
        re.find(span)
            .expect("regex run")
            .map(|m| (clen(&span[..m.start()]), clen(&span[..m.end()])))
    };
    if let Some((s, _)) =
        find(re!(i r"\n[ \t]*Ladies and Gentlemen\b"), doc.slice(start, end))
    {
        end = start + s;
        if rstrip(doc.slice(start, end)).is_empty() {
            return (start, start);
        }
    }
    if let Some((_, e)) = find(
        re!(i concat!(
            r"\A(?:general\s+counsel|counsel|attorney|partner|director|president|",
            r"chief\s+(?:executive|financial|operating|legal)\s+officer|",
            r"ceo|cfo|coo|clo|managing\s+director|authorized\s+signatory|",
            r"signatory|secretary|treasurer|manager|member)\s*[\n,;]+\s*"
        )),
        doc.slice(start, end),
    ) {
        start += e;
    }
    // A name that already closed on its legal form ends at that line; a name
    // still open at the break is a wrapped line and stays.
    let span = doc.slice(start, end);
    if let [head, tail] = span.split('\n').collect::<Vec<_>>()[..] {
        if let (Some(h), Some(t)) = (split_ws(head).last(), split_ws(tail).last()) {
            if token_is_org_suffix(h) && !token_is_org_suffix(t) {
                end = start + clen(rstrip(head));
            }
        }
    }
    let span = doc.slice(start, end);
    if let Some((_, e)) = find(
        re!(i concat!(
            r"\A(?:licensor|licensee|lender|borrower|buyer|seller|purchaser|supplier|",
            r"vendor|customer|landlord|tenant|lessor|lessee|guarantor|contractor|",
            r"consultant|employer|claimant|respondent|plaintiff|defendant)[ \t]+(?=[A-Z])"
        )),
        span,
    ) {
        // "Customer Bank Inc." keeps its role word: nothing else names it.
        let rest = doc.slice(start + e, end).replace(',', " ");
        let stem: Vec<_> = split_ws(&rest).into_iter().filter(|t| !token_is_org_suffix(t)).collect();
        if stem.len() >= 2 || stem.first().is_some_and(|t| looks_distinctive(t)) {
            start += e;
        }
    }
    // NER may stop mid-label; inspect the source beyond its proposed endpoint.
    if let Some((field, _)) = doc.search(next_field_re(), start, end + 40) {
        if field < end {
            let before = rstrip(doc.slice(start, field));
            if split_ws(before).last().is_some_and(|t| token_is_org_suffix(t)) {
                end = start + clen(before);
            }
        }
    }
    if trim_template_cell {
        let span = doc.slice(start, end);
        let mut cell = find(re!(r"\t[ \t]*\[[ \t]*[*X]*[ \t]*\]"), span);
        // A wrapped substantive qualifier must not look like an unclosed empty cell.
        if cell.is_none() && !span.contains(']') {
            cell = find(re!(r"\t[ \t]*\[[ \t]*[*X]+[ \t]*(?=\r?\n|$)"), span);
        }
        if let Some((s, _)) = cell {
            let before = rstrip(doc.slice(start, start + s));
            if trailing_org_name(before) {
                end = start + clen(before);
            }
        }
    }
    let span = doc.slice(start, end);
    if let Some(gap) = re!(r"\n[ \t\xa0]*\n+").find_iter(span).last() {
        let last = span[gap.expect("regex run").end()..].trim_matches(is_space);
        if trailing_org_name(last) {
            start += clen(&span[..span.rfind(last).expect("tail of the span")]);
            end = start + clen(last);
        }
    }
    if hit(re!(i r"\b(?:LLC|LLP|LLLP|PLLC|PLC|LP)\.$"), doc.slice(start, end)) {
        end -= 1;
    }
    strip_trailing_det_alias(doc, start, end)
}

/// True when any token (or hyphen-half) of a person candidate is a known
/// non-name word ("Authorized Signatory", "General Counsel").
pub fn is_stopword_name(candidate: &str) -> bool {
    split_ws(candidate)
        .iter()
        .flat_map(|token| token.split('-'))
        .any(|half| _NAME_STOPWORDS.contains(&strip_set(&half.to_lowercase(), ".,'")))
}

/// A bare "determiner + org-suffix" span ("The Company") is a defined-term
/// alias, not an org. "The Boeing Company" is kept.
fn is_det_alias(span: &str) -> bool {
    let tokens = split_ws(span);
    tokens.len() == 2 && _ORG_DET_ALIAS.contains(&strip_set(&tokens[0].to_lowercase(), ".,'"))
}

/// Keep suffix-shaped spans that look like firm names. A tested heuristic,
/// not a definition: see the counterexamples in patterns.py.
fn org_stem_is_distinctive(text: &str) -> bool {
    let text = text.replace(',', " ");
    let mut tokens = split_ws(&text);
    let mut had_suffix = false;
    if let Some(last) = tokens.last() {
        let key = last.trim_end_matches('.').to_lowercase().replace('.', "");
        had_suffix = _ORG_SUFFIX_WORDS.contains(&key.as_str())
            || _KO_CORPORATE_FORMS.contains(&key.as_str());
    }
    if had_suffix {
        tokens.pop();
    }
    let words: Vec<String> =
        tokens.iter().map(|t| strip_set(&t.to_lowercase(), ".,").to_owned()).collect();
    let Some((tail, heads)) = words.split_last() else {
        return false;
    };
    if _US_STATE_NAMES.contains(&words.join(" ").as_str()) {
        return false;
    }
    // Hyphenated brands ("Coca-Cola") and ampersand initials ("P&G", "AT&T").
    if looks_distinctive(&tokens.join(" "))
        || tokens.iter().any(|t| t.contains('-') && clen(t) > 3)
        || tokens.iter().any(|t| hit(re!(r"\A[A-Z]{1,3}&[A-Z]{1,3}\z"), t))
    {
        return true;
    }
    let connector = |w: &str| _ORG_DET_ALIAS.contains(&w) || ["of", "and", "&"].contains(&w);
    let class_word = |w: &str| _ORG_CLASS_STEMS.contains(&w);
    // Three+ stem tokens is a proper name even when every word is dictionary
    // English; bare connectors do not count.
    let content: Vec<&str> = words.iter().map(String::as_str).filter(|w| !connector(w)).collect();
    if content.len() >= 3
        || (had_suffix && content.len() >= 2 && !content.iter().any(|w| class_word(w)))
    {
        return true;
    }
    // "ING BANK N.V." is an institution name; "Issuing Bank, N.A." is not.
    _INSTITUTION_STEM_TAILS.contains(&tail.as_str())
        && heads.iter().any(|w| !connector(w) && !class_word(w))
}

/// Given names that are also everyday words count only with person evidence.
fn context_person_name(doc: &Doc, start: usize, end: usize) -> Option<Span> {
    let line = doc.slice(start, end).split('\n').next().unwrap_or("");
    let mut tokens = split_ws(line);
    if tokens.first().is_some_and(|t| _ROLE_LEAD_WORDS.contains(&t.to_lowercase().as_str())) {
        tokens.remove(0);
    }
    let [first, last] = tokens[..] else {
        return None;
    };
    if tokens.iter().any(|t| _NAME_STOPWORDS.contains(&strip_set(&t.to_lowercase(), ".,;")))
        || !_CONTEXT_GIVEN_NAMES.contains(&first.to_lowercase().as_str())
    {
        return None;
    }
    let at = |token: &str| clen(&line[..token.as_ptr() as usize - line.as_ptr() as usize]);
    let span = (start + at(first), start + at(last) + clen(last));
    person_name_in_context(doc, span.0, span.1).then_some(span)
}

/// "Mason Street Office", "Rose Garden Hotel": a street or building word
/// makes a name-shaped phrase a place.
fn names_a_place(surface: &str) -> bool {
    let place = re!(concat!(
        r"\A(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Way|",
        r"Court|Ct|Place|Pl|Terrace|Terr|Circle|Cir|Square|Sq|Parkway|Pkwy|",
        r"Highway|Hwy|Trail|Trl|Plaza|Row|Crescent|Circuit|Close|Mews|",
        r"Office|Hotel|Building|Tower|Center|Centre|Hall)\z"
    ));
    split_ws(surface).iter().skip(1).any(|t| hit(place, strip_set(t, ".,")))
}

/// Free-text person names: name-shaped + (gazetteer hit or context cue).
fn heuristic_person_names(doc: &Doc) -> Vec<TextSpan> {
    static CUE: OnceLock<Regex> = OnceLock::new();
    let cue_re = CUE.get_or_init(|| {
        compile(&format!("(?:^|[^a-z])(?:{})[^a-z]*$", _NAME_CUES.join("|")), false, false)
    });
    let mut out = Vec::new();
    let mut push = |(start, end): Span, confidence: f64| {
        out.push(text_span(doc, start, end, Category::Person, confidence, None));
    };
    for (m_start, m_end) in doc.find_all(name_candidate_re(), 0) {
        let (start, end) = shrink_person(doc, m_start, m_end);
        let (start, end) = end_name_at_line(doc, start, end);
        if let Some(bounds) = context_person_name(doc, start, end) {
            push(bounds, 0.6);
            continue;
        }
        let cand = doc.slice(start, end);
        let tokens = split_ws(cand);
        if tokens.len() < 2 {
            continue;
        }
        let low: Vec<String> = tokens
            .iter()
            .map(|t| t.to_lowercase().trim_matches('.').replace('-', ""))
            .collect();
        if low.iter().any(|t| {
            _ORG_SUFFIX_WORDS.contains(&t.as_str()) || _NAME_STOPWORDS.contains(&t.as_str())
        }) {
            continue;
        }
        // Hyphenated double surnames: check each half against stopwords too.
        if tokens
            .iter()
            .flat_map(|t| t.split('-'))
            .any(|half| _NAME_STOPWORDS.contains(&half.to_lowercase().as_str()))
        {
            continue;
        }
        let strong = _GIVEN_NAMES.contains(&low[0].as_str());
        let prefix = doc.slice(m_start.saturating_sub(16), m_start).to_lowercase();
        if !(strong || hit(cue_re, &prefix)) || names_a_place(cand) {
            continue;
        }
        // A cue alone does not make dictionary words a name. Short romanized
        // syllables ("Nam Min Woo") are left to the cue.
        if !strong
            && tokens.iter().any(|t| clen(strip_set(t, ".,")) > 4)
            && !looks_distinctive(cand)
        {
            continue;
        }
        push((start, end), if strong { 0.8 } else { 0.6 });
    }
    out
}

/// True when a parenthesized CJK name sits next to its romanization.
fn cjk_paren_beside_latin(doc: &Doc, start: usize, end: usize) -> bool {
    hit(
        re!(r"[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){0,3}[ \t]*\($"),
        doc.slice(start.saturating_sub(48), start),
    ) || hit(
        re!(r"\A\)[ \t]*[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){0,3}"),
        doc.slice(end, end + 48),
    )
}

fn column_gap_re() -> &'static Regex {
    re!(r"\t+|[ ]{3,}")
}

/// Cells of one line split at column gaps (tabs or 3+ spaces).
fn column_cells(doc: &Doc, start: usize, end: usize) -> Vec<Span> {
    let (mut cells, mut pos) = (Vec::new(), start);
    let mut push = |a: usize, b: usize| {
        if !rstrip(doc.slice(a, b)).is_empty() {
            cells.push((a, b));
        }
    };
    while let Some((gap_start, gap_end)) = doc.search(column_gap_re(), pos, end) {
        push(pos, gap_start);
        pos = gap_end;
    }
    push(pos, end);
    cells
}

/// Runs of 2+ adjacent lines that all split into the same number (2+) of
/// cells: side-by-side columns, as in a notice block with two addresses.
fn column_blocks(doc: &Doc) -> Vec<Vec<Vec<Span>>> {
    let (mut blocks, mut rows) = (Vec::new(), Vec::<Vec<Span>>::new());
    let mut start = 0;
    for line in doc.text.split('\n') {
        let end = start + clen(line);
        let cells = column_cells(doc, start, end);
        start = end + 1;
        if rows.last().is_some_and(|row| row.len() != cells.len()) {
            blocks.push(std::mem::take(&mut rows));
        }
        if cells.len() >= 2 {
            rows.push(cells);
        }
    }
    blocks.push(rows);
    blocks.retain(|rows| rows.len() >= 2);
    blocks
}

/// Read each column of a side-by-side block on its own, so an address is not
/// stitched from the line beside it. An address found in a column is reported
/// one piece per line.
fn columnar_addresses(doc: &Doc, mut spans: Vec<TextSpan>) -> Vec<TextSpan> {
    let blocks = column_blocks(doc);
    let mut found = Vec::new();
    for rows in &blocks {
        for col in 0..rows[0].len() {
            let (mut text, mut index) = (String::new(), Vec::new());
            for &(a, b) in rows.iter().map(|row| &row[col]) {
                if !text.is_empty() {
                    text.push('\n');
                    index.push(a); // never read: spans are trimmed to a line
                }
                text.push_str(doc.slice(a, b));
                index.extend(a..b);
            }
            let column = Doc::new(&text);
            for (rule, pattern) in RULES.iter().zip(compiled(&text)) {
                if !rule.id.starts_with("identifiers.address") {
                    continue;
                }
                for (start, end) in column.find_all(pattern, rule.group) {
                    let (start, end) = trim(&column, start, end);
                    if start >= end || !rule.validator.accepts(column.slice(start, end)) {
                        continue;
                    }
                    let mut pos = start;
                    for line in column.slice(start, end).split('\n') {
                        let (a, b) = trim(&column, pos, pos + clen(line));
                        pos += clen(line) + 1;
                        if a < b {
                            let (a, b) = (index[a], index[b - 1] + 1);
                            found.push(text_span(doc, a, b, Category::Address, rule.confidence, None));
                        }
                    }
                }
            }
        }
    }
    if found.is_empty() {
        return spans;
    }
    let crosses_columns = |s: &TextSpan| {
        blocks.iter().any(|rows| {
            let (first, last) = (&rows[0], &rows[rows.len() - 1]);
            s.start < last[last.len() - 1].1 && first[0].0 < s.end
        }) && (hit(column_gap_re(), &s.text) || s.text.contains('\n'))
    };
    spans.retain(|s| s.category != Category::Address || !crosses_columns(s));
    let seen: Vec<Span> = spans
        .iter()
        .filter(|s| s.category == Category::Address)
        .map(|s| (s.start, s.end))
        .collect();
    spans.extend(found.into_iter().filter(|s| !seen.contains(&(s.start, s.end))));
    spans
}

fn text_span(
    doc: &Doc,
    start: usize,
    end: usize,
    category: Category,
    confidence: f64,
    rule_id: Option<&str>,
) -> TextSpan {
    TextSpan {
        start,
        end,
        text: doc.slice(start, end).to_owned(),
        category,
        confidence,
        rule_id: rule_id.map(str::to_owned),
    }
}

/// The compiled pattern of every rule, in `RULES` order, for this text.
fn compiled(text: &str) -> &'static [Regex] {
    static PLAIN: OnceLock<Vec<Regex>> = OnceLock::new();
    static EXACT: OnceLock<Vec<Regex>> = OnceLock::new();
    let (cell, build): (_, fn(&str, bool, bool) -> Regex) =
        if plain_words(text) { (&PLAIN, compile_plain) } else { (&EXACT, compile) };
    cell.get_or_init(|| {
        RULES.iter().map(|r| build(r.pattern, r.ignore_case, r.multiline)).collect()
    })
}

pub struct PatternDetector;

impl PatternDetector {
    /// Spans in rule order; offsets count characters of `text`.
    pub fn detect(&self, text: &str) -> Vec<TextSpan> {
        let doc = &Doc::new(text);
        let mut out = Vec::new();
        for (rule, pattern) in RULES.iter().zip(compiled(text)) {
            for (start, end) in doc.find_all(pattern, rule.group) {
                let (start, end) = trim(doc, start, end);
                let (start, end) = match rule.category {
                    Category::Person => shrink_person(doc, start, end),
                    Category::Org => shrink_org(doc, start, end, true),
                    _ => (start, end),
                };
                let surface = doc.slice(start, end);
                if start >= end || surface.contains('\x0c') {
                    continue;
                }
                let dropped = match rule.category {
                    Category::Person => {
                        (rule.id == "entities.cjk-name" && !cjk_paren_beside_latin(doc, start, end))
                            || is_stopword_name(surface)
                            || names_a_place(surface)
                    }
                    Category::Org => {
                        is_det_alias(surface)
                            || (rule.id == "entities.org-suffix"
                                && !org_stem_is_distinctive(surface))
                    }
                    _ => false,
                };
                if dropped || !rule.validator.accepts(surface) {
                    continue;
                }
                let category = match rule.category {
                    Category::Date => classify_date(doc, start, end),
                    category => category,
                };
                out.push(text_span(doc, start, end, category, rule.confidence, Some(rule.id)));
            }
        }
        let mut out = columnar_addresses(doc, out);
        out.extend(heuristic_person_names(doc));
        // A business function plus a unit word is a recipient desk, not a
        // person ("Legal Department", "Logistics Desk").
        let unit_recipient = re!(i concat!(
            r"\A(?:legal|finance|human\s+resources|hr|claims|procurement|purchasing|logistics|",
            r"shipping|accounts|billing|payroll|compliance|sales|support|operations|",
            r"customer\s+service)\s+(?:department|dept\.?|desk|division|team|office)",
            r"(?:[ \t]*\n[ \t]*\S+)?\z"
        ));
        out.retain(|s| s.category != Category::Person || !hit(unit_recipient, &s.text));
        out
    }
}
