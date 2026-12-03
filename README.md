# flow

flow records **quantified transfers between accounts**. A flow may move money, material, energy, inventory, or any other resource you can express as a number and a unit. Each account holds a separate balance for each unit.

Inspect individual transfers in the ledger, compare balances over time, or follow resources through an animated map of accounts. Include planned flows to explore future and projected balances.

Each device keeps its own file and works offline. Paired devices exchange changes directly, with the latest edit winning for each field. No central server is required.

![flow ledger: editable transfers with filters for accounts, units, status, categories, and tags](docs/ledger.png)

## Try it

On Ubuntu, with Python 3.10 or newer:

```bash
sudo apt install git python3-tk python3-matplotlib openssl
git clone https://github.com/jim-lewis-dev/flow.git
cd flow
./install.sh
./flow --demo
```

The demo uses a separate database. Run `./flow` to choose or create your own file. **Esc** leaves fullscreen; terminal **Ctrl+C** exits.

The installer checks dependencies and links `~/.local/bin/flow` to this project. Keep the project folder in place. If that directory is not on your PATH, follow the command the installer prints; `./flow` always works from the project directory.

To update, close flow and run this from the project directory:

```bash
git pull --ff-only
```

Reopen flow afterward. Your data files and device pairings stay in place.

### Android preview

