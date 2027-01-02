// Copyright 2026 Roy Woods
//! staffmissive Rust port. Synthetic data only. Research / non-clinical use.
//! Not a medical device. Not validated for clinical use. Never hold real PHI.
//!
//! The Python tree under `staffmissive/` is the reference implementation. Pathway features are Python-only pending this port.

#![forbid(unsafe_code)]
#![allow(clippy::too_many_arguments)]

pub mod ai;
pub mod app;
pub mod app_ext;
pub mod audit;
pub mod auth;
pub mod clock;
pub mod config;
pub mod crypto;
pub mod db;
pub mod error;
pub mod http;
pub mod orgconfig;
pub mod policy;
pub mod presend;
pub mod safety;
pub mod sanitize;
pub mod seed;
pub mod surveys;

pub use app::App;
pub use config::Settings;
pub use error::ApiError;

pub const DISCLAIMER: &str = "SYNTHETIC DATA ONLY. staffmissive is a security-hardened reference implementation. \
It is not a medical device, is not validated for clinical use, and must never hold real patient data (PHI). \
Demo scores are fictional arithmetic. Nothing here is a HIPAA compliance claim. \
Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.";

pub const VERSION: &str = "1.0.0";
pub const NOTICE: &str =
    "Fictional demonstration score; synthetic data only; not for clinical use.";
