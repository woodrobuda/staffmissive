// Copyright 2026 Roy Woods
use crate::error::ApiError;

#[derive(Clone, Debug)]
pub struct Settings {
    pub app_env: String,
    pub database_url: String,
    pub allow_demo_identity: bool,
    pub seed_demo_data: bool,
    pub oidc_issuer: String,
    pub oidc_audience: String,
    pub oidc_jwks_url: String,
    pub oidc_algorithms: Vec<String>,
    pub encryption_keys: Vec<String>,
    pub fingerprint_key: String,
    pub cors_origins: Vec<String>,
    pub max_body_bytes: usize,
    pub rate_limit_per_minute: u32,
    pub guidopress_base_url: String,
    pub message_retention_days: i64,
    pub ai_enabled: bool,
    pub ai_provider: String,
    pub ai_base_url: String,
    pub ai_model: String,
    pub bind: String,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            app_env: "development".into(),
            database_url: "sqlite::memory:".into(),
            allow_demo_identity: false,
            seed_demo_data: false,
            oidc_issuer: String::new(),
            oidc_audience: String::new(),
            oidc_jwks_url: String::new(),
            oidc_algorithms: vec!["RS256".into()],
            encryption_keys: Vec::new(),
            fingerprint_key: String::new(),
            cors_origins: Vec::new(),
            max_body_bytes: 64 * 1024,
            rate_limit_per_minute: 120,
            guidopress_base_url: String::new(),
            message_retention_days: 2555,
            ai_enabled: false,
            ai_provider: "local".into(),
            ai_base_url: "http://127.0.0.1:11434/v1".into(),
            ai_model: "llama3.1".into(),
            bind: "127.0.0.1:8000".into(),
        }
    }
}

impl Settings {
    pub fn from_env() -> Self {
        let mut s = Self::default();
        if let Ok(v) = std::env::var("APP_ENV") {
            s.app_env = v;
        }
        if let Ok(v) = std::env::var("STAFFMISSIVE_DATABASE_URL") {
            s.database_url = v;
        }
        s.allow_demo_identity = env_truthy("STAFFMISSIVE_ALLOW_DEMO_IDENTITY");
        s.seed_demo_data = env_truthy("STAFFMISSIVE_SEED_DEMO_DATA");
        s.oidc_issuer = std::env::var("STAFFMISSIVE_OIDC_ISSUER").unwrap_or_default();
        s.oidc_audience = std::env::var("STAFFMISSIVE_OIDC_AUDIENCE").unwrap_or_default();
        s.oidc_jwks_url = std::env::var("STAFFMISSIVE_OIDC_JWKS_URL").unwrap_or_default();
        if let Ok(v) = std::env::var("STAFFMISSIVE_ENCRYPTION_KEYS") {
            s.encryption_keys = v
                .split(',')
                .map(|k| k.trim().to_string())
                .filter(|k| !k.is_empty())
                .collect();
        }
        s.fingerprint_key = std::env::var("STAFFMISSIVE_FINGERPRINT_KEY").unwrap_or_default();
        s.guidopress_base_url =
            std::env::var("STAFFMISSIVE_GUIDOPRESS_BASE_URL").unwrap_or_default();
        s.ai_enabled = env_truthy("STAFFMISSIVE_AI_ENABLED");
        if let Ok(v) = std::env::var("STAFFMISSIVE_AI_PROVIDER") {
            s.ai_provider = v;
        }
        if let Ok(v) = std::env::var("STAFFMISSIVE_AI_BASE_URL") {
            s.ai_base_url = v;
        }
        if let Ok(v) = std::env::var("STAFFMISSIVE_AI_MODEL") {
            s.ai_model = v;
        }
        if let Ok(v) = std::env::var("STAFFMISSIVE_BIND") {
            s.bind = v;
        }
        s
    }

    pub fn is_production(&self) -> bool {
        matches!(self.app_env.as_str(), "production" | "staging")
    }

    pub fn test_defaults() -> Self {
        Self {
            app_env: "test".into(),
            allow_demo_identity: true,
            seed_demo_data: true,
            encryption_keys: vec![fixed_fernet_key()],
            fingerprint_key: "f".repeat(40),
            rate_limit_per_minute: 10_000,
            guidopress_base_url: "https://guidopress.example.test".into(),
            ..Self::default()
        }
    }

    pub fn validate_for_startup(&self) -> Result<(), ApiError> {
        if !self.is_production() {
            return Ok(());
        }
        let mut problems = Vec::new();
        if self.allow_demo_identity {
            problems
                .push("STAFFMISSIVE_ALLOW_DEMO_IDENTITY must be false outside development/test");
        }
        if self.seed_demo_data {
            problems.push("STAFFMISSIVE_SEED_DEMO_DATA must be false outside development/test");
        }
        if self.encryption_keys.is_empty() {
            problems.push("STAFFMISSIVE_ENCRYPTION_KEYS is required");
        }
        if self.fingerprint_key.len() < 32 {
            problems.push("STAFFMISSIVE_FINGERPRINT_KEY must be at least 32 characters");
        }
        if self.database_url.starts_with("sqlite") {
            problems.push("SQLite is not supported in production");
        }
        if problems.is_empty() {
            Ok(())
        } else {
            Err(ApiError::Internal(format!(
                "Unsafe configuration: {}",
                problems.join("; ")
            )))
        }
    }
}

pub fn env_truthy(name: &str) -> bool {
    matches!(
        std::env::var(name)
            .unwrap_or_default()
            .trim()
            .to_ascii_lowercase()
            .as_str(),
        "1" | "true" | "yes" | "on"
    )
}

pub fn fixed_fernet_key() -> String {
    // urlsafe base64 of 32 zero bytes; test/golden fixtures only.
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=".into()
}
