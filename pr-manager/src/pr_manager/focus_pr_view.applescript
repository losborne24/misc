on matchesWorkspace(windowTitle, workspaceName)
    if windowTitle is workspaceName then return true
    if windowTitle starts with (workspaceName & " ") then return true
    if windowTitle ends with (" " & workspaceName) then return true
    if windowTitle contains (" " & workspaceName & " ") then return true
    if windowTitle contains (" " & workspaceName & ",") then return true
    return false
end matchesWorkspace

on run argv
    set ideName to item 1 of argv
    set workspaceName to item 2 of argv
    if ideName is "vscode" then
        set bundleIds to {"com.microsoft.VSCode", "com.microsoft.VSCodeInsiders"}
    else if ideName is "intellij" then
        set bundleIds to {"com.jetbrains.intellij", "com.jetbrains.intellij.ce"}
    else
        error "Unsupported IDE for PR sidebar focus."
    end if

    tell application "System Events"
        if not UI elements enabled then error "Enable Accessibility for the app running pr (usually Terminal) in System Settings > Privacy & Security > Accessibility."
    end tell

    -- Wait for the requested workspace, not a fixed IDE startup delay. Never
    -- type into a different project or choose between ambiguous windows.
    set targetProcess to missing value
    set targetWindow to missing value
    set deadline to (current date) + 30
    repeat while (current date) < deadline
        set matches to {}
        tell application "System Events"
            set candidateNames to name of application processes whose background only is false
            repeat with candidateName in candidateNames
                try
                    set candidate to application process (contents of candidateName)
                    if bundle identifier of candidate is in bundleIds then
                        set candidateTitles to get name of every window of candidate
                        repeat with candidateTitle in candidateTitles
                            if my matchesWorkspace(contents of candidateTitle, workspaceName) then
                                set end of matches to {contents of candidateName, contents of candidateTitle}
                            end if
                        end repeat
                    end if
                end try
            end repeat
        end tell
        if (count of matches) > 1 then error "Several IDE windows match this PR number; select the PR sidebar manually."
        if (count of matches) is 1 then
            set targetName to item 1 of item 1 of matches
            set targetTitle to item 2 of item 1 of matches
            tell application "System Events"
                set targetProcess to application process targetName
                set targetWindow to window targetTitle of targetProcess
            end tell
            exit repeat
        end if
        delay 0.2
    end repeat
    if targetWindow is missing value then error "The PR workspace window did not appear; select the PR sidebar manually."

    tell application "System Events"
        tell targetProcess
            set frontmost to true
            perform action "AXRaise" of targetWindow
            set viewMenu to menu 1 of menu bar item "View" of menu bar 1
            if ideName is "intellij" then
                -- IntelliJ's tool-window menu action can toggle a visible view
                -- off. Focus its existing header instead when already visible.
                set uiElements to get entire contents of targetWindow
                repeat with elementRef in uiElements
                    set element to contents of elementRef
                    if role of element is "AXStaticText" then
                        if name of element is "Pull Requests" then
                            click element
                            return
                        end if
                    end if
                end repeat
                click menu bar item "View" of menu bar 1
                select menu item "Tool Windows" of viewMenu
                set prItem to menu item "Pull Requests" of menu 1 of menu item "Tool Windows" of viewMenu
                if not enabled of prItem then error "IntelliJ's Pull Requests tool window is not available; check the GitHub plugin and repository setup."
                set alreadySelected to false
                try
                    set mark to value of attribute "AXMenuItemMarkChar" of prItem
                    set alreadySelected to mark is not missing value and mark is not ""
                end try
                if not alreadySelected then
                    click prItem
                else
                    -- Dismiss menus without toggling an already selected view off.
                    key code 53
                    key code 53
                end if
            else
                -- Invoke the menu command rather than assuming default keyboard
                -- bindings. The palette only executes a view-selection command.
                set targetTitle to name of targetWindow
                click menu bar item "View" of menu bar 1
                if exists menu item "Command Palette…" of viewMenu then
                    click menu item "Command Palette…" of viewMenu
                else
                    click menu item "Command Palette..." of viewMenu
                end if
                delay 0.2
                if not frontmost then error "IDE focus changed; sidebar selection cancelled."
                if name of front window is not targetTitle then error "IDE window changed; sidebar selection cancelled."
                keystroke "View: Show GitHub Pull Request"
                delay 0.3
                if not frontmost then error "IDE focus changed; sidebar selection cancelled."
                if name of front window is not targetTitle then error "IDE window changed; sidebar selection cancelled."
                key code 36
            end if
        end tell
    end tell
end run
