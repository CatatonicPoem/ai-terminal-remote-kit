# Optional Warp integration

This companion turns a Warp terminal into a persistent AI Deck session without
patching or forking Warp. It is opt-in: the main AI Deck installer and existing
Warp terminals are unchanged until this module is installed and its Workflow
is selected.

## Install

Run `./integrations/warp/install.sh`, then choose **Share this Warp terminal in
AI Deck** from Warp's Workflows menu. The command enters a nested shell owned by
tmux. Warp and AI Deck then attach to that same terminal. The integration does
not attempt to move the terminal's existing shell or running foreground process:
macOS does not provide a supported way to migrate them to tmux's PTY.

The installer adds only:

- `~/.local/share/ai-deck/warp/ai-deck-warp`
- `~/.local/bin/ai-deck-warp`, as a symlink to the installed helper
- `~/.warp/workflows/ai-deck.yaml`

It does not edit shell startup files or Warp preferences. Installer reruns are
idempotent and refuse to replace unrelated files.

## Behavior and limits

- Each terminal is identified by Warp's `WARP_TERMINAL_SESSION_UUID`, so a
  renamed tmux session remains associated with the correct Warp terminal.
- AI Deck receives a display name, source, Warp focus URL, and ownership marker
  through tmux user options.
- The largest attached client controls the tmux window size. A phone sees a
  viewport into a desktop-sized terminal instead of shrinking the desktop.
- Selecting the Workflow starts a new nested shell. Unix does not provide a
  supported way to move the already-running parent shell and its child process
  into a different PTY.
- Warp renders the shared tmux client as a conventional full-screen terminal.
  Warp's native blocks and command palette are not available inside it. Trying
  to Warpify the nested shell sends Warp's private control frames through tmux,
  which tmux consumes; AI Deck deliberately does not patch either program's
  protocol.
- Closing the Warp attachment leaves the tmux session alive. Ending the session
  from AI Deck stops that shared nested shell.

Warp documents local shell Warpification and the session environment used by
this companion:

- https://docs.warp.dev/terminal/warpify/subshells
- https://github.com/warpdotdev/warp/blob/master/app/src/terminal/focus_env.rs
- https://github.com/tmux/tmux/wiki/FAQ#what-is-the-passthrough-escape-sequence-and-how-do-i-use-it

## Remove

Run `./integrations/warp/uninstall.sh`. It removes only the three installed
integration artifacts and deliberately leaves active tmux sessions running.