The [Android preview](https://github.com/jim-lewis-dev/flow/releases) provides flows, balances, graphs, and the account map on a phone. It uses the same data engine and pairs directly with desktop flow or another phone. See [phone screenshots and installation instructions](android/README.md).

## The model

Moving `0.125 kg` from Warehouse to Workshop subtracts that quantity from one balance and adds it to the other. A USD transfer can involve the same accounts without changing either kilogram balance. Units are labels, not exchange rates.

A flow records **date/time, from, to, amount, and units**, with a name, status, category, tags, and notes for context. Account names identify the endpoints; each saved flow has its own ID.

<details>
<summary>Example flow record (JSON)</summary>

```json
{
  "date": "2026-10-03 09:15:06",
  "name": "Materials",
  "from_account": "Warehouse",
  "to_account": "Workshop",
  "amount": "0.125",
  "units": "kg",
  "status": "Complete",
  "category": "Materials",
  "tags": ["Project"],
  "notes": "Sample for the workshop"
}
```

flow assigns an ID when this record is created. Amounts are decimal strings to preserve precision.

</details>

Zero amounts can keep dated notes; negative amounts reverse the transfer's effect. Matching From and To accounts have zero net change. See the [data model](docs/model.md) for the calculation rules.

## Working with flows

Fill the top form, then choose **Add Flow**. The hint lists missing required fields. A fresh form defaults to the current local date and time, including seconds; date-only entries still work. **Clear Flow** resets the form and selection. Drafts survive tab switches.

Select a row or double-click a cell to edit. Valid changes save as you finish each field; sorting waits until you leave the row.
The desktop ledger's **Date/Time** column shows saved timestamps in full, including seconds; date-only entries stay date-only.

- **Find:** search or combine account, unit, status, category, tag, and date filters.
- **Inspect:** Ctrl-click or Shift-click selects rows; hover for account, category, and unit totals. **JSON record** shows the selected flow, or an array containing every selected flow.
- **Reuse:** Ctrl+C / Ctrl+V duplicate selected flows with new IDs and the same dates and values.
- **Correct:** Delete removes selected flows. Ctrl+Z / Ctrl+Y undo and redo during the session.

Amount and starting-balance fields accept arithmetic such as `(10 - 2) * 3`. Press Enter or leave the field to calculate.

Caret powers work in the same fields: `2^3` gives `8`, `2^-3` gives `0.125`, and `9^0.5` gives `3`. Powers come before multiplication and division; chained powers group from the right (`2^3^2 = 512`). Use parentheses to control grouping: `-2^2 = -4`, while `(-2)^2 = 4`.

## Balances and forecasts

Set a starting balance and date for each account/unit pair in **Accounts**. Enter `0` for a known zero; leave unknown balances blank. **As of** follows the current time when balances refresh. Enter a timestamp to hold it for this session; clear it to resume the clock.

**Graphs** compares selected account/unit pairs or combines balances within a unit. Plots update automatically. Hover for exact values, scroll to zoom, and use the toolbar to pan or reset.

Each device remembers its last selection and the displayed date range, balance basis, and combined setting for each set of account/unit pairs. Panning and zooming update the remembered dates. **Present** keeps the ending time live; an explicit ending time stays fixed. Fit changes the current view, not a persistent mode.

| Balance basis | Included flows |
| --- | --- |
| Confirmed | Complete |
| Including Pending | Complete and Pending |
| Including Planned | Complete, Pending, and Planned |

Canceled flows remain in the ledger but affect no balances. Forecasts use ordinary Planned flows: change a future purchase, delivery, or resource use to see its effect on what remains.

![Camp example: battery energy and fresh water remaining over three days](docs/graphs.png)

## Experimental: the account map

Accounts become nodes; flows travel between them. Direction shows where a resource moves, and pulse size represents quantity within each unit. The map uses the ledger filters plus its own date range, selected units, and balance basis.

Select one unit, Ctrl-click to add or remove units, or Shift-select a range. Their flows play together on one timeline. Dot colors and the legend identify each unit; account balances and totals remain separate for each resource.

![Camp account map: energy moving from the battery to equipment](docs/experimental.png)

Play, pause, or step through the timeline. Hover accounts for balances and totals, or pulses for records. Click a pulse to edit its flow.

Drag accounts to arrange the map. Each selected set of units remembers its own layout in the database; selecting the same units in a different order uses the same layout. Your existing arrangement provides the starting layout for new combinations.

Drag the background or scroll to pan, Ctrl-scroll to zoom, and double-click empty space to fit. You can move beyond the original canvas and zoom out to see a wide arrangement. Playback does not alter records.

In the camp map, Wh follows energy from Sun through Battery and the equipment to Heat. L follows Fresh tank through Drinking, Cooking, and Washing, with wash water collected in Waste tank. Select both units to watch energy and water together. Cooking carries both resources, with separate balances for each.

The start/end buttons jump across the simulation; the continuous speed slider runs from -10 to 10. Negative speeds play backward, zero pauses, and positive speeds play forward. Each device remembers its last unit selection and each unit set's dates, balance basis, speed, camera, and playback position; reopening starts paused. Saved account arrangements still travel with the shared file.

## Example: three days off grid

The [camp example](examples/README.md) starts with 600 Wh in a battery and 30 L of water. Solar input falls each day while equipment use stays constant. Including planned flows, the third evening ends with 20 Wh and 6 L remaining.

```bash
python3 -m examples.camp
./flow camp
```

This creates `camp.sqlite3` without overwriting an existing file. Select **Battery / Wh**, **Fresh tank / L**, and **Including Planned** in Graphs. Reduce a planned solar input to see when the battery would run short.

### Reading the camp balances

![Camp balances in watt-hours and liters, including completed, pending, and planned transfers](docs/camp-balances.png)

The battery starts at **600 Wh** and the fresh-water tank at **30 L**. Equipment uses 560 Wh and the camp uses 8 L each day. Solar adds 520, 400, then 180 Wh as the days become less productive.

| End of day | Status of that day's flows | Battery (Wh) | Fresh tank (L) |
| --- | --- | ---: | ---: |
| October 1 | Complete | 560 | 22 |
| October 2 | Pending | 400 | 14 |
| October 3 | Planned | 20 | 6 |

The picture includes all three statuses. In Graphs, **Confirmed** shows completed activity; **Including Planned** adds both pending and planned transfers to the projection.

Try changing the third day's **Morning solar input** from 100 to 60 Wh. The projected battery balance falls from 20 to **-20 Wh**, exposing a shortfall; water remains at **6 L**. Undo restores the original plan. These are editable transfers, so the same method works for deliveries, inventory, or spending.

## Your data

Each dataset is one SQLite file. Keep resources together or use separate files:

```bash
flow money
flow energy
flow /path/to/travel.sqlite3
```

Without an argument, `flow` opens a file chooser. Local and Shared labels distinguish files with the same name. Existing shared copies open offline; joining a new shared file requires a reachable paired device. Choose **New file** to create a database or **Open file** to browse elsewhere.

Use **Delete** beside a file to remove it from this computer, after confirmation. Close other windows using that file first. A shared file must be stopped under **Sync > Shared files > Stop sharing** before its local copy can be deleted. Other devices keep their own copies.

`flow money` looks for `money.sqlite3` in the current directory, then in `~/.local/share/flowledger`, creating it there if needed. Names are case-sensitive on Linux. Explicit paths are used directly. `$XDG_DATA_HOME`, if set, replaces `~/.local/share`.

The app displays database names without their file extension. Existing files keep their names and locations on disk.

Close flow before copying a standalone database to another computer. The file carries records, starting balances, audit history, and map positions.

Under **Sync**, pair devices, share a file, and join it on the others. Each device saves locally and exchanges changes while flow is open. Any paired device holding the file can pass along edits, so no particular computer needs to stay on. Edits merge by field, with the latest actual edit winning. See [share a file](docs/peer-sync.md) for pairing, offline work, and merging.

Sharing a standalone file registers that file in place. Joining someone else's file creates a separate local copy. A standalone `Money` and a joined `Money` can coexist; matching names do not connect them. Sharing follows the file's dataset identity, not the command used to open it.

To reopen a joined file, choose it on the startup screen, select **Sync > Shared files > Open local copy**, or use its path:

```bash
flow "$HOME/.local/share/flowledger/shared/Money.sqlite3"
```

`flow Money` does not search the `shared` directory. Desktop joins require an unused filename there. Choose distinct names for unrelated shared files; see the [sharing guide](docs/peer-sync.md#local-and-shared-files) for details.

The **Data** tab offers CSV/JSON import and export, plus full database backup and restore. Imports preview duplicates and conflicts. CSV/JSON files contain flows only; [examples](examples/README.md) show the format.

## Development

flow uses Python, Tkinter, Matplotlib, and SQLite. Quantities use decimal storage and exact arithmetic; drawing coordinates use floating point. Dates use local wall-clock time. See the [schema](flowledger/schema.sql) and [Python examples](examples/README.md).

The [Android preview](android/README.md) uses the same Python engine with a touch interface and the same device-pairing method. Its Gradle project is in `android/`; the phone adapter is in `mobile/`.

Run the tests from the project directory on a graphical desktop:

```bash
python3 -m unittest discover -s tests
```

For headless Linux, with `xvfb` and `xauth` installed:

```bash
xvfb-run -a -s '-screen 0 1920x1200x24' python3 -m unittest discover -s tests
```

GitHub Actions runs the suite on pushes and pull requests.

## License

[MIT](LICENSE) - Jim Lewis.
