# User guide

*[Slovensky](USER_GUIDE_SK.md)*

## Add a mailbox
1. Click **Add account** and choose a provider.
2. Enter the e-mail address and password. Server settings are filled in for the presets;
   **Edit** shows them, **Other – manual setup** lets you enter your own.
3. Click **Test connection**, then **Save**.

**Gmail** needs an *app password* (2-step verification must be on), not your normal
password. Google sign-in (OAuth) is not supported.

Server names of hosting providers may differ for your domain. Check your provider's
control panel if the preset does not connect.

## Aliases
In the account settings use **Add alias** (displayed name and address). An alias sends
through that account's SMTP server. Your provider must allow the address; Gmail replaces
an unverified sender with your Gmail address.

## Writing
**From** lists every mailbox and alias, so you can reply from a different address than
the one that received the mail. The copy is stored in Sent of the mailbox whose SMTP
server was used. **Contacts** next to a recipient field opens addresses found in your mail.
An unfinished message is saved to Drafts when you leave it.

## Attachments and printing
Attach files with **Attach**, or drag them from your file manager onto the message you are
writing. To print an open message use the printer button or `Ctrl+P`; the same button offers
**Save as PDF**. Attachments are listed on the page, not printed. A printed or saved copy of
an encrypted message is readable by anyone who has it.

## Formatting and signatures
The editor offers paragraph styles, fonts, sizes, text and highlight colors, alignment,
lists, indentation and links. Only the font *name* travels with a message: a recipient
without that font sees a similar one, and so do you if it is not installed.

Signatures (Settings → Signatures) are set for each address and alias. They are inserted
into new messages, optionally also into replies and forwards, and follow the **From**
choice. Images in signatures are not supported.

## Encryption and signing
Both common standards are supported: **OpenPGP** (with your GnuPG keyring, so keys are
shared with Kleopatra and other tools) and **S/MIME**. Nothing is encrypted or signed
until you switch it on for a message.

1. **Settings → Encryption**: create a key, or import yours. One key can serve several addresses.
2. **Back up the private key.** Without it, encrypted mail cannot be read again.
3. Give others your public key (**Export public**, or **Attach my public key** while writing).
4. To encrypt to someone, import their key and compare the **fingerprint** with them by
   phone or in person before confirming it.
5. While writing, tick **Sign** and/or **Encrypt** and choose OpenPGP or S/MIME.

Received mail shows a bar: encrypted, and whether the signature is verified, unconfirmed
or invalid. Replies to encrypted mail have encryption switched on. Subject and addresses
are never encrypted. Search does not look inside encrypted messages, and webmail cannot
read them without its own add-on. S/MIME cannot be combined with Bcc.

## Pictures in messages
Pictures from the internet are blocked until you click **Load pictures**, because loading them
can tell the sender that you opened the message. **Settings → Images** switches automatic
loading on for individual mailboxes (aliases follow their mailbox). Junk, Trash and encrypted
messages are never loaded automatically.

## Folders and rules
The **+** next to a mailbox creates a folder. Deleting a folder moves its messages to
the Inbox first.

Rules (Settings → Rules) match sender, recipient, subject, text or attachment, and can
move, label, flag, pin or mark as read. New mail is processed automatically while the
application runs; **Run on inboxes now** applies them to existing mail.

## Export and import
Settings → Export / Import saves accounts, rules and preferences to a JSON file.
With encryption (passphrase of at least 8 characters) you can also include mailbox
passwords. Accounts with the same address are updated on import.

## Tray
Closing the window keeps the application running in the system tray. Right-click the
icon to quit, or press `Ctrl+Q`.

## Keyboard shortcuts
| Key | Action |
|---|---|
| `n` | New message |
| `r` | Reply |
| `Ctrl+P` | Print |
| `j` / `k`, arrows | Next / previous message |
| `e` | Archive |
| `Delete` | Delete |
| `/` | Search |
| `F5` | Synchronize |
| `Esc` | Close a dialog |
| `Ctrl+Q` | Quit |

## Limitations
- The newest 300 messages of each folder are synchronized.
- Search covers downloaded messages only.
- Drafts stay on this computer.
- POP3 never deletes messages from the server.

## Privacy and security
- Passwords are kept in your desktop wallet, never in the settings file.
- Keep TLS on: without it your password and mail travel in readable form.
- Encryption protects the content only; subject, sender and recipients stay readable.
- Attachments you add or open are ordinary files in the application's private folder until
  the message is sent or the application is restarted.
- Import only settings files that are your own.
- The application has had no independent security audit.
