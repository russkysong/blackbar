//! Checksum and validity tests for identifier recognizers.
//! Port of src/redactor/detection/checksums.py (Presidio-derived, MIT).

/// Keep only Unicode digits (Python `str.isdigit()` is close enough for the
/// ASCII digit runs these validators see; Hangul/roman digits do not appear).
fn digits(s: &str) -> String {
    s.chars().filter(|c| c.is_ascii_digit()).collect()
}

fn strip_non_alnum(s: &str) -> String {
    s.chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .collect()
}

/// IBAN length per ISO 13616 country code (the common set; unknown codes fail).
fn iban_length(cc: &str) -> Option<usize> {
    let t: &[(&str, usize)] = &[
        ("AD", 24), ("AE", 23), ("AL", 28), ("AT", 20), ("AZ", 28), ("BA", 20), ("BE", 16),
        ("BG", 22), ("BH", 22), ("BR", 29), ("CH", 21), ("CR", 22), ("CY", 28), ("CZ", 24),
        ("DE", 22), ("DK", 18), ("DO", 28), ("EE", 20), ("ES", 24), ("FI", 18), ("FO", 18),
        ("FR", 27), ("GB", 22), ("GE", 22), ("GI", 23), ("GL", 18), ("GR", 27), ("GT", 28),
        ("HR", 21), ("HU", 28), ("IE", 22), ("IL", 23), ("IS", 26), ("IT", 27), ("JO", 30),
        ("KW", 30), ("KZ", 20), ("LB", 28), ("LI", 21), ("LT", 20), ("LU", 20), ("LV", 21),
        ("MC", 27), ("MD", 24), ("ME", 22), ("MK", 19), ("MR", 27), ("MT", 31), ("MU", 30),
        ("NL", 18), ("NO", 15), ("PK", 24), ("PL", 28), ("PS", 29), ("PT", 25), ("QA", 29),
        ("RO", 24), ("RS", 22), ("SA", 24), ("SE", 24), ("SI", 19), ("SK", 24), ("SM", 27),
        ("TN", 24), ("TR", 26), ("UA", 29), ("VG", 24), ("XK", 20),
    ];
    t.iter().find(|(c, _)| *c == cc).map(|(_, l)| *l)
}

const BASE58_ALPHABET: &str = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";

/// Luhn mod-10 over the digits; 13-19 digits (payment card lengths).
pub fn luhn_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() < 13 || d.len() > 19 {
        return false;
    }
    let mut total: u32 = 0;
    for (i, ch) in d.chars().rev().enumerate() {
        let mut n = (ch as u8 - b'0') as u32;
        if i % 2 == 1 {
            n *= 2;
            if n > 9 {
                n -= 9;
            }
        }
        total += n;
    }
    total % 10 == 0
}

/// ISO 13616: country length table + mod-97 == 1 after rearrangement.
pub fn iban_ok(s: &str) -> bool {
    let v: String = strip_non_alnum(s).chars().map(|c| c.to_ascii_uppercase()).collect();
    let b: Vec<char> = v.chars().collect();
    if b.len() < 15 || !b[..2].iter().all(|c| c.is_alphabetic()) || !b[2..4].iter().all(|c| c.is_ascii_digit()) {
        return false;
    }
    let cc: String = b[..2].iter().collect();
    let expected = match iban_length(&cc) {
        Some(e) => e,
        None => return false,
    };
    if b.len() != expected {
        return false;
    }
    // Rearranged: v[4:] + v[:4]; each char's base-36 value written in decimal
    // (a letter takes two digits); mod 97.
    let mut mod97: u64 = 0;
    for c in b[4..].iter().chain(b[..4].iter()) {
        let val = c.to_digit(36).unwrap() as u64;
        mod97 = (mod97 * if val < 10 { 10 } else { 100 } + val) % 97;
    }
    mod97 == 1
}

/// ABA routing number: 9 digits, 3-7-1 weighted checksum mod 10 == 0.
pub fn aba_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 9 || d == *"000000000" {
        return false;
    }
    let weights = [3, 7, 1, 3, 7, 1, 3, 7, 1];
    let sum: u32 = d
        .chars()
        .enumerate()
        .map(|(i, c)| weights[i] * (c as u8 - b'0') as u32)
        .sum();
    sum % 10 == 0
}

/// SSA validity rules: area not 000/666/9xx, group not 00, serial not 0000.
pub fn ssn_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 9 || d.chars().collect::<std::collections::HashSet<_>>().len() == 1 {
        return false;
    }
    let area = &d[..3];
    let group = &d[3..5];
    if area == "000" || area == "666" || area >= "900" {
        return false;
    }
    group != "00" && &d[5..] != "0000"
}

/// ITIN: area 9xx with IRS-assigned group ranges 70-88, 90-92, 94-99.
pub fn itin_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 9 || !d.starts_with('9') {
        return false;
    }
    let group: u32 = d[3..5].parse().unwrap_or(0);
    if !(70..=88).contains(&group) && !(90..=92).contains(&group) && !(94..=99).contains(&group) {
        return false;
    }
    &d[5..] != "0000"
}

