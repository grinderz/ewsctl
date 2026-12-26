# ewsctl

CLI for Exchange over EWS (exchangelib): server-side inbox rules today,
room for out-of-office and friends later. Built because client-side rules
(macOS Mail, Evolution filters) only run while that client is open —
server rules filter before delivery, for every client at once.

## Setup

From the project directory, run

```sh
uv tool install --editable .
```

Config (kept out of the repo), `~/.config/ewsctl/config.toml`:

```toml
[accounts.work]
server = "mail.example.com"           # EWS host
email = "user@example.com"
username = "ntlm-login"               # or DOMAIN\login
password_cmd = "pass show mail/work"  # any command; first line = password
```

First account is the default, pick others with `-a NAME`. The password
command must succeed and print a nonempty first line. Its output stays
out of error messages.

## Usage

```sh
ewsctl rules list -v
ewsctl rules show "noisy-sender"
ewsctl rules add "noisy-sender" --from-contains noisy --move-to robots@example.com --stop
ewsctl rules rm "noisy-sender"
ewsctl rules disable "some rule"
```

`ewsctl folders rm NAME` requires exactly one matching folder in the
mailbox. Exchange must report zero items and zero subfolders before
ewsctl requests deletion. The checks and the delete request are separate
operations. The client requests a hard delete, so avoid moving mail into
the folder during removal.

Auth is NTLM (what on-prem Exchange usually insists on). Requires the
CalDAV/EWS endpoint to be reachable directly — no davmail in between.

## Development

`make test` exercises the CLI with a simulated mailbox. It requires no
Exchange server, user configuration or credentials. `make rules` lists
rules on the configured server and needs a live connection.

`make lint` runs Ruff, mypy and pre-commit hooks including Gitleaks.
`make fmt` formats and autofixes. On pull requests and pushes to
`master`, GitHub Actions checks that `uv.lock` is current before running
lint and tests. Renovate keeps `uv.lock` fresh and bumps
the actions and hook revisions on weekends.
