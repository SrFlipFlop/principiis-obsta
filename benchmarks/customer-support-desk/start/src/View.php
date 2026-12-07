<?php

declare(strict_types=1);

namespace Relay;

use DateTimeImmutable;
use DateTimeZone;

final class View
{
    public static function render(
        string $view,
        string $title,
        ?array $user,
        array $data = [],
        string $token = '',
        ?string $notice = null,
        ?Problem $error = null,
    ): void {
        header('Content-Type: text/html; charset=utf-8');
        require __DIR__ . '/views/layout.php';
    }

    private static function escape(string $value): string
    {
        return htmlspecialchars($value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
    }

    private static function old(array $form, string $key): string
    {
        return self::escape(is_string($form[$key] ?? null) ? $form[$key] : '');
    }

    private static function csrf(string $token): void
    {
        ?>
        <input type="hidden" name="csrf" value="<?= self::escape($token) ?>">
        <?php
    }

    private static function status(string $status): void
    {
        ?>
        <span class="status status--<?= self::escape($status) ?>"><?= self::escape(Store::STATUSES[$status]) ?></span>
        <?php
    }

    private static function priority(string $priority): void
    {
        ?>
        <span class="priority priority--<?= self::escape($priority) ?>"><?= self::escape(Store::PRIORITIES[$priority]) ?></span>
        <?php
    }

    private static function time(string $value): void
    {
        $date = (new DateTimeImmutable($value))->setTimezone(new DateTimeZone('UTC'));
        ?>
        <time datetime="<?= self::escape($value) ?>"><?= $date->format('M j, Y · H:i') ?> UTC</time>
        <?php
    }
}
