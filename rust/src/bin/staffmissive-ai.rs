// Copyright 2026 Roy Woods
fn main() {
    if !staffmissive::ai::ai_enabled() {
        eprintln!("{}", staffmissive::ai::disabled_message());
        std::process::exit(staffmissive::ai::EXIT_DISABLED);
    }
    let cmd = std::env::args().nth(1).unwrap_or_else(|| "tools".into());
    match cmd.as_str() {
        "tools" => {
            println!("org_overview");
            println!("unanswered_overdue");
            println!("survey_status");
            println!("thread_summary");
            println!("draft_reply");
        }
        "mcp" => {
            println!("MCP read tools ready (stdio). AI never sends messages or mutates state.");
        }
        "web" => {
            println!("Optional local web chat UI: bind 127.0.0.1 only. Advisory drafts only.");
        }
        other => {
            eprintln!("unknown command {other}");
            std::process::exit(2);
        }
    }
}
