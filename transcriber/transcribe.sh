#!/bin/zsh
# transcribe        -> start the app (if needed) and open it in Chrome
# transcribe stop   -> stop the app
# transcribe logs   -> show the app's log
# transcribe status -> is it running?
# transcribe install -> add the `transcribe` command to your terminal (run once)

DIR="$HOME/Personal Projects/transcriber"
URL="http://localhost:5050"
LOG="$DIR/server.log"
PY_FILE="$DIR/.python"

case "$1" in
  install)
    command -v python >/dev/null && command -v python > "$PY_FILE" || command -v python3 > "$PY_FILE"
    LINE="alias transcribe='zsh \"\$HOME/Personal Projects/transcriber/transcribe.sh\"'"
    grep -qF "transcriber/transcribe.sh" ~/.zshrc 2>/dev/null || echo "$LINE" >> ~/.zshrc
    echo "Installed. Open a new Terminal tab (or run: source ~/.zshrc), then type: transcribe"
    exit 0 ;;
  stop)
    PIDS=$(lsof -ti tcp:5050)
    [ -n "$PIDS" ] && kill $PIDS && echo "Transcriber stopped." || echo "Transcriber isn't running."
    exit 0 ;;
  logs)
    tail -n 40 "$LOG"
    exit 0 ;;
  status)
    curl -s -o /dev/null "$URL" && echo "Running at $URL (pid $(lsof -ti tcp:5050 | head -1))" || echo "Not running."
    exit 0 ;;
esac

PY=$(cat "$PY_FILE" 2>/dev/null)
[ -z "$PY" ] && PY=$(command -v python || command -v python3)

if ! curl -s -o /dev/null "$URL"; then
  echo "Starting transcriber..."
  cd "$DIR" || { echo "Can't find $DIR"; exit 1; }
  # Fully detached: own subshell, no terminal input, ignores hangup.
  # Closing Terminal (or this tab) won't stop it.
  ( nohup "$PY" app.py > "$LOG" 2>&1 < /dev/null & )
  for i in {1..60}; do
    curl -s -o /dev/null "$URL" && break
    sleep 0.25
  done
  if ! curl -s -o /dev/null "$URL"; then
    echo "It didn't start. Here's the log:"
    tail -n 20 "$LOG"
    exit 1
  fi
fi

open -a "Google Chrome" "$URL"
echo "Transcriber is running at $URL  (stop it with: transcribe stop)"
