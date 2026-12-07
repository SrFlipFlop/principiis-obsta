<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title><?= self::escape($title) ?> · Relay Support</title>
    <link rel="stylesheet" href="/app.css">
    <?php if ($view === 'ticket'): ?>
        <script src="/drafts.js" defer></script>
    <?php endif; ?>
</head>
<body class="<?= $user ? 'workspace' : 'guest' ?>">
<a class="skip" href="#main">Skip to content</a>
<?php if ($user): ?>
    <aside class="rail">
        <a class="brand" href="/tickets"><span class="mark" aria-hidden="true"></span>Relay <span class="brand-suffix">Support</span></a>
        <nav class="navigation" aria-label="Main navigation">
            <a href="/tickets" <?= $view === 'tickets' && $data['queue'] === null ? 'aria-current="page"' : '' ?>><span class="nav-icon" aria-hidden="true">▤</span><?= $user['role'] === 'staff' ? 'All tickets' : 'My tickets' ?></a>
            <?php if ($user['role'] === 'customer'): ?>
                <a href="/tickets/new" <?= $view === 'new' ? 'aria-current="page"' : '' ?>><span class="nav-icon" aria-hidden="true">+</span>New ticket</a>
            <?php else: ?>
                <a href="/organizations" <?= in_array($view, ['organizations', 'organization'], true) ? 'aria-current="page"' : '' ?>><span class="nav-icon" aria-hidden="true">▦</span>Organizations</a>
                <a href="/customers" <?= in_array($view, ['customers', 'customer'], true) ? 'aria-current="page"' : '' ?>><span class="nav-icon" aria-hidden="true">◎</span>Customers</a>
            <?php endif; ?>
        </nav>
        <div class="rail-account">
            <div class="account-name"><?= self::escape($user['name']) ?></div>
            <div class="account-role"><?= $user['role'] === 'staff' ? 'Support staff' : 'Customer' ?></div>
            <form method="post" action="/logout">
                <?php self::csrf($token); ?>
                <button class="sign-out" type="submit">Sign out</button>
            </form>
        </div>
    </aside>
<?php else: ?>
    <header class="guest-header">
        <div class="guest-header-inner">
            <a class="brand" href="/"><span class="mark" aria-hidden="true"></span>Relay <span class="brand-suffix">Support</span></a>
            <nav aria-label="Account navigation">
                <?php if ($view === 'account' && $data['register']): ?>
                    <a class="button button--secondary" href="/login">Sign in</a>
                <?php else: ?>
                    <a class="button button--secondary" href="/register">Create account</a>
                <?php endif; ?>
            </nav>
        </div>
    </header>
<?php endif; ?>
<main id="main" class="<?= $user ? 'main' : 'guest-main' ?>" tabindex="-1">
    <?php if ($notice !== null): ?>
        <div class="flash flash--success" role="status"><?= self::escape($notice) ?></div>
    <?php endif; ?>
    <?php if ($error !== null): ?>
        <div class="flash flash--error" role="alert"><?= self::escape($error->getMessage()) ?></div>
    <?php endif; ?>
    <?php require __DIR__ . '/' . $view . '.php'; ?>
</main>
</body>
</html>
