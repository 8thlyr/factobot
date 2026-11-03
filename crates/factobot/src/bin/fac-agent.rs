//! The agent's `fac`: the agent commands and nothing else. The playtest
//! sandbox mounts this binary as `fac`, so an agent holds no code that runs a
//! daemon or reaches the dev socket (decision 57).

use std::process::ExitCode;

use clap::Parser;
use factobot::agent;

#[tokio::main]
async fn main() -> ExitCode {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::from_env("FACTOBOT_LOG"))
        .with_writer(std::io::stderr)
        .init();
    agent::run(agent::Cli::parse()).await
}
