// Copyright 2026 Roy Woods
use std::sync::Mutex;
use time::format_description::well_known::Rfc3339;
use time::{OffsetDateTime, PrimitiveDateTime};

static FROZEN: Mutex<Option<OffsetDateTime>> = Mutex::new(None);

pub fn set_frozen(at: Option<OffsetDateTime>) {
    if let Ok(mut guard) = FROZEN.lock() {
        *guard = at;
    }
}

pub fn utcnow() -> OffsetDateTime {
    if let Ok(guard) = FROZEN.lock() {
        if let Some(at) = *guard {
            return at;
        }
    }
    if let Ok(raw) = std::env::var("STAFFMISSIVE_FROZEN_NOW") {
        if let Ok(parsed) = OffsetDateTime::parse(&raw, &Rfc3339) {
            return parsed;
        }
    }
    OffsetDateTime::now_utc()
}

/// Match Python `datetime.isoformat()` for aware UTC values without microseconds.
pub fn isoformat(dt: OffsetDateTime) -> String {
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}+00:00",
        dt.year(),
        u8::from(dt.month()),
        dt.day(),
        dt.hour(),
        dt.minute(),
        dt.second()
    )
}

pub fn parse_dt(value: &str) -> Option<OffsetDateTime> {
    OffsetDateTime::parse(value, &Rfc3339).ok().or_else(|| {
        let fmt = time::format_description::parse_borrowed::<2>(
            "[year]-[month]-[day]T[hour]:[minute]:[second]",
        )
        .ok()?;
        PrimitiveDateTime::parse(value, &fmt)
            .ok()
            .map(|n| n.assume_utc())
    })
}

pub fn frozen_fixture() -> OffsetDateTime {
    time::macros::datetime!(2026-12-19 12:00:00 UTC)
}
