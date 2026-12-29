//! Context-aware DATE classification: personal vs operative.
//! Port of src/redactor/detection/dates.py; the split policy is documented there.

use crate::categories::Category;
use crate::pytext::{clen, hit, re, split_ws, Doc};
use fancy_regex::Regex;

const WINDOW: usize = 40;

/// Leading Latin word boundary so "term" does not fire inside "determine".
/// Prefix stems may continue with letters ("maturity", "expires").
fn operative_stem_re() -> &'static Regex {
    re!(concat!(
        r"(?<![a-z])(?:terminat[a-z]*|commenc[a-z]*|execut[a-z]*|expir[a-z]*|matur[a-z]*|",
        r"entered into(?![a-z])|close date(?![a-z])|start date(?![a-z])|effective(?![a-z])|",
        r"commences(?![a-z])|end date(?![a-z])|closing(?![a-z])|renewal(?![a-z])|",
        r"expires(?![a-z])|as of(?![a-z])|dated(?![a-z])|term(?![a-z]))"
    ))
}

/// Korean / admin operative cues (substring match).
const KO_OPERATIVE_CUES: &[&str] = &[
    "선고일자", "선고일", "심사일자", "심사일", "처리일자", "처리일",
    "회의일자", "회의일", "시행일자", "시행일", "공포일자", "공포일",
    "배포일자", "배포일", "발령일자", "발령일", "접수일자", "접수일",
    "회신일자", "회신일", "통보일자", "통보일", "처분일자", "처분일",
    "발급일자", "발급일", "유효기간", "평가기간", "계약기간",
    "임대기간", "임대일", "임차기간",
    "감사기간", "출동일자", "종결일자", "작성일자", "발생일시",
    "발생일", "발효일", "효력 발생일", "결재일자", "결재일",
    "회계기간", "회계연도", "기준일",
    "사용기한", "유통기한", "제조일자", "제조일", "제조연월일", "소비기한",
    "유효일자", "유효일", "포장일자", "포장일", "출고일자", "출고일",
    "계약일", "개시일", "종료일", "만료일", "체결일", "제기일", "제소일",
];

/// Deadline language counts only *after* the date, or a DOB near a later
/// "입금" line would be read as operative.
const KO_DEADLINE_SUFFIX_CUES: &[&str] = &["이내", "입금", "지급", "마감", "이체", "송금", "납기"];
const EN_DEADLINE_SUFFIX_STEMS: &[&str] = &["within", "due", "deposit", "payment"];

const PERSONAL_CUES: &[&str] = &["date of birth", "dob", "born on", "birthday", "birth date"];

fn ru_personal_cue_re() -> &'static Regex {
    re!(i r"(?:дата\s+рождени|родил|рожд[её]н|г\.\s*р\.)")
}

fn ru_operative_cue_re() -> &'static Regex {
    re!(i concat!(
        r"(?:растор|вступ|срок|не\s+позднее|до\s+конца|в\s+конце|заключ|действ|",
        r"подписан|начал|оконч|истеч|с\s+даты|от\s+даты|прекращ)"
    ))
}

/// Hangul token boundaries so "생일" does not fire inside "발생일".
fn ko_personal_cue_re() -> &'static Regex {
    re!(concat!(
        r"(?<![가-힣])(?:생년월일|출생일|출생연월일|탄생일|생일|출생|탄생|",
        r"태어난|태어났|태어나신|태어나|년생)(?![가-힣])"
    ))
}

fn last_start(re: &Regex, s: &str) -> Option<usize> {
    re.find_iter(s).last().map(|m| clen(&s[..m.expect("regex run").start()]))
}

/// `str.rfind(cue)` as a character offset.
fn rfind(s: &str, cue: &str) -> Option<usize> {
    s.rfind(cue).map(|b| clen(&s[..b]))
}

/// DATE (personal) or DATE_OPERATIVE for a date span at `[start, end)`.
pub fn classify_date(doc: &Doc, start: usize, end: usize) -> Category {
    let lo = start.saturating_sub(WINDOW);
    let hi = (end + WINDOW).min(doc.len());
    // The closest preceding cue wins, so a DOB line above an admin date does
    // not steal the lower date. On a tie the first cue considered stays.
    let prefix = doc.slice(lo, start);
    let prefix_lower = prefix.to_lowercase();
    let mut nearest: Option<(usize, Category)> = None;
    let mut consider = |pos: Option<usize>, category: Category| {
        if let Some(pos) = pos {
            if nearest.map_or(true, |(best, _)| pos > best) {
                nearest = Some((pos, category));
            }
        }
    };
    for cue in PERSONAL_CUES {
        consider(rfind(&prefix_lower, cue), Category::Date);
    }
    consider(last_start(ko_personal_cue_re(), prefix), Category::Date);
    consider(last_start(ru_personal_cue_re(), prefix), Category::Date);
    consider(last_start(ru_operative_cue_re(), prefix), Category::DateOperative);
    consider(last_start(operative_stem_re(), &prefix_lower), Category::DateOperative);
    for cue in KO_OPERATIVE_CUES {
        consider(rfind(prefix, cue), Category::DateOperative);
    }
    if let Some((_, category)) = nearest {
        return category;
    }

    let suffix = doc.slice(end, hi);
    let suffix_lower = suffix.to_lowercase();
    let ctx = doc.slice(lo, hi);
    if KO_DEADLINE_SUFFIX_CUES.iter().any(|cue| suffix.contains(cue))
        || EN_DEADLINE_SUFFIX_STEMS.iter().any(|stem| suffix_lower.contains(stem))
        || hit(operative_stem_re(), &ctx.to_lowercase())
        || KO_OPERATIVE_CUES.iter().any(|cue| ctx.contains(cue))
        // A bare "Date:" label; "Date of Birth:" does not match.
        || hit(re!(i r"\bdate\s*:"), ctx)
    {
        return Category::DateOperative;
    }

    // Unlabeled ISO / slash forms are almost always document dates.
    let surface = split_ws(doc.slice(start, end)).join(" ");
    if hit(re!(r"\A(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})\z"), &surface) {
        return Category::DateOperative;
    }
    Category::Date
}

/// True when a DOB-style cue appears near the date.
pub fn has_personal_date_cue(doc: &Doc, start: usize) -> bool {
    let window = doc.slice(start.saturating_sub(WINDOW), start + WINDOW);
    let prefix = doc.slice(start.saturating_sub(WINDOW), start);
    let window_lower = window.to_lowercase();
    PERSONAL_CUES.iter().any(|cue| window_lower.contains(cue))
        // The prefix is checked on its own: cut at the date, a cue can end
        // where the whole window would continue it with another syllable.
        || hit(ko_personal_cue_re(), prefix)
        || hit(ko_personal_cue_re(), window)
}
