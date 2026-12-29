//! Python string and `re` semantics the detectors rely on: offsets count
//! characters (not bytes), and `\s`, `\w`, `\b`, `$` mean what `re` means.

use fancy_regex::{Captures, Regex, RegexBuilder};

/// Compile a pattern written for Python's `re`. Rust's `\w` counts combining
/// marks but not "²" (so `\b` differs beside a footnote mark), its `\s` lacks
/// U+001C–U+001F, and its `$` does not match before a final newline.
pub fn compile(pattern: &str, ignore_case: bool, multiline: bool) -> Regex {
    translate(pattern, ignore_case, multiline, false)
}

/// `compile`, but keeping Rust's much faster `\b`. Right only for a text
/// where `plain_words` holds.
pub fn compile_plain(pattern: &str, ignore_case: bool, multiline: bool) -> Regex {
    translate(pattern, ignore_case, multiline, true)
}

/// No character of the text is a word character to only one of the two engines.
pub fn plain_words(text: &str) -> bool {
    static RE: std::sync::OnceLock<regex::Regex> = std::sync::OnceLock::new();
    let odd = RE.get_or_init(|| regex::Regex::new(r"[\w~~[\p{L}\p{N}_]]").expect("valid pattern"));
    !odd.is_match(text)
}

fn translate(pattern: &str, ignore_case: bool, multiline: bool, plain: bool) -> Regex {
    const WORD: &str = r"\p{L}\p{N}_";
    let mut out = String::new();
    if ignore_case {
        out.push_str("(?i)");
    }
    if multiline {
        out.push_str("(?m)");
    }
    let mut in_class = false;
    let mut chars = pattern.chars();
    while let Some(c) = chars.next() {
        match (c, in_class) {
            ('\\', _) => match (chars.next().expect("dangling escape"), in_class) {
                ('s', true) => out.push_str(r"\s\x1c-\x1f"),
                ('s', false) => out.push_str(r"[\s\x1c-\x1f]"),
                ('S', false) => out.push_str(r"[^\s\x1c-\x1f]"),
                ('w', true) => out.push_str(WORD),
                ('w', false) => out.push_str(&format!("[{WORD}]")),
                ('b', false) if !plain => out.push_str(&format!(
                    "(?:(?<=[{WORD}])(?![{WORD}])|(?<![{WORD}])(?=[{WORD}]))"
                )),
                (e, _) => out.extend(['\\', e]),
            },
            ('[', false) => {
                in_class = true;
                out.push(c);
            }
            (']', true) => {
                in_class = false;
                out.push(c);
            }
            ('$', false) if !multiline => out.push_str(r"(?=\n?\z)"),
            _ => out.push(c),
        }
    }
    // `re` has no backtrack limit; stopping early would silently drop a match.
    RegexBuilder::new(&out)
        .backtrack_limit(usize::MAX)
        .build()
        .unwrap_or_else(|e| panic!("bad pattern {pattern:?}: {e}"))
}

/// A lazily compiled static pattern: `re!(r"...")` or `re!(i r"...")`.
macro_rules! re {
    (@ $p:expr, $i:expr) => {{
        static RE: std::sync::OnceLock<fancy_regex::Regex> = std::sync::OnceLock::new();
        RE.get_or_init(|| $crate::pytext::compile($p, $i, false))
    }};
    (i $p:expr) => { $crate::pytext::re!(@ $p, true) };
    ($p:expr) => { $crate::pytext::re!(@ $p, false) };
}
pub(crate) use re;

/// `bool(re.search(...))`; anchor the pattern with `\A` / `\z` for match / fullmatch.
pub fn hit(re: &Regex, s: &str) -> bool {
    re.is_match(s).expect("regex run")
}

/// `str.isspace()`.
pub fn is_space(c: char) -> bool {
    c.is_whitespace() || ('\x1c'..='\x1f').contains(&c)
}

/// `str.split()`.
pub fn split_ws(s: &str) -> Vec<&str> {
    s.split(is_space).filter(|t| !t.is_empty()).collect()
}

/// `len(str)`.
pub fn clen(s: &str) -> usize {
    s.chars().count()
}

/// `str.strip(set)`.
pub fn strip_set<'a>(s: &'a str, set: &str) -> &'a str {
    s.trim_matches(|c| set.contains(c))
}

/// `str.rstrip()`.
pub fn rstrip(s: &str) -> &str {
    s.trim_end_matches(is_space)
}

/// The canonical document string, addressed by character offset.
pub struct Doc<'a> {
    pub text: &'a str,
    /// Byte offset of every character, plus the end of the string.
    bytes: Vec<usize>,
}

impl<'a> Doc<'a> {
    pub fn new(text: &'a str) -> Self {
        let bytes = text.char_indices().map(|(i, _)| i).chain([text.len()]).collect();
        Doc { text, bytes }
    }

    pub fn len(&self) -> usize {
        self.bytes.len() - 1
    }

    pub fn is_empty(&self) -> bool {
        self.text.is_empty()
    }

    /// `text[start:end]`, clamped like a Python slice.
    pub fn slice(&self, start: usize, end: usize) -> &'a str {
        let end = end.min(self.len());
        &self.text[self.bytes[start.min(end)]..self.bytes[end]]
    }

    pub fn at(&self, i: usize) -> char {
        self.slice(i, i + 1).chars().next().expect("offset in range")
    }

    fn offset(&self, byte: usize) -> usize {
        self.bytes.binary_search(&byte).expect("match on a character boundary")
    }

    /// `m.span(group)`.
    pub fn span(&self, caps: &Captures, group: usize) -> (usize, usize) {
        let m = caps.get(group).expect("group took part in the match");
        (self.offset(m.start()), self.offset(m.end()))
    }

    /// `[m.span(group) for m in re.finditer(text)]`.
    pub fn find_all(&self, re: &Regex, group: usize) -> Vec<(usize, usize)> {
        re.captures_iter(self.text)
            .map(|caps| self.span(&caps.expect("regex run"), group))
            .collect()
    }

    /// `re.search(text, start, end).span()`: the text stops at `end`, but a
    /// lookbehind still sees what stands before `start`.
    pub fn search(&self, re: &Regex, start: usize, end: usize) -> Option<(usize, usize)> {
        let text = self.slice(0, end);
        re.find_from_pos(text, self.bytes[start.min(self.len())])
            .expect("regex run")
            .map(|m| (self.offset(m.start()), self.offset(m.end())))
    }
}
