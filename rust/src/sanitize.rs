// Copyright 2026 Roy Woods
use unicode_normalization::UnicodeNormalization;

pub fn clean_text(value: &str) -> String {
    let nfc: String = value.nfc().collect();
    let mut out = String::with_capacity(nfc.len());
    for ch in nfc.chars() {
        let c = ch as u32;
        let control = matches!(c, 0x00..=0x08 | 0x0b | 0x0c | 0x0e..=0x1f | 0x7f);
        let bidi = matches!(c, 0x200b..=0x200f | 0x202a..=0x202e | 0x2066..=0x2069);
        if !control && !bidi {
            out.push(ch);
        }
    }
    out.replace("\r\n", "\n").trim().to_string()
}

pub fn escape_for_output(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for ch in value.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&#x27;"),
            _ => out.push(ch),
        }
    }
    out
}
