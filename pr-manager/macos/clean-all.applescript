on run {input, parameters}
    tell application "Terminal"
        activate
        do script "export PATH=\"$HOME/.local/bin:$HOME/bin:/opt/homebrew/bin:/usr/local/bin:$PATH\"; \"$HOME/.local/bin/pr\" clean --all"
    end tell
    return input
end run
