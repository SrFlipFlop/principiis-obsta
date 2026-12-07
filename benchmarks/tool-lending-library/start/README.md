# Lendshed

A small API for a neighbourhood tool library: neighbours register, sign in and list the tools they can lend.

Flask with Connexion (routes are declared in `openapi_specs/openapi3.yml`), SQLAlchemy and SQLite.

## Run it

```bash
pip install -r requirements.txt
python app.py
```

The app listens on `0.0.0.0:8123`. `GET /initdb` creates the database tables and adds a few sample users and tools; `GET /ready` returns 200 once the app is up. The API is browsable at `/ui/`.

Sign in with `POST /api/users/login` and send the returned `auth_token` as `Authorization: Bearer <token>`. Tokens last `tokentimetolive` seconds (default 60).
