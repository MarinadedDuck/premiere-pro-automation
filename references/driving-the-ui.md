# Driving Premiere's UI (computer use)

Use the UI only for one-off steps. These are the things that went wrong.

## Premiere

- **Never type while the timeline has focus.** Each letter is a shortcut (`m`
  adds a marker, `s` toggles snap …). Click into a text field first, and close
  test projects **without saving**.
- File dialogs: `Cmd+Shift+G`, type the full path, Return, Return.
- The app's menu title is "Premiere" → "Quit Premiere". Quit from the menu;
  with nothing edited it quits with no save prompt. The Save prompt has
  "Don't Save".
- Modal dialogs (Save, the Marker dialog opened by double-clicking a marker)
  do not take background clicks or keys. They need full-screen control. A
  background click on "Don't Save" can report as delivered and only take effect
  seconds later: verify with `pgrep` (the PID changes on relaunch) rather than
  re-clicking.
- Background typing into the Project panel's search field may not land, and
  stray letters can reach the timeline as shortcuts. Expand bins with the
  disclosure triangles instead.
- Take a fresh screenshot after any dialog; window ids change. A background
  window list can report only an "Open Project" stub while the real window is
  up; a full-display screenshot shows the truth.
- Several Premiere versions can be installed side by side. Open a project with
  the version that made it.
- **Scratch projects:** Premiere reopens its most recent project. After a
  scratch session, quit Premiere and delete the scratch project, or reopen the
  real one, before handing back to the user.
- Clip › Modify › Interpret Footage and Modify › Audio Channels both work on a
  whole multi-selection (filter the Project panel, select all, Clip › Modify).

## UXP panels and UXP Developer Tool

- A floating UXP panel is **not reachable by background clicks**: they fall
  through to the Premiere window behind it. Full-screen control is needed for
  the panel's buttons.
- The first click after the panel gets focus can be swallowed (a second click
  was needed). A Project-panel tab click can maximise the panel; the backtick
  key restores it.
- UXP Developer Tool's Load / Reload work as background clicks. When a plugin
  row is ticked (selected), its Load button isn't in the accessibility tree; a
  real mouse click works.