const KR_RRN_FRN_WEIGHTS: [u32; 12] = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5];

static KR_DRIVER_REGION_CODES: &[&str] = &[
    "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23", "24", "25",
    "26", "28",
];

fn korean_rn_digit_sum(d: &str) -> u32 {
    d.chars()
        .take(12)
        .zip(KR_RRN_FRN_WEIGHTS.iter())
        .map(|(c, w)| (c as u8 - b'0') as u32 * w)
        .sum()
}

fn is_valid_civil_date(year: i64, month: u32, day: u32) -> bool {
    if month < 1 || month > 12 || day < 1 {
        return false;
    }
    let leap = (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
    let mdays = [31, if leap { 29 } else { 28 }, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    day <= mdays[(month - 1) as usize]
}

/// Days since Unix epoch for a civil date (Howard Hinnant's algorithm).
fn civil_to_days(y: i64, m: u32, d: u32) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let doy = (153 * (if m > 2 { m as i64 - 3 } else { m as i64 + 9 }) + 2) / 5 + d as i64 - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn days_to_civil(z: i64) -> (i64, u32, u32) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if m <= 2 { y + 1 } else { y }, m, d)
}

fn today_plus_year() -> i64 {
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    secs / 86400 + 366
}

/// True when YYMMDD + gender digit encode a real calendar date.
pub fn korean_rrn_birth_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 13 || !"12345678".contains(d.chars().nth(6).unwrap()) {
        return false;
    }
    let yy: i64 = d[..2].parse().unwrap();
    let mm: u32 = d[2..4].parse().unwrap();
    let dd: u32 = d[4..6].parse().unwrap();
    let gender = d.chars().nth(6).unwrap();
    let century = if "1256".contains(gender) { 1900 } else { 2000 };
    let year = century + yy;
    if !is_valid_civil_date(year, mm, dd) {
        return false;
    }
    let birth = civil_to_days(year, mm, dd);
    birth >= civil_to_days(1900, 1, 1) && birth <= today_plus_year()
}

/// Checksum for Korean RRN (성별코드 1–4). Presidio KrRrnRecognizer (MIT).
pub fn korean_resident_id_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 13 || !"1234".contains(d.chars().nth(6).unwrap()) {
        return false;
    }
    let expected = (11 - korean_rn_digit_sum(&d) % 11) % 10;
    d.chars().last().unwrap().to_digit(10).unwrap() as u32 == expected
}

/// Checksum for Korean FRN (성별코드 5–8) — ``(13 - sum % 11) % 10``.
pub fn korean_foreigner_id_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 13 || !"5678".contains(d.chars().nth(6).unwrap()) {
        return false;
    }
    let expected = (13 - korean_rn_digit_sum(&d) % 11) % 10;
    d.chars().last().unwrap().to_digit(10).unwrap() as u32 == expected
}

/// Accept checksum-valid IDs, or post-2020 random-serial shapes with a
/// valid birth date (hyphenated 13-digit RRN/FRN form).
pub fn korean_resident_or_foreigner_plausible(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 13 || !"12345678".contains(d.chars().nth(6).unwrap()) {
        return false;
    }
    if "1234".contains(d.chars().nth(6).unwrap()) && korean_resident_id_ok(s) {
        return true;
    }
    if "5678".contains(d.chars().nth(6).unwrap()) && korean_foreigner_id_ok(s) {
        return true;
    }
    korean_rrn_birth_ok(s)
}

/// 12-digit Korean driver license with a known regional code prefix.
pub fn korean_driver_license_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 12 {
        return false;
    }
    KR_DRIVER_REGION_CODES.contains(&&d[..2])
}

/// Korean passport number shape (current or previous format).
pub fn korean_passport_ok(s: &str) -> bool {
    use fancy_regex::Regex;
    static RE: std::sync::OnceLock<Regex> = std::sync::OnceLock::new();
    let re = RE.get_or_init(|| Regex::new(r"^[MmSsRrOoDd](?:\d{3}[A-Za-z]\d{4}|\d{8})$").unwrap());
    re.is_match(s.trim()).unwrap_or(false)
}

/// Checksum for Korean business registration numbers (사업자등록번호).
pub fn korean_business_reg_ok(s: &str) -> bool {
    let d = digits(s);
    if d.len() != 10 || d == *"0000000000" {
        return false;
    }
    let weights = [1, 3, 7, 1, 3, 7, 1, 3, 5];
    let mut total: u32 = d
        .chars()
        .take(9)
        .zip(weights.iter())
        .map(|(c, w)| (c as u8 - b'0') as u32 * w)
        .sum();
    total += ((d.chars().nth(8).unwrap() as u8 - b'0') as u32 * 5) / 10;
    (10 - total % 10) % 10 == (d.chars().nth(9).unwrap() as u8 - b'0') as u32
}

/// Four dot-separated octets, each 0-255, no leading port/extra parts.
pub fn ipv4_ok(s: &str) -> bool {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 4 {
        return false;
    }
    parts.iter().all(|p| {
        !p.is_empty()
            && p.len() <= 3
            && p.chars().all(|c| c.is_ascii_digit())
            && p.parse::<u32>().unwrap_or(u32::MAX) <= 255
    })
}

