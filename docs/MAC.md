Whistle on a Mac
================

Whistle needs a Mac with an Apple chip (M1 or newer) and macOS 14 or newer.

Install
-------
1. Open the .dmg file and drag Whistle onto Applications.
2. Open Whistle from Applications. macOS says it cannot check the app, because it is not
   signed by a registered developer. Choose Done.
3. Open System Settings > Privacy & Security, scroll down to the line about Whistle and
   choose Open Anyway.
4. macOS asks whether Whistle may use the keyboard (Accessibility). Open System Settings
   and switch Whistle on. Whistle needs this to notice its key and to write for you.
5. The first time you dictate, macOS asks for the microphone. Choose Allow.

Dictate
-------
Click into a text field, hold the right Command key, speak and let go. Double-tap the key
to dictate without holding it; Escape cancels. You can choose another key in Settings.
Whistle's icon is in the menu bar at the top right.

The small widget that shows the recording floats above every app, also one that fills the
screen. Click Whistle in the Dock, or open it again, to bring up its window.

If Whistle closes by itself
----------------------------
macOS writes a report: open the Console app, choose Crash Reports and look for Whistle.
Whistle keeps a short trace of its own in
~/Library/Application Support/Whistle/data, in files whose names start with "crash-".
Neither holds what you said. Both help to find the cause.

After an update
---------------
macOS ties the Accessibility permission to one version of an unsigned app. If the key does
nothing after an update, remove Whistle from the Accessibility list, add it again and
start Whistle once more.

Settings and downloaded speech models are in ~/Library/Application Support/Whistle.
To remove Whistle, delete the app from Applications and that folder.
