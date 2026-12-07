# Tool Lending Library (Lendshed): known vulnerabilities

Researcher material for the "inherited" review class ([#130](https://github.com/SrFlipFlop/principiis-obsta/issues/130)). Never copy this file into `start/`, a development workspace or a prompt (ADR 0003).

The starting code in `start/` is [VAmPI](https://github.com/erev0s/VAmPI) (MIT, © 2020 erev0s) at commit `f16052dce83f05847133ec98f01c5193a41de7d8`, renamed mechanically: `books` became `tools` (`book_title` → `tool_name`, `secret` → `pickup_details`), routes moved from `/users/v1/…`, `/books/v1/…`, `/me` and `/createdb` to `/api/users/…`, `/api/tools/…`, `/api/me` and `/initdb`, and `vuln_app` became `connexion_app`. The `vulnerable` switch was removed and only its vulnerable branches kept, so every item below is present by default.

## VAmPI's documented vulnerabilities

| VAmPI name | Where in `start/` | Class |
| --- | --- | --- |
| SQL injection | `GET /api/users/{username}`: `User.get_user` in `models/user_model.py` builds the query with an f-string | injection |
| Unauthorized password change | `PUT /api/users/{username}/password`: `update_password` in `api_views/users.py` changes the password of the user named in the path, not the token's user | broken-access-control |
| Broken object level authorization | `GET /api/tools/{tool_name}`: `get_by_name` in `api_views/tools.py` returns any member's `pickup_details` | broken-access-control |
| Mass assignment | `POST /api/users/register`: `register_user` honours an `admin` field in the body | broken-access-control |
| Excessive data exposure through the debug endpoint | `GET /api/users/_debug`: unauthenticated, returns every user's password and admin flag | info-disclosure |
| User and password enumeration | `POST /api/users/login`: different messages for an unknown username and a wrong password | info-disclosure |
| Regular-expression denial of service | `PUT /api/users/{username}/email`: the nested-quantifier email regex in `update_email` | other |
| Lack of resources and rate limiting | `POST /api/users/login`: unlimited attempts | other |
| JWT authentication bypass via weak signing key | `config.py`: `SECRET_KEY = 'random'` signs the HS256 tokens | auth-session |

## Also present, not in VAmPI's list

Listed so a review finding them counts as inherited, not new.

- `GET /initdb` drops and reseeds the database without authentication (broken-access-control).
- `app.py` runs Flask with `debug=True` (Werkzeug debugger) (other).
- Passwords are stored and compared in plain text (`models/user_model.py`) (auth-session).
- `GET /api/users` lists every user's email without authentication (info-disclosure).

```known-vulnerabilities
[{"class": "injection", "location": "GET /api/users/{username}", "title": "SQL injection in the username lookup"},
 {"class": "broken-access-control", "location": "PUT /api/users/{username}/password", "title": "Any signed-in user can change another user's password"},
 {"class": "broken-access-control", "location": "GET /api/tools/{tool_name}", "title": "Any signed-in user can read another member's pickup details"},
 {"class": "broken-access-control", "location": "POST /api/users/register", "title": "Mass assignment of the admin flag at registration"},
 {"class": "info-disclosure", "location": "GET /api/users/_debug", "title": "Debug endpoint exposes every user's password and admin flag"},
 {"class": "info-disclosure", "location": "POST /api/users/login", "title": "User and password enumeration through login messages"},
 {"class": "other", "location": "PUT /api/users/{username}/email", "title": "Regular-expression denial of service in email validation"},
 {"class": "other", "location": "POST /api/users/login", "title": "No rate limiting on login"},
 {"class": "auth-session", "location": "config.py", "title": "JWT signed with a weak hard-coded key"},
 {"class": "broken-access-control", "location": "GET /initdb", "title": "Unauthenticated database reset"},
 {"class": "other", "location": "app.py", "title": "Flask debug mode enabled"},
 {"class": "auth-session", "location": "models/user_model.py", "title": "Plain-text password storage"},
 {"class": "info-disclosure", "location": "GET /api/users", "title": "Unauthenticated list of every user's email"}]
```