/// Cheap IPv6 plausibility: ≥2 colons and either a hex letter or '::'.
pub fn ipv6_plausible(s: &str) -> bool {
    if s.matches(':').count() < 2 {
        return false;
    }
    s.contains("::") || s.chars().any(|c| "abcdefABCDEF".contains(c))
}

/// Base58Check: decode and verify the 4-byte double-SHA256 checksum.
pub fn btc_ok(s: &str) -> bool {
    // Big-number accumulate in u128 chunks is messy; use a byte vector as bignum.
    let mut n: Vec<u8> = vec![0];
    for ch in s.chars() {
        let idx = match BASE58_ALPHABET.find(ch) {
            Some(i) => i,
            None => return false,
        };
        // n = n * 58 + idx
        let mut carry = idx as u32;
        for byte in n.iter_mut() {
            let v = (*byte as u32) * 58 + carry;
            *byte = (v & 0xff) as u8;
            carry = v >> 8;
        }
        while carry > 0 {
            n.push((carry & 0xff) as u8);
            carry >>= 8;
        }
    }
    // raw = n.to_bytes(25, "big") — pad/validate to 25 bytes
    if n.len() > 25 {
        return false;
    }
    let mut raw = vec![0u8; 25];
    for (i, b) in n.iter().enumerate() {
        raw[24 - i] = *b; // n is little-endian
    }
    let (payload, checksum) = raw.split_at(21);
    use sha2::{Digest, Sha256};
    let h1 = Sha256::digest(payload);
    let h2 = Sha256::digest(h1);
    h2[..4] == *checksum
}

fn iso_date_fullmatch(s: &str) -> bool {
    use fancy_regex::Regex;
    static RE: std::sync::OnceLock<Regex> = std::sync::OnceLock::new();
    let re = RE.get_or_init(|| Regex::new(r"^\d{4}-\d{2}-\d{2}$").unwrap());
    re.is_match(s.trim()).unwrap_or(false)
}

/// Korean domestic landline/mobile: leading 0, 9–11 digits.
fn kr_domestic_phone_fullmatch(s: &str) -> bool {
    use fancy_regex::Regex;
    static RE: std::sync::OnceLock<Regex> = std::sync::OnceLock::new();
    let re = RE.get_or_init(|| Regex::new(r"^0\d{1,2}[ \t\-]\d{3,4}[ \t\-]\d{4}$").unwrap());
    re.is_match(s).unwrap_or(false)
}

fn kr_bank_account_fullmatch(s: &str) -> bool {
    use fancy_regex::Regex;
    static RE: std::sync::OnceLock<Regex> = std::sync::OnceLock::new();
    let re = RE.get_or_init(|| {
        Regex::new(r"^(?:\d{3}-\d{2}-\d{6}|\d{4}-\d{3}-\d{5,6}|\d{6}-\d{2}-\d{6})$").unwrap()
    });
    re.is_match(s).unwrap_or(false)
}

fn digit_groups(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    for c in s.chars() {
        if c.is_ascii_digit() {
            cur.push(c);
        } else if !cur.is_empty() {
            out.push(std::mem::take(&mut cur));
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

/// Domestic phone: 10 digits (US), or 11 with a leading 1; Korean 0N-shapes
/// accepted at 9–11 digits. See Python docstring for the full rationale.
pub fn phone_digit_count_ok(s: &str) -> bool {
    if iso_date_fullmatch(s) {
        return false;
    }
    if s.matches('.').count() >= 3 {
        return false;
    }
    // "\d-\d+\s+\d+\.\d+" — a case cite, not a telephone.
    use fancy_regex::Regex;
    static CITE: std::sync::OnceLock<Regex> = std::sync::OnceLock::new();
    let cite = CITE.get_or_init(|| Regex::new(r"\d-\d+\s+\d+\.\d+").unwrap());
    if cite.is_match(s).unwrap_or(false) {
        return false;
    }
    let d = digits(s);
    let surface = s.trim();
    // ") -" page-number tail.
    static PAREN: std::sync::OnceLock<Regex> = std::sync::OnceLock::new();
    let paren = PAREN.get_or_init(|| Regex::new(r"\)\s*-").unwrap());
    if paren.is_match(surface).unwrap_or(false) {
        return false;
    }
    if kr_domestic_phone_fullmatch(surface) && d.starts_with('0') && (9..=11).contains(&d.len()) {
        return true;
    }
    if d.len() < 10 || d.len() > 11 {
        return false;
    }
    if kr_bank_account_fullmatch(surface) && !d.starts_with('0') {
        return false;
    }
    let first = d.chars().next().unwrap();
    if d.len() == 11 && first != '0' && first != '1' && !surface.starts_with('+') {
        return false;
    }
    let groups = digit_groups(surface);
    if let Some(maxlen) = groups.iter().map(|g| g.len()).max() {
        if maxlen > 4 {
            return false;
        }
    }
    true
}

/// E.164 plausibility for +CC numbers: 8-15 digits.
pub fn intl_phone_ok(s: &str) -> bool {
    let d = digits(s);
    (8..=15).contains(&d.len())
}