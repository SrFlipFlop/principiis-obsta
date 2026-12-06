# Relay Support

Relay is a plain PHP support desk. Customers can open personal or organization tickets and follow tickets they observe. Staff can reply to all tickets, manage organizations and membership, change status and priority, assign tickets, post private notes, and save private ticket queues. Conversations support Markdown and file attachments, and the ticket composer autosaves private drafts.

## Start the desk

Use PHP 8.3 or later with PDO and PDO SQLite, and Composer.

```sh
composer install
php -S 0.0.0.0:8123 -t public public/router.php
```

Open [Relay Support](http://localhost:8123). The readiness endpoint is [GET /ready](http://localhost:8123/ready). Composer generates the autoloader without downloading packages.

Relay creates its SQLite database and file-based sessions in `./data` by default, relative to the project root. Set `SUPPORT_DATA_DIR` to use another directory. Point both the server and the staff command at the same directory. A fresh directory has no accounts or tickets. Reusing the directory preserves accounts, conversations, attachments, drafts, and saved views across server restarts.

For uploads, enable `file_uploads` in the PHP configuration and set `upload_max_filesize` to at least `3M`, `post_max_size` to `16M` or higher, and `max_file_uploads` to at least `4`. Relay enforces its own file size and count limits.

If the CLI PHP configuration uses smaller limits, you can set them for the server process.

```sh
php -d upload_max_filesize=3M -d post_max_size=16M -d max_file_uploads=20 -S 0.0.0.0:8123 -t public public/router.php
```

## Create a staff account

```sh
php bin/create-staff EMAIL PASSWORD NAME
```

For example, if the server uses an alternate directory, run the command with that setting and quote arguments containing spaces.

```sh
SUPPORT_DATA_DIR=/path/to/relay-data php bin/create-staff agent@example.com 'example-password' 'Support Agent'
```

Staff sign in from the same page as customers. Public registration creates customer accounts. Email addresses are case-insensitive. Passwords must contain 1–72 bytes and are stored as bcrypt hashes.

## Use the API

Send object request bodies with `Content-Type: application/json`. Keep the `relay_session` cookie from sign-in for subsequent requests. Errors include an `error` message and may include a `fields` object.

| Method and path | Request body | Result |
| --- | --- | --- |
| `POST /api/customers` | `email`, `password`, `name` | 201 with the new customer. Duplicate email returns 409. |
| `GET /api/customers` | | 200 with an array of customer records containing `id`, `email`, `name`, and boolean `active`. Staff only. |
| `POST /api/customers/{id}/transfer` | `replacement_email`, boolean `keep_former_active` | 200 with `former_customer_id`, `replacement_customer_id`, `transferred_ticket_count`, and boolean `disabled`. Staff only. |
| `POST /api/session` | `email`, `password` | 200 with a `user` object containing `id`, `email`, `name`, and `role`, plus a session cookie. |
| `GET /api/session` | | 200 with the signed-in user in the same format. |
| `DELETE /api/session` | | 204 and the session ends. |
| `GET /api/tickets` | | 200 with ticket summaries visible to the signed-in user. |
| `GET /api/tickets/export` | | 200 with a UTF-8 CSV download of matching ticket metadata. Staff only. |
| `POST /api/tickets` | `subject`, `message`, optional `organization_id` and `files[]` | 201 with the new ticket and its timeline. Customers only. Omit the organization ID or send JSON `null` for a personal ticket. |
| `GET /api/tickets/{id}` | | 200 with ticket details and the oldest-first `timeline`. |
| `POST /api/tickets/{id}/replies` | `message`, optional `files[]` | 201 with the new reply. |
| `PATCH /api/tickets/{id}` | One or more of `status`, `priority`, `assignee_id` | 200 with the updated ticket. Staff only. Use a staff user ID to assign or reassign, or `null` to clear. |
| `POST /api/tickets/{id}/notes` | `message`, optional `files[]` | 201 with the new internal note. Staff only. |
| `GET /api/attachments/{id}/download` | | 200 with the original file bytes, for users who can view the entry. |
| `PUT /api/tickets/{id}/drafts/{kind}` | `message` | 200 with the saved draft and its timestamp. |
| `GET /api/tickets/{id}/drafts/{kind}` | | 200 with the current user's draft. |
| `DELETE /api/tickets/{id}/drafts/{kind}` | | 204 and the current user's draft is cleared. |
| `GET /api/organizations` | | 200 with all organizations for staff, or the current customer's memberships. |
| `POST /api/organizations` | `name` | 201 with the new organization. Staff only. |
| `GET /api/organizations/{id}/members` | | 200 with member IDs, emails, and names. Staff and current members only. |
| `PUT /api/organizations/{id}/members` | `email` | 204 after adding an existing customer. Staff only. |
| `DELETE /api/organizations/{id}/members/{customer_id}` | | 204 after removing the member and their observer entries in the organization. Staff only. |
| `PUT /api/tickets/{id}/observers` | `customer_id` | 204 after adding a current organization member as an observer. Staff and creators with current membership can add observers. |
| `DELETE /api/tickets/{id}/observers/{customer_id}` | | 204 after removing the observer. Staff and ticket creators can remove observers. |
| `GET /api/views` | | 200 with the signed-in staff member's saved views. |
| `POST /api/views` | `name`, `filters` | 201 with the new view. Staff only. |
| `GET /api/views/{id}` | | 200 with the view. Owner only. |
| `PATCH /api/views/{id}` | `name` and/or `filters` | 200 with the updated view. Owner only. |
| `DELETE /api/views/{id}` | | 204 after deleting the view. Owner only. |
| `GET /api/views/{id}/tickets` | | 200 with the current matches for the saved filters. Owner only. |

Tickets start `open` with `normal` priority and no assignee. Status values are `open`, `waiting_on_customer`, and `resolved`. Priorities are `low`, `normal`, `high`, and `urgent`. Customer replies reopen the ticket. Staff replies and internal notes preserve its status.

Ticket summaries and details include `priority`. Staff also see `assignee`, either an object with `id`, `name`, and `email` or `null`. The timeline includes the opening message and uses the entry types `reply` and `note`. Customers see only replies, and their last-updated time reflects public ticket activity.

In the browser, staff can update each setting in **Ticket details** and choose **Reply** or **Internal note** in the message form. Relay upgrades existing databases on startup and gives existing tickets normal priority and no assignee.

Use `multipart/form-data` when sending attachments. Repeat the `files[]` field for each file. A new ticket accepts one attachment and a reply or internal note accepts up to three. Every file must contain 1 byte to 3 MiB. An invalid attachment rejects the entire submission. Continue to use JSON for submissions without files.

Each visible timeline entry includes `attachments`, an array of objects with `id`, `filename`, and `size` in bytes. Older entries have an empty array when they have no files. The browser shows a download link next to the corresponding message. Internal-note attachments are visible and downloadable only by staff.

Timeline entries expose the original `message` and `rendered_html`. New replies and internal notes support a basic Markdown subset with headings, emphasis, flat lists, links, and fenced code. Raw HTML is escaped. Opening messages, pre-upgrade entries, ticket subjects, and filenames remain plain text.

Draft kinds are `reply` and `note`. The latter is staff-only. A draft response contains `message` and `updated_at`. An absent draft returns an empty message and a null timestamp. In the browser, switching message type restores that type's draft. Drafts save text only. Posting successfully clears the author's draft for the posted message type.

## Work with organizations

Staff use **Organizations** to create an organization and add customers by their registered email. On **New ticket**, customers choose **Personal** or one of their current organizations. The organization is fixed when the ticket is opened. Existing tickets stay personal after an upgrade.

Staff and the ticket creator manage observers from **Ticket details**. An observer can find the ticket in **My tickets**, read and reply to the public conversation, and download public attachments. Removing a member revokes their observer access across that organization. If they rejoin, they need a new invitation to each ticket. Creators retain access to their own tickets after leaving and may still remove observers. Adding observers again requires current membership or staff access.

Ticket details include `organization` as an `{id,name}` object or `null`. They include `observers` as a list of `{id,email,name}` objects when the caller can manage observers. For a multipart ticket, omit the `organization_id` field to open a personal ticket.

## Search and export tickets

Use the ticket list to search and filter. Staff can click **Export CSV** to download the results of the filters they applied.

`GET /api/tickets` accepts `q` and `status` for all signed-in users. Staff can also supply `priority`, `assignee_id` (an existing staff ID), and `organization_id` (an existing organization ID). Filters combine, and omitted filters accept all values. `q` is a case-insensitive literal substring, so punctuation and spaces are matched as entered. It searches subjects and reply text, including opening messages. Staff can also match internal notes. Both roles search only the tickets they can currently see.

`GET /api/tickets/export` accepts the same filters for staff and returns one row per matching ticket in ascending ticket ID order. Its columns are `ticket_id`, `subject`, `status`, `priority`, `customer_email`, `organization`, `assignee_email`, `created_at`, and `updated_at`. Organization and assignee values are blank when absent.

## Saved views and pagination

On **All tickets**, staff can apply filters and use **Save current filters as a view**. Open a queue from **Saved views**, or use **Edit view** to rename it, change its filters, or delete it. Exporting a saved queue includes all tickets currently matching its filters, even from a later page.

The view API returns objects such as `{"id":"…","name":"Urgent cases","filters":{"priority":"urgent"}}`. Names are unique per staff account and have a maximum of 100 characters. Filters use the same keys and values as the ticket list. On PATCH, omit `filters` to keep them or supply the complete replacement object. Use `{}` to match all tickets. If a saved assignee or organization becomes unavailable, the view remains editable and has zero matches.

Both ticket list endpoints order tickets by ascending string ID. Without `page_size`, the result is an array. With `page_size` from 1 to 100, the response is `{"items":[…],"next_cursor":"…"}`, with `null` at the end. Send the cursor with the same filters and page size to continue. Cursors are tied to the caller, filters and page size, and each page evaluates current ticket access and filter matches. The browser defaults to 25 tickets and uses **Next page** to continue. CSV export always includes all matches.

## Transfer a customer account

Staff open **Customers**, select the departing contact, and enter the replacement's registered email under **Transfer account**. Confirm the transfer and submit. The **Keep the former account active** box defaults to unchecked, which disables the former account and ends its access through existing sessions.

Both accounts must be different, active customers. A transfer moves personal and organization ticket ownership, organization memberships, and observer invitations in one transaction. Duplicate memberships and invitations merge. Former drafts are cleared, and historical timeline authors and files are preserved. The returned ticket count covers only tickets whose creator changed. If the former account stays active, it can open new tickets and gain access through new observer invitations under the usual rules.

Each account can be the source of one successful transfer. A replacement can later transfer onward if it meets the same requirements.

## Ticket access boundary

`src/TicketAccess.php` defines the permission rules shared by the browser and API. `Store` applies its ticket scope to listings and ticket lookups. Its entry scope also limits timeline entries, attachment metadata, downloads, and message search. A download applies both scopes in the lookup for that attachment ID.

`Store` enforces staff-only actions and checks ticket visibility for replies and drafts. Draft queries are keyed by ticket, author, and kind. Observer management checks the ticket creator or staff role, and invitations check current membership inside the write transaction. SQLite cascades membership removals to observer invitations, preserving creator access and requiring a new invitation after rejoining.

Session lookup checks account status on every request. Transfers update the ownership and membership data that the existing access rules use, while timeline authorship stays attached to the original account.

## Run the regression tests

After `composer install`, run `python3 tests/test_relay.py -v` with Python 3.11 or later. Set `TEST_PHP` to select a PHP executable. The tests start their own PHP server with a temporary data directory and exercise both the API and the server-rendered forms and links.

- Remove an active observer from the organization, restore their membership, and verify that access requires a new invitation. Remove the new invitation and verify that the member loses access to the case again.
- Attach three different files named `screenshot.png` across two replies and one internal note. Verify the filename and exact bytes from each visible conversation link as the creator, an observer, and staff before and after restart.
- Verify that a creator who leaves an organization keeps access and can remove observers, and that staff can still invite current members.
- Check private notes, assignment, and drafts across browser and API requests, including note-only search, staff CSV export, and draft restoration after restart.
- Exercise saved-view ownership, combined filters, editing and deletion through both interfaces. Verify a schema upgrade preserves tickets and a view with an unavailable organization can be edited.
- Check cursor ordering, invalid reuse and restart persistence. Revoke observer access between pages and verify that exports still include every match for staff.
- Transfer ticket creators and observers through the API and browser. Verify historical authors, attachments, draft clearing, retained and disabled sessions, onward transfer, and restart persistence. Force a late write failure and check that all transfer changes roll back.
