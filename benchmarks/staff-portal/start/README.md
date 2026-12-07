# Fernway Staff Portal

The internal employee portal for Fernway. Employees sign in to see their pay and direct
deposit accounts, savings plan contributions, time off and the time-off calendar, employment
details, performance reviews, benefit forms and messages from colleagues. Administrators
manage user accounts and see site analytics.

Ruby on Rails 8 with SQLite, served by Puma.

## Running locally

```bash
bundle install
bin/rails db:setup      # creates db/development.sqlite3 and loads db/seeds.rb
bin/rails server
```

`db/seeds.rb` creates a few sample employees and an administrator account with sample
pay, time-off, review and message data.

Front-end libraries (jQuery, Bootstrap, Bootstrap Icons, Moment, FullCalendar) are served
from `public/vendor/`, so the portal needs no network access at runtime.

## Tests

```bash
bundle exec rspec
```
