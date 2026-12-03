# flow for Android

A phone interface for flow's multi-resource ledger. Quantities move between
accounts, in any unit. The Android app uses the **same Python data engine and
SQLite format** as desktop flow.

This is an Android preview, with a touch interface for flows, account balances,
graphs, an animated account map, and database files. It runs offline. Optional
device sharing exchanges selected files directly between paired phones and
computers. Every device saves locally and can pass along the changes it knows.

Start with the camp example to explore the controls without using your own records.

## Install on Android

Download the signed APK from the newest [Android preview release](https://github.com/jim-lewis-dev/flow/releases).
Each release identifies its Android build and included flow engine version.
This build is for ARM64 phones running Android 8 or newer; it has been tested
on the Samsung Galaxy S24 family.

Open the downloaded APK in your file manager (**My Files** on Samsung) and tap
**Install**. If asked, allow **Install unknown apps** for that file manager. Samsung's
**Auto Blocker** may need to be turned off for the installation; restore your
usual security settings afterward. No rooting or developer mode is required
for the ordinary APK installation path.

To update, close flow and install the new signed APK over the existing app.
Do not uninstall first. Updates keep your files and device pairings.

The app appears as **flow**. Open **Files -> Try the camp example** to explore
battery energy in Wh and water in L without using your own records.

Camp on a Samsung Galaxy S24 Plus:

| Flows | Experimental |
| --- | --- |
| <img src="../docs/android-flows.jpg" width="300" alt="Camp resource transfers in the Android ledger"> | <img src="../docs/android-experimental.jpg" width="300" alt="Camp energy transfers moving between accounts in the Android map"> |

## Your file, on your phone

A fresh launch shows **Open flow**, with your Local and Shared files ready to
choose. Existing shared copies work offline. **New file** creates a database;
**Open file** browses other locations. Returning from another app keeps the
current file open. **Files** lets you switch files during a session.
Names appear without their database extension; the underlying files keep it.

- **Create:** enter a name such as `calories` to create `calories.sqlite3` in
  flow's private phone folder. It stays on your phone unless you transfer it.
  An existing name is rejected, never silently numbered or overwritten.
- **Open file:** choose a flow file anywhere Android's picker provides writable
  access. Valid edits save back to that selected file. Opening it again uses
  the same file; it does not create "flow 2."
- **Your files:** switch between phone files and previously opened files. The
  location distinguishes files with identical names.
- **Delete:** remove a file from flow's private phone folder. Stop sharing it
  first if it is shared. This deletes the local copy and any changes only it
  holds; other devices are unchanged. Deleting the open file leaves no file
  open; choose or create one in Files.
- **Save As:** choose a new file and location, then continue working there.
  The previous file remains unchanged. Use this to put a phone-only file in
  Downloads or Documents for transfer.

For manual transfer of a standalone file, close flow on the device you are
leaving, copy the current `.sqlite3` file, and open it on the other device.
Work on one device at a time; copying files does not merge independent edits.
Use device sharing below to exchange edits automatically. A folder such as
**Documents/flow** is a convenient place for transferred files. The Open picker
remembers the last selected location.

Android's document picker supplies a document URI rather than a normal SQLite
path. flow therefore keeps one private working file per chosen document and
writes a consistent SQLite snapshot back after each saved change. This is an
internal working file, not another dataset in the file list. If saving fails,
a persistent message appears and the phone edits remain recoverable. Retry
after restoring access, or use Save As. If the original changed outside flow,
it is not silently overwritten.

Files kept only in flow's private folder need Save As before uninstalling or
clearing app data.
Installing an update over the existing app preserves them.

Files use schema 8, including saved account positions and graph starts. Other database formats
are rejected without conversion. Records, starting balances, audit history,
units, map positions, and remembered graph starts travel together.

## Share directly with another phone or computer

1. Put both devices on the same local network. Open **Files -> Pair device** on the
   phone and **Sync -> Devices -> Pair device** on the computer. Select the
   other device on one screen, then choose **Pair** on
   the receiving device. There is only one confirmation and nothing to type.
   Keep both pairing screens open until paired. **Forget** removes a saved
   connection in one tap and keeps all local files.
2. Open the local file you want to share. In **Files**, choose **Share this file**.
   For a file opened through Android's document picker, flow shares a separate
   phone copy of the same name and leaves the selected document where it was.
3. On the other device, use **Shared files -> Find shared files**, choose the
   shared file, and join. A standalone file with the same name stays in place.
   Under Your files, Local and Shared copy identify the two separate ledgers.
   Display names can match; a dataset's internal identity determines what syncs.

Reopen a joined file under **Files > Your files**. There is no separate shared
mode: its saved sharing identity determines which devices exchange its edits.
Sharing a private phone file uses that file in place. An unrelated local file
of the same name stays independent. Use distinct shared names for unrelated
datasets, especially when joining from a desktop, where each joined filename
must be unused.

Shared files exchange edits while flow is open on reachable, paired devices.
Two paired phones can exchange edits without a desktop. Keeping multiple files
shared works even when a different file is open. Edits made offline remain
in each phone file. Reopen both apps after reconnecting. Edits merge by field,
with the latest actual edit winning. Amount and units update independently. A delete
wins over older edits; a later actual edit brings the record back. Keep device
clocks correct. Keep every device current; devices stay paired after updates.

**Save As** takes a consistent, complete SQLite recovery copy, including the
shared dataset identity and prior edits. It then opens
the document you selected. The document is not registered for networking;
use the original local file under **Your files** to continue sharing. A
backup is never silently registered under the same identity as another
phone file. Device pairing credentials are separate from the peer database.

**Stop sharing this file** removes it from this phone's shared catalog; it
keeps local edits and copies already joined elsewhere. **Forget** under
**Pair device** revokes that device's access from this installation. The
phone exchanges edits while flow is in the foreground. Local-network policies
must allow direct connections between the devices. If a device is not listed,
**Device not listed? -> Find by address** uses its Wi-Fi or Ethernet address
with the same pairing confirmation. See the desktop [sharing guide](https://github.com/jim-lewis-dev/flow/blob/master/docs/peer-sync.md)
for firewall ports and offline behavior.

## Use it

- **Phone layout:** compact rows and spacing; pinch regular pages to zoom.
  Graphs and Experimental handle pinches within their own plots. Android's
  bottom navigation bar hides automatically; swipe from the bottom edge to
  reveal it temporarily. The layout stays clear of the status bar and keyboard.
- **Flows:** search and combine From, To, Units, Status, Categories, and Tags
  filters. Tap a record to edit it. Valid edits save when you leave a field.
  Clear Flow and Add Flow appear only when creating a new record.
- **Add Flow:** fill in Date/Time, From, To, Amount, and Units; the hint tracks what
  is missing. Amounts accept `+`, `-`, `*`, `/`, parentheses, powers such as `2^3`, and an
  optional leading `=`. Zero,
  negative quantities, and matching endpoints work as on desktop.
- **Choices:** tap Name, From, To, Units, Category, or Tags to see current
  choices. Type to filter, tap a choice, or enter a new value. Choices follow
  the open file and refresh after edits, undo, and synchronization.
- **Dates:** a new form starts with the current local date and time through
  seconds. Type a year-first date or use the calendar beside it. Missing
  month/day default to 1; missing minutes/seconds default to 00. For example,
  `2026-11 9` becomes `2026-11-01 09:00:00`. Leading zeros are optional.
  Formatting happens when you leave or commit the field. Date-only entries
  remain date-only. The calendar first selects a date, then offers 24-hour
  hour, minute, and second fields. Set applies the complete choice; Cancel
  leaves the original value unchanged.
- **Clear Flow:** reset the form; disabled when it is already clear. Add Flow
  becomes available when the required fields are filled. An unadded draft survives closing the form
  and switching tabs during the session.
- **Duplicate / Delete:** available inside an existing record. Duplication
  assigns a fresh flow ID and the current date/time, retaining all other fields. The
  footer confirms "Duplicate created."; subsequent edits affect the copy.
- **Undo / Redo:** the two arrows at the top reverse saved record and starting
  balance changes, plus account moves in Experimental, during the running session.
  Filters and drafts are not in
  the phone's undo stack yet.
- **Accounts:** each account/unit pair has its own balance. Tap to edit the
  starting date and balance; blank means unknown. **As of** follows the current
  time as balances refresh. Enter a timestamp to pin it for this session, or
  clear it to resume the clock. A future timestamp includes eligible future flows.
- **Graphs:** select accounts and units; names and line colors appear above
  the plots. Different units have separate, full-height plots; scroll to see
  each one. **Show combined balances
  per unit** adds totals alongside the individual lines. Tap for exact values,
  drag to pan, or pinch to zoom. Compact controls leave the remaining screen
  for the graph. The fullscreen icon inside the graph opens an expanded view
  of that unit that also works in landscape; tap it again or use Back to return. Tick
  labels adapt to the visible date/time range and graph size.
- **Files:** create, open, switch, save a file in another location, or join a
  synchronized file. Delete removes only a local phone file.
- **Experimental:** play transfers between account nodes. It uses the current
  Flows filters, with its own selected units, date range, and balance basis.

Complete, Pending, Planned, and Canceled retain their desktop meanings. Canceled
records affect no balances. Unknown starting balances remain unknown. Quantities
stay exact decimal strings across the phone interface; only graph coordinates
use floating point.

Graph ranges accept dates and times through seconds. The end defaults to
**Present**. This phone remembers the last selection for each file, and each
unordered set of account/unit pairs has its own start/end, balance basis, and
combined setting. Panning and zooming save the dates they display. These view
preferences stay on this device. A new file starts with no accounts selected.

**Fit** shows the available flow dates with space above and below the balances.
Starting balances still determine the values, but older starting-balance dates
do not extend the view when flows are available. Fit changes the current view
and date fields; those explicit values define the remembered view. Fit itself
is not a saved mode. Selecting an account without a starting balance opens its
balance editor, so you can supply the amount and starting date immediately.

## Experimental

Choose **Files -> Try the camp example**, then **Experimental**. Tap **Units**
and select **Wh** for the battery and equipment, **L** for water use, or both
to watch them together. Unit selection works like the Graphs account picker.

Dot colors and the legend identify each unit. Dot sizes compare quantities
within the same unit; account details show balances and totals separately
for each resource.

- Play or pause; step one timestamp forward or back; jump to the start or end.
- Set speed continuously from -10 to 10: backward, paused at zero, or forward.
- Drag an account to move it. Drag empty space to pan; pinch to zoom; tap **Fit**
  to bring the map back into view.
- Tap an account for incoming and outgoing totals and its balance at that time.
  Tap a moving flow for its record details.
- The map's fullscreen icon keeps the map, playback controls, speed and Fit
  visible in portrait or landscape. Back returns to the regular screen.

Each selected unit set remembers its own account positions in the database,
regardless of selection order. New combinations start with your existing
arrangement. Layouts travel with an exported file and sync between updated peers.
Pan and zoom beyond the original canvas; **Fit** brings all accounts back into view.
Moving nodes changes the layout, not the flows. Canceled records are excluded; negative
quantities travel in the reverse direction. Selected units share one timeline;
their quantities are never added together.

The last unit selection and each unit set's dates, balance basis, speed, camera,
and playback position are remembered on this phone for each file. Reopening
starts paused. Amount and unit labels stay just above the moving dots.

## What is in this preview

This is a focused phone adaptation. Desktop batch selection, CSV/JSON import,
and undo for view settings are not included. There is no
iPhone build, hosted cloud service, or Play Store release.

## Checks for this build

- The test suite includes portable Python adapter tests and DOM event checks for
  dropdowns, the edit footer, shared-file interactions, graph gestures, precise
  axis labels, date preferences, and delayed responses after selection changes.
- Python tests cover records, exact quantities, balances, graphs, map
  positions, partial dates, file switching, and validated SQLite round trips.
  Sharing checks cover device pairing, shared-file identities, joining,
  offline edits, automatic merging, local deletion, and stale responses after switching
  files or forgetting a device.
- Native Java tests cover file coordination with a mock Android document
  provider: autosave, reopening, duplicate basenames, unavailable files,
  interrupted writes, conflict protection, Save As recovery, and remembering
  that no file is open after deletion.
- Earlier browser checks at 360 and 412 pixels wide covered separate phone files,
  record editing, switching, duplicate-name rejection, calendar controls,
  date/time ranges, and reachable navigation. The browser uses the real Python
  adapter; native document pickers require Android.
- Release validation includes checking the package, signing certificate and
  APK/native library alignment before distributing an update.

Mock-provider tests exercise native file handling; actual document pickers and
LAN discovery also need testing on the target phone.

## Build and check

Open `android/` in Android Studio, or use JDK 17, Android SDK platform 35 and
build tools 35.0.0:

```bash
cd android
./gradlew assembleDebug
```

The Gradle wrapper downloads Gradle 8.13. The build uses Android Gradle Plugin
8.9.2 and Chaquopy 17.2.0 to bundle Python 3.12 for ARM64 phones and x86-64
emulators. No Python installation is needed on the phone. No Tkinter or
Matplotlib is bundled: the touch UI is HTML/CSS/JavaScript in an offline Android
WebView, with a small Java file-picker bridge.

`flowledger/` contains the shared desktop engine. `mobile/bridge.py` adapts its
APIs. One process-wide worker owns the open editor and its SQLite connection.
Peer exchanges open separate short-lived database connections; pairing,
discovery and catalog requests do not run on the editor worker.

The APK uses the Internet permission for direct TLS connections between paired
devices. An ordinary Wi-Fi multicast permission supports discovery
when device sharing is active. It requests no broad storage permission.
Android's document picker grants access only to files you choose. Device keys,
trusted peers and the sharing catalog stay in a separate private installation
directory. Peer edit history travels with the replica's SQLite data.

Run the portable phone adapter tests from the repository root:

```bash
python3 -B -m unittest discover -s tests -p 'test_mobile*.py' -v
```

With Node.js and npm installed, run the phone interface checks from the
repository root:

```bash
npm --prefix tests ci --ignore-scripts
npm --prefix tests test
```

These checks use the shipped HTML and JavaScript. Their DOM test dependency
is development-only and is not bundled in the app.

Run the native file-coordination tests with `./gradlew testDebugUnitTest` from
`android/`. JUnit and Robolectric are test dependencies only; they are not
bundled in the APK.

The debug build also packages these same adapter tests for Android's Python
runtime. With the debug APK installed on a test device:

```bash
adb shell am instrument -w dev.jimlewis.flow.preview/dev.jimlewis.flow.EngineChecks
```

The result must report `success=true` with no failures or errors. The instrumentation runner
and test modules are excluded from the release APK.

For local browser development, run from the repository root:

```bash
python3 -m mobile.preview_server --data /tmp/flow-phone-test
```

Then open `http://127.0.0.1:8768/index.html`. The development harness does not
implement Android's native Open/Save As pickers; those require Android.

Release signing reads `FLOW_ANDROID_KEYSTORE` and
`FLOW_ANDROID_KEY_PASSWORD` from the build environment, with alias
`flow-preview`. Keep signing material private and outside the source tree.
An unrelated debug key cannot update an installed signed preview in place.

With those variables set locally, run `./gradlew assembleRelease` from
`android/`. The signed APK is written to
`app/build/outputs/apk/release/app-release.apk`. Publish the APK as a release
asset; keep the signing key and password private for future updates.

## License

[MIT](../LICENSE) (c) 2026 Jim Lewis. Python and Chaquopy retain their own bundled
license notices.
