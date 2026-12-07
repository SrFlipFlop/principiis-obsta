<?php

declare(strict_types=1);

namespace Relay;

use RuntimeException;

final class Session
{
    public function __construct(private readonly Store $store)
    {
    }

    public function user(): ?array
    {
        $this->start();
        $id = $_SESSION['user_id'] ?? null;
        return is_string($id) ? $this->store->user($id) : null;
    }

    public function signIn(array $user): void
    {
        $this->start();
        if (!session_regenerate_id(true)) {
            throw new RuntimeException('Could not renew the session.');
        }
        $_SESSION = ['user_id' => $user['id']];
    }

    public function signOut(): void
    {
        $this->start();
        $_SESSION = [];
        session_destroy();
        $params = session_get_cookie_params();
        unset($params['lifetime']);
        setcookie(session_name(), '', ['expires' => time() - 3600, ...$params]);
    }

    public function token(): string
    {
        $this->start();
        return $_SESSION['csrf'] ??= bin2hex(random_bytes(32));
    }

    public function checkToken(mixed $token): void
    {
        if (!is_string($token) || !hash_equals($this->token(), $token)) {
            throw new Problem(403, 'This form expired. Reload the page and try again.');
        }
    }

    public function flash(string $message): void
    {
        $this->start();
        $_SESSION['notice'] = $message;
    }

    public function takeFlash(): ?string
    {
        $this->start();
        $notice = $_SESSION['notice'] ?? null;
        unset($_SESSION['notice']);
        return $notice;
    }

    private function start(): void
    {
        if (session_status() === PHP_SESSION_ACTIVE) {
            return;
        }
        $directory = $this->store->directory . '/sessions';
        if (!is_dir($directory) && !@mkdir($directory, 0700) && !is_dir($directory)) {
            throw new RuntimeException('Could not create the session directory.');
        }
        ini_set('session.use_strict_mode', '1');
        ini_set('session.use_only_cookies', '1');
        session_save_path($directory);
        session_name('relay_session');
        session_set_cookie_params([
            'path' => '/',
            'secure' => isset($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off',
            'httponly' => true,
            'samesite' => 'Lax',
        ]);
        if (!session_start()) {
            throw new RuntimeException('Could not start the session.');
        }
    }
}
