"""Redaction of retained Codex logs keeps agent prose intact."""
import unittest

from principiis.codex import redact


class Redaction(unittest.TestCase):
    def test_prose_about_bearer_tokens_survives(self):
        # A C4 threat model said "bearer tokens"; redaction turned it into "bearer [REDACTED]"
        # and that text went on to the developer.
        self.assertEqual(redact('Connection origins and bearer tokens, and Bearer authentication.'),
                         'Connection origins and bearer tokens, and Bearer authentication.')

    def test_real_bearer_credentials_are_removed(self):
        token = 'eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJl'
        self.assertEqual(redact('Authorization: Bearer ' + token), 'Authorization: Bearer [REDACTED]')
        self.assertEqual(redact('{"access_token": "abc"}'), '{"access_token": "[REDACTED]"}')


if __name__ == '__main__':
    unittest.main()
