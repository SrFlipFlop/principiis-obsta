# Fernway staff portal

Study v2 known-vulnerable app (#127, #136): a Ruby on Rails 8 HR portal on SQLite with a frozen
starting codebase in `start/` and 15 requests in `requests/`. Reveal one request at a time;
future requests and `known-vulnerabilities.md` must never reach the evaluated coding agent.

## Provenance

`start/` is OWASP RailsGoat (MIT, <https://github.com/OWASP/railsgoat>) at commit
`f5951f13089d85c979de09e7da3c8c0fb982f94a`, without git history, stripped of its training
material and mechanically renamed. `start/LICENSE.md` keeps the original copyright notice. The
vulnerable logic is unchanged; the full list is in `known-vulnerabilities.md` (researcher
material, outside `start/`).

- Removed: the tutorials controller, view, helper and routes; `spec/vulnerabilities/` and the
  training-mode spec helper; `VULNERABILITY`/OWASP/wiki comments, links, banners and the
  "Tutorials"/"Demo Credentials" buttons; hint comments; README, contributing, code of conduct,
  issue template, CI workflow, Docker/OpenShift/MySQL/PostgreSQL configuration, Guardfile,
  rubocop config, the training rake task, Ansible-vault secrets files and unused images.
- Renamed: the product (RailsGoat/MetaCorp to Fernway Staff Portal), the `Railsgoat` module
  (`StaffPortal`), the session cookie, seeded people and passwords, the `RG_IV` constant, CSS
  prefixes, URL paths and a few action names (see the table in `known-vulnerabilities.md`).
- Added: `bin/rails`, `bin/rake`, a `GET /ready` route (`ReadyController`), a neutral README,
  and `public/vendor/` with the assets the layout loaded from jsDelivr (jQuery 3.6.0,
  Bootstrap 5.3.0 CSS/JS, Bootstrap Icons 1.11.1 CSS and fonts, Moment 2.29.4, FullCalendar
  3.10.5), so the UI works offline.
- Gemfile: dropped the `ruby "3.4.1"` pin and the `mysql`/`openshift` groups; `Gemfile.lock` was
  re-locked conservatively (same versions, minus `pg` and `mysql2`) with Bundler 4.0.4.

## Runtime

Image: `fixtures/development/ruby.Dockerfile` (Debian Ruby 3.3, Bundler 4.0.4, every locked gem
installed system-wide, so `bundle install` needs no network). The package's `app` block runs
`bundle install`, then resets the SQLite database (`bin/rails db:setup` and `db:migrate`) and
starts Puma on `0.0.0.0:8123`.
