# Share a flow file

Each device works on a local SQLite file. Pair devices once, then pick the
files to share. Either device can create the original. No computer is in
charge. Files stay local until you choose **Share this file**. Normal pairing
finds devices automatically; you do not need to configure an IP address.

## Pair, share, join

1. Connect both devices to the same LAN. Open a test file on the first device
   (for example, `flow peer-test` on Linux).
2. Open **Sync > Devices > Pair device** on desktop or **Files > Pair
   device** on the phone, on both devices. Select the other device on one
   screen, then choose **Pair** on the receiving device.
   Selecting the device sends the request; only the receiver confirms.
   Nothing needs to be typed. Keep both pairing screens open until paired.
3. On the device holding the file, choose **Share this file** (desktop:
   **Sync > Shared files**; Android: **Files**). On the other, choose
   **Find shared files**, select the file, then join. Joining creates a local
   copy. A local `money` and a shared `money` can coexist; joining leaves
   the local file untouched.
4. Edit a flow. Leave both apps open and check the other device. To add a third
   device, pair it with one that already has the file and join there. Pair each
   pair of devices that should exchange changes directly. Pairing does not
   automatically trust friends of friends.

Display names are labels. Two independently created files called `money` are
different datasets. If you reinstall on a new phone, pair its new identity;
the old name alone cannot grant access. Paired devices can read and join every
file the other device explicitly shares. Keep unrelated files local. Forgetting
a device removes its saved connection and its status errors immediately. It keeps local files and cannot recall copies on other devices.
The other device may still remember the old pairing; it can accept a fresh
request with a new confirmation.

## Local and shared files

Every open file is stored locally. **Share this file** registers the current
desktop file in place; it does not create a second copy. **Join** creates a
local copy of another device's shared dataset. The dataset identity determines
what syncs; a matching filename does not link two independent files.

On desktop:

| Open | File used |
| --- | --- |
| `flow` | Choose a Local or Shared file on the startup screen |
| `flow Money` | `Money.sqlite3` in the current directory if present; otherwise in `~/.local/share/flowledger` |
| `flow /path/to/Money.sqlite3` | That exact file |
| **Sync > Shared files > Open local copy** | The selected joined or shared file, in a new window |

Named files are created if absent. Names are case-sensitive on Linux. The
command does not search the sharing catalog or select a different mode; a
file already registered for sharing remains shared however you open it.

Desktop joins use `~/.local/share/flowledger/shared/<name>.sqlite3`. For example:

```bash
flow "$HOME/.local/share/flowledger/shared/Money.sqlite3"
```

`$XDG_DATA_HOME`, if set, replaces `~/.local/share` in these default locations.
Desktop joins need an unused filename; existing files are never overwritten
or silently numbered. If that name is already taken, choose a different
shared name on the offering device before joining. Shared labels are not
globally unique, so distinct names for unrelated datasets avoid ambiguity.

On Android, choose a joined file on the startup screen or under **Files > Your files**.
The phone keeps local files and joined copies separately. Returning from the
background keeps the current file open; a fresh launch shows the chooser.
Sharing a private phone file registers it in place. Sharing a document opened
through Android's picker creates a separate phone copy; the original document
stays where it was.

**Stop sharing** removes only this device's catalog entry. It keeps the data
and sharing identity; copies on other devices can still exchange edits.
Sharing that file again resumes the same dataset. Renaming it or copying the
database does not make it independent. Create a fresh file for a separate
dataset, then share that file under a distinct name.

Flows, account starting balances, tags and saved node positions travel with
their changes. The undo stack, screen selections and audit log stay local.
Each shared file retains its edit history so a device can catch up later.
On Linux, device keys and the list of files you share live separately under
`~/.config/flow/peers/` (or `$XDG_CONFIG_HOME/flow/peers/`). Those settings
belong to that installation; do not copy them to another device.

## Connections

Devices exchange changes while flow is open and the phone app is in the
foreground. A desktop window can be minimized. An unavailable device does not
block other reachable devices; open flow on it and try again. All registered
shared files can exchange edits, not just the file currently displayed. If A meets B
today and B meets C tomorrow, C can learn A's changes
even if A is off. If **no pair ever
overlaps**, nothing travels. Changes wait on disk. An idle network drive is
not a peer. Do not open the same live SQLite file on multiple devices.

If a name does not appear, check that both devices are in nearby pairing and
on the same home network. **Find by address** can use the other device's
Wi-Fi or Ethernet address, or a hostname your network resolves. It uses
the same pairing request and acceptance; the port is optional. A timeout means flow
could not complete the connection. Guest Wi-Fi isolation, a firewall, or a
VPN that blocks LAN access can prevent this. On the device you want to find,
use `ip -br -4 addr` on Linux or open the connected Wi-Fi network's details
on Android. Enter its Wi-Fi or Ethernet address in **Find by address** on the
other device. Use the address on your shared LAN, not a VPN or loopback address.

The peer listener uses TCP 47621; automatic discovery uses UDP 47622.
Desktop peers announce on Wi-Fi and Ethernet using multicast and local subnet
broadcasts. Discovery keeps listening if an announcement method fails and
retries when the network changes. Errors appear on the Devices page. Devices
already paired are listed under Paired rather than offered for pairing again.
Each computer with an active firewall needs to allow these ports on its LAN.
No router port forwarding is needed. If UFW is blocking flow, allow only your
own LAN subnet. On Linux, `ip -4 route show scope link` lists connected
subnets. Use the CIDR network beside your Wi-Fi or Ethernet interface, not
a VPN or container network. Replace `YOUR_LAN_CIDR` below before running:

```sh
sudo ufw allow from YOUR_LAN_CIDR to any port 47621 proto tcp
sudo ufw allow from YOUR_LAN_CIDR to any port 47622 proto udp
```

Keep flow current on every device. Device pairings survive updates. Sharing
a standalone file for the first time gives it a new dataset identity.

Linux uses OpenSSL to create a device identity once; the phone uses Android.
The initial snapshot is limited to 56 MiB of serialized records. After joining, edits travel in batches of up to
2 MiB. There is no network transfer of the live SQLite file.

## How edits merge

Edits merge automatically by field. A later change to notes keeps an earlier
change to the amount. If disconnected devices both change the amount, the
latest actual edit wins once their changes arrive. Merely saving unchanged
values or forwarding an edit does not make them newer. Amount and Units are
independent: changing either field leaves the other field unchanged.

A delete wins over an older edit. An actual edit made after the delete brings
the record back, including when that edit was made offline before its device
received the deletion. Unchanged values do not bring a record back.

flow uses the time recorded for each edit, with a deterministic tie-breaker,
so keep device clocks correct. Delivery order does not change the result.
There are no choices to review. Undo belongs to the current session and will
not overwrite a newer change it received.

## Updating existing shared files

For this update, synchronize all copies, close flow on every device, then
update the desktop applications and Android app. Keep them closed until all
devices are updated, then reopen the synchronized copies.
The first opening of each shared file consolidates its previous edit history
into a compact set of current-state edits. Records, file identities, names, pairings,
starting balances and saved map positions stay intact. No export or rejoining
is required. New edits use independent Amount and Units fields.

The original starting snapshot remains the baseline; the individual old sync
edits are removed. Local audit history is unchanged. The cleanup is atomic and
runs only once per file. Local files need no conversion.
