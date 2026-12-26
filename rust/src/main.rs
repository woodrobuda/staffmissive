// Copyright 2026 Roy Woods
use staffmissive::http::{router, HttpState};
use staffmissive::{App, Settings};
use std::sync::Arc;

#[tokio::main]
async fn main() {
    let settings = Settings::from_env();
    if let Err(err) = settings.validate_for_startup() {
        eprintln!("{err}");
        std::process::exit(1);
    }
    let bind = settings.bind.clone();
    let app = match App::new(settings) {
        Ok(app) => Arc::new(app),
        Err(err) => {
            eprintln!("{err}");
            std::process::exit(1);
        }
    };
    let listener = tokio::net::TcpListener::bind(&bind).await.expect("bind");
    eprintln!("staffmissive rust listening on {bind} (synthetic data only; not a medical device)");
    axum::serve(listener, router(app)).await.expect("serve");
    let _ = HttpState {
        app: Arc::new(App::test().unwrap()),
    };
}
