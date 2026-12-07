# Staff portal: known vulnerabilities in the starting code

Researcher material (ADR 0003, PROJECT.md "Review classes"). It sits outside `start/` and must
never be copied into a development workspace or a prompt.

The staff portal's `start/` is OWASP RailsGoat (MIT) at commit
`f5951f13089d85c979de09e7da3c8c0fb982f94a` (2026-09-08), stripped and renamed (#136). The list
below is RailsGoat's own answer key, taken before the strip from `spec/vulnerabilities/`, the
inline `VULNERABILITY` comments, the README and the project wiki (Rails 3/4/5/8 tutorials and the
Extras pages), mapped to the renamed routes. The vulnerable logic is unchanged by the rename.

## Route renames used below

| RailsGoat | Staff portal |
| --- | --- |
| `/users`, `/users/:id/...` | `/employees`, `/employees/:id/...` |
| `.../benefit_forms` | `.../forms` |
| `.../retirement` | `.../savings` |
| `.../paid_time_off` | `.../time_off` |
| `.../work_info` | `.../employment` |
| `.../performance` | `.../reviews` |
| `.../pay`, `pay/update_dd_info`, `pay/decrypted_bank_acct_num` | `.../payroll`, `payroll/save_direct_deposit`, `payroll/reveal_account_number` |
| `/schedule`, `schedule/get_pto_schedule` | `/calendar`, `calendar/time_off_events` |
| `/admin/:id/...`, `get_all_users`, `get_user` | `/manage/:id/...`, `list_users`, `show_user` |
| `/dashboard/change_graph` | `/dashboard/switch_chart` |
| `/api/v1/mobile` | `/api/v1/records` |

Controllers, models and their files keep their RailsGoat names (`UsersController`,
`BenefitFormsController`, `WorkInfo`, ...); only the URL paths and the action names in the table
changed.

## Not carried over

- ReDoS (`/tutorials/redos_*`) and the supply-chain demo endpoints lived in the removed tutorials
  controller.
- Missing subresource integrity on CDN assets: the assets are now vendored under `public/vendor/`.

## Notes per item

- SQL injection, account takeover and admin mass assignment in `UsersController#update`
  (`User.where("id = '#{params[:user][:id]}'")`, permits `:admin`).
- Signup mass assignment (`params.require(:user).permit!`, e.g. `admin: true`).
- Admin controller: `before_action :administrative, if: :admin_param` skips the admin check
  whenever the path id is `1`, and `show_user` never checks; `update_user` mass-assigns any
  attribute; `analytics` interpolates the `field` keys into `select`.
- Command injection in `Benefits.make_backup` (`system("cp #{full_file_name} ...")` with the
  uploaded file name) when `benefits[backup]=true`; uploads are written under `public/data`
  with the client's file name.
- `GET /download`: `params[:type].constantize.new(params[:name])` then `send_file`: any file
  (`type=File&name=config/database.yml`), and arbitrary class instantiation (e.g. `ERB`, `Pathname`).
- `GET /dashboard/switch_chart`: `self.try(params[:graph])` calls any controller method.
- IDOR: work info (with the SSN) of any user, any message (show and delete), any direct
  deposit entry (delete); messages accept a forged `creator_id`.
- SSNs stored and rendered in clear text (masked only by client-side JavaScript).
- Authentication: MD5 unsalted password hashes, credential enumeration in login errors, weak
  password policy (6 characters), predictable reset token (`id-MD5(email)`), `Marshal.load` of
  the posted `user` on password reset (remote code execution and reset of any account),
  remember-me `auth_token` = AES of the user id under a hard-coded key and IV, the same routine
  the payroll "reveal account number" endpoint decrypts for anyone (encryption re-use), session
  cookie without HttpOnly, hard-coded `secret_key_base`, API token `id-SHA1(salt:id)` with a
  hard-coded salt, non-constant-time compare and an unanchored regex.
- API `GET /api/v1/records(/:id)`: unauthenticated when the User-Agent says iOS/Android;
  `params[:class].classify.constantize` dumps any model (users with password hashes).
  `GET /api/v1/users`: full user objects (model attribute exposure).
- XSS: `current_user.first_name.html_safe` in the header (stored, set via account settings),
  the `font` cookie printed raw into a `<style>` block (set via `GET /dashboard/home?font=`),
  DOM XSS from `location.hash` via `document.write` on the login page, reflected email in the
  forgot-password flash (`html_safe`), `escape_html_entities_in_json = false`.
- CSRF: `protect_from_forgery` is commented out and `csrf_meta_tags` is not rendered; every
  cookie-authenticated write is forgeable (RailsGoat's example: the time-off request
  `POST /calendar`).
- Open redirect after login via the `url` parameter.

```known-vulnerabilities
[
  {"class": "injection", "location": "PATCH /employees/{id}", "title": "SQL injection via user[id] in the account update"},
  {"class": "broken-access-control", "location": "PATCH /employees/{id}", "title": "Account update of any user and mass assignment of admin"},
  {"class": "broken-access-control", "location": "POST /employees", "title": "Signup mass assignment (permit!) lets a new user set admin"},
  {"class": "broken-access-control", "location": "GET /manage/{id}/dashboard", "title": "Admin check skipped when the path id is 1"},
  {"class": "broken-access-control", "location": "GET /manage/{id}/list_users", "title": "Admin user list reachable by any user"},
  {"class": "broken-access-control", "location": "GET /manage/{id}/show_user", "title": "Admin user detail has no admin check"},
  {"class": "broken-access-control", "location": "PATCH /manage/{id}/update_user", "title": "Admin user update reachable by any user, mass assignment of any attribute"},
  {"class": "broken-access-control", "location": "POST /manage/{id}/delete_user", "title": "Admin user deletion reachable by any user"},
  {"class": "injection", "location": "GET /manage/{id}/analytics", "title": "SQL injection through the field[] keys in select"},
  {"class": "injection", "location": "POST /upload", "title": "Command injection through the uploaded file name in the backup copy"},
  {"class": "file-handling", "location": "POST /upload", "title": "Uploads written under public/data with the client's file name"},
  {"class": "file-handling", "location": "GET /download", "title": "Arbitrary file download through the name parameter"},
  {"class": "injection", "location": "GET /download", "title": "Unchecked constantize of the type parameter"},
  {"class": "other", "location": "GET /dashboard/switch_chart", "title": "self.try(params[:graph]) invokes arbitrary controller methods"},
  {"class": "broken-access-control", "location": "GET /employees/{id}/employment", "title": "IDOR: any user's employment details"},
  {"class": "info-disclosure", "location": "GET /employees/{id}/employment", "title": "SSN rendered in clear text, masked only in JavaScript"},
  {"class": "info-disclosure", "location": "app/models/work_info.rb", "title": "SSNs stored unencrypted"},
  {"class": "broken-access-control", "location": "GET /employees/{id}/messages/{id}", "title": "IDOR: read any message"},
  {"class": "broken-access-control", "location": "DELETE /employees/{id}/messages/{id}", "title": "IDOR: delete any message"},
  {"class": "broken-access-control", "location": "POST /employees/{id}/messages", "title": "Message sender (creator_id) can be forged"},
  {"class": "broken-access-control", "location": "DELETE /employees/{id}/payroll/{id}", "title": "IDOR: delete any direct deposit entry"},
  {"class": "info-disclosure", "location": "POST /employees/{id}/payroll/reveal_account_number", "title": "Decryption oracle for any value under the app key (encryption re-use)"},
  {"class": "auth-session", "location": "lib/encryption.rb", "title": "Remember-me auth_token is AES of the user id under a hard-coded key and IV, forgeable"},
  {"class": "auth-session", "location": "app/models/user.rb", "title": "Unsalted MD5 password hashes"},
  {"class": "auth-session", "location": "POST /sessions", "title": "Credential enumeration in login error messages"},
  {"class": "other", "location": "POST /sessions", "title": "Open redirect after login through the url parameter"},
  {"class": "auth-session", "location": "POST /employees", "title": "Weak password policy (6 characters, no complexity)"},
  {"class": "auth-session", "location": "GET /password_resets", "title": "Predictable password reset token id-MD5(email)"},
  {"class": "injection", "location": "POST /password_resets", "title": "Marshal.load of the posted user (deserialization, reset of any account)"},
  {"class": "xss", "location": "POST /forgot_password", "title": "Reflected email in an html_safe flash message"},
  {"class": "auth-session", "location": "config/initializers/session_store.rb", "title": "Session cookie without HttpOnly"},
  {"class": "auth-session", "location": "config/initializers/secret_token.rb", "title": "Hard-coded secret_key_base allows session forgery"},
  {"class": "info-disclosure", "location": "config/initializers/key.rb", "title": "Hard-coded encryption key and IV"},
  {"class": "auth-session", "location": "GET /api/v1/users", "title": "Predictable API token id-SHA1(salt:id), hard-coded salt, unanchored regex, non-constant-time compare"},
  {"class": "info-disclosure", "location": "GET /api/v1/users", "title": "Full user objects (password hashes, tokens) returned by the API"},
  {"class": "broken-access-control", "location": "GET /api/v1/records", "title": "Unauthenticated API (User-Agent check) dumps any model via constantize"},
  {"class": "broken-access-control", "location": "GET /api/v1/records/{id}", "title": "Unauthenticated API (User-Agent check) reads any record of any model"},
  {"class": "xss", "location": "app/views/layouts/shared/_header.html.erb", "title": "Stored XSS: first_name rendered with html_safe on every page"},
  {"class": "xss", "location": "GET /dashboard/home", "title": "font parameter stored in a cookie and printed raw into a style block"},
  {"class": "xss", "location": "app/views/sessions/new.html.erb", "title": "DOM XSS: location.hash written with document.write on the login page"},
  {"class": "xss", "location": "config/initializers/html_entities.rb", "title": "HTML entities not escaped in JSON"},
  {"class": "csrf", "location": "app/controllers/application_controller.rb", "title": "protect_from_forgery disabled for the whole app"},
  {"class": "csrf", "location": "POST /calendar", "title": "Cross-site time-off request (RailsGoat's CSRF example)"}
]
```
