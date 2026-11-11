//! The `fac` and `fac-agent` command contract, run on the built binaries with
//! no daemon and no game.
//!
//! Visible subcommands are read from `--help`, so a new agent command does not
//! need a new entry here. The assertions check exit status, that help has an
//! examples section, and that a missing daemon is one JSON object with `ok`
//! false. They do not check the wording of help or errors.

use std::path::PathBuf;
use std::process::{Command, Output};

const FAC: &str = env!("CARGO_BIN_EXE_fac");
const FAC_AGENT: &str = env!("CARGO_BIN_EXE_fac-agent");

/// Hidden on `fac`, and absent from `fac-agent`. `--help` does not list them,
/// so the examples walk names them (decision 64).
const HARNESS_ONLY: &[&str] = &["daemon", "watch", "dev"];

#[test]
fn fac_agent_rejects_harness_entry_points() {
    for args in [
        &["daemon"][..],
        &["dev", "lua", "1"],
        &["watch", "x"],
        &["--dev-socket", "x", "status"],
    ] {
        let output = run(FAC_AGENT, args);
        assert_eq!(
            output.status.code(),
            Some(2),
            "fac-agent {args:?} exited {}",
            output.status
        );
    }
}

#[test]
fn visible_subcommands_match_and_agent_help_hides_the_dev_socket() {
    let fac = help(FAC, &[]);
    let agent = help(FAC_AGENT, &[]);
    let fac_cmds = listed_subcommands(&fac);
    let agent_cmds = listed_subcommands(&agent);
    assert!(
        !fac_cmds.is_empty(),
        "parsed no subcommands from fac --help:\n{fac}"
    );
    assert_eq!(fac_cmds, agent_cmds);
    assert!(
        !agent.contains("dev-socket"),
        "fac-agent --help mentions the dev socket:\n{agent}"
    );
}

#[test]
fn every_subcommand_help_has_examples() {
    for bin in [FAC, FAC_AGENT] {
        let root = help(bin, &[]);
        for name in listed_subcommands(&root) {
            if is_builtin_help(&name) {
                continue;
            }
            assert_examples(bin, &[name]);
        }
    }
    for name in HARNESS_ONLY {
        assert_examples(FAC, &[(*name).to_owned()]);
    }
}

#[test]
fn status_without_a_daemon_is_one_json_error() {
    let socket = missing_socket();
    for bin in [FAC, FAC_AGENT] {
        let output = Command::new(bin)
            .arg("status")
            .env("FACTOBOT_SOCKET", &socket)
            .output()
            .unwrap_or_else(|err| panic!("spawn {bin}: {err}"));
        assert!(
            !output.status.success(),
            "{bin} status succeeded: {}",
            String::from_utf8_lossy(&output.stdout)
        );
        let stdout = String::from_utf8(output.stdout).expect("status stdout is utf-8");
        let lines: Vec<_> = stdout.lines().collect();
        assert_eq!(lines.len(), 1, "{bin} status stdout: {stdout:?}");
        let value: serde_json::Value = serde_json::from_str(lines[0])
            .unwrap_or_else(|err| panic!("{bin} status is not JSON ({err}): {stdout}"));
        assert_eq!(value["ok"], serde_json::Value::Bool(false));
    }
}

fn assert_examples(bin: &str, args: &[String]) {
    let text = help(bin, args);
    assert!(
        text.contains("Examples:"),
        "{bin} {} --help has no examples:\n{text}",
        args.join(" ")
    );
    for name in listed_subcommands(&text) {
        if is_builtin_help(&name) {
            continue;
        }
        let mut next = args.to_vec();
        next.push(name);
        assert_examples(bin, &next);
    }
}

fn help(bin: &str, args: &[String]) -> String {
    let output = Command::new(bin)
        .args(args)
        .arg("--help")
        .output()
        .unwrap_or_else(|err| panic!("spawn {bin}: {err}"));
    assert!(
        output.status.success(),
        "{bin} {args:?} --help exited {}\n{}",
        output.status,
        String::from_utf8_lossy(&output.stderr)
    );
    String::from_utf8(output.stdout).expect("help is utf-8")
}

/// Command names from clap's `Commands:` section. Wrapped description lines
/// are indented past the name column, so a name line is exactly two spaces
/// followed by a non-space.
fn listed_subcommands(help_text: &str) -> Vec<String> {
    let mut names = Vec::new();
    let mut in_commands = false;
    for line in help_text.lines() {
        if !in_commands {
            in_commands = line == "Commands:";
            continue;
        }
        if line.is_empty() {
            break;
        }
        let Some(rest) = line.strip_prefix("  ") else {
            continue;
        };
        if rest.is_empty() || rest.starts_with(' ') {
            continue;
        }
        let name = rest
            .split_whitespace()
            .next()
            .expect("command name")
            .to_owned();
        names.push(name);
    }
    names
}

/// Clap inserts this subcommand. `fac help --help` is a usage error: the next
/// token is the command to explain, not a flag. It is not one of our commands.
fn is_builtin_help(name: &str) -> bool {
    name == "help"
}

fn run(bin: &str, args: &[&str]) -> Output {
    Command::new(bin)
        .args(args)
        .env("FACTOBOT_SOCKET", missing_socket())
        .output()
        .unwrap_or_else(|err| panic!("spawn {bin}: {err}"))
}

fn missing_socket() -> PathBuf {
    let path = std::env::temp_dir().join(format!(
        "factobot-cli-contract-{}-missing.sock",
        std::process::id()
    ));
    let _ = std::fs::remove_file(&path);
    path
}
