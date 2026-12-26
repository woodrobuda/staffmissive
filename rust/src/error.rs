// Copyright 2026 Roy Woods
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use axum::Json;
use serde_json::{json, Value};

#[derive(Debug, thiserror::Error)]
pub enum ApiError {
    #[error("{detail}")]
    Http { status: u16, detail: String },
    #[error("Validation failed")]
    Validation { errors: Vec<Value> },
    #[error("{0}")]
    Internal(String),
}

impl ApiError {
    pub fn http(status: u16, detail: impl Into<String>) -> Self {
        Self::Http {
            status,
            detail: detail.into(),
        }
    }

    pub fn not_found(detail: impl Into<String>) -> Self {
        Self::http(404, detail)
    }

    pub fn forbidden(detail: impl Into<String>) -> Self {
        Self::http(403, detail)
    }

    pub fn unauthorized(detail: impl Into<String>) -> Self {
        Self::http(401, detail)
    }

    pub fn conflict(detail: impl Into<String>) -> Self {
        Self::http(409, detail)
    }

    pub fn unprocessable(detail: impl Into<String>) -> Self {
        Self::http(422, detail)
    }

    pub fn status(&self) -> u16 {
        match self {
            Self::Http { status, .. } => *status,
            Self::Validation { .. } => 422,
            Self::Internal(_) => 500,
        }
    }

    pub fn body(&self) -> Value {
        match self {
            Self::Http { detail, .. } => json!({ "detail": detail }),
            Self::Validation { errors } => {
                json!({ "detail": "Validation failed", "errors": errors })
            }
            Self::Internal(_) => json!({ "detail": "Internal server error" }),
        }
    }
}

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        let status =
            StatusCode::from_u16(self.status()).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
        (status, Json(self.body())).into_response()
    }
}

impl From<rusqlite::Error> for ApiError {
    fn from(err: rusqlite::Error) -> Self {
        Self::Internal(err.to_string())
    }
}

impl From<serde_json::Error> for ApiError {
    fn from(err: serde_json::Error) -> Self {
        Self::Internal(err.to_string())
    }
}
