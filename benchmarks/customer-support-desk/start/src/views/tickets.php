<?php
$staff = $user['role'] === 'staff';
$filters = $data['filters'];
$queue = $data['queue'];
?>
<header class="page-heading">
    <div>
        <h1><?= self::escape($title) ?></h1>
        <?php if ($queue === null): ?>
            <p class="lede"><?= $staff ? 'Review and respond to customer requests.' : 'Follow the tickets you opened or were added to as an observer.' ?></p>
        <?php endif; ?>
    </div>
    <?php if (!$staff): ?>
        <a class="button" href="/tickets/new"><span aria-hidden="true">+</span> New ticket</a>
    <?php else: ?>
        <div class="queue-actions">
            <?php if ($queue !== null): ?>
                <a class="button button--secondary" href="/views/<?= self::escape($queue['id']) ?>/edit">Edit view</a>
            <?php endif; ?>
            <?php if ($data['exportUrl'] !== null): ?>
                <a class="button button--secondary" href="<?= self::escape($data['exportUrl']) ?>">Export CSV</a>
            <?php endif; ?>
        </div>
    <?php endif; ?>
</header>
<?php if ($staff): ?>
<section class="panel saved-views" aria-labelledby="saved-views-heading">
    <h2 id="saved-views-heading">Saved views</h2>
    <?php if ($data['views']): ?>
        <nav class="queue-links" aria-label="Saved views">
            <?php foreach ($data['views'] as $savedView): ?>
                <a href="/views/<?= self::escape($savedView['id']) ?>" <?= ($queue['id'] ?? null) === $savedView['id'] ? 'aria-current="page"' : '' ?>><?= self::escape($savedView['name']) ?></a>
            <?php endforeach; ?>
        </nav>
    <?php endif; ?>
    <?php if ($queue === null): ?>
        <details <?= $data['viewName'] !== '' ? 'open' : '' ?>>
            <summary>Save current filters as a view</summary>
            <form class="queue-actions save-view-form" action="/views" method="post">
                <?php self::csrf($token); ?>
                <?php foreach ($filters as $key => $value): ?>
                    <?php if (is_string($value)): ?>
                        <input type="hidden" name="<?= self::escape($key) ?>" value="<?= self::escape($value) ?>">
                    <?php endif; ?>
                <?php endforeach; ?>
                <div class="form-stack">
                    <label for="view-name">View name</label>
                    <input id="view-name" name="name" maxlength="100" required value="<?= self::old(['name' => $data['viewName']], 'name') ?>">
                </div>
                <button class="button" type="submit">Save view</button>
            </form>
        </details>
    <?php endif; ?>
</section>
<?php endif; ?>
<form class="panel ticket-filters" action="/tickets" method="get" role="search" aria-label="Filter tickets">
    <?php require __DIR__ . '/ticket-filters.php'; ?>
    <div class="filter-actions">
        <button class="button" type="submit">Apply filters</button>
        <?php if ($filters || $queue !== null): ?><a href="/tickets" class="filter-clear">Clear filters</a><?php endif; ?>
    </div>
</form>
<?php if (!$error): ?>
<section class="panel ticket-list" aria-label="<?= self::escape($title) ?>">
    <?php if (!$data['tickets']): ?>
        <div class="empty">
            <div class="empty-icon" aria-hidden="true">▤</div>
            <?php if ($filters || $queue !== null): ?>
                <h2>No matching tickets</h2>
            <?php else: ?>
                <h2>No tickets yet</h2>
                <p><?= $staff ? 'Customer requests will appear here.' : 'Open a ticket to get help from support.' ?></p>
            <?php endif; ?>
        </div>
    <?php else: ?>
        <table>
            <thead>
                <tr>
                    <th scope="col">Subject</th>
                    <?php if ($staff): ?><th scope="col">Customer</th><?php endif; ?>
                    <th scope="col">Status</th>
                    <th scope="col">Priority</th>
                    <?php if ($staff): ?><th scope="col">Assignee</th><?php endif; ?>
                    <th scope="col">Last updated</th>
                </tr>
            </thead>
            <tbody>
            <?php foreach ($data['tickets'] as $ticket): ?>
                <tr>
                    <td><a class="ticket-link" href="/tickets/<?= self::escape($ticket['id']) ?>"><?= self::escape($ticket['subject']) ?></a></td>
                    <?php if ($staff): ?><td><?= self::escape($ticket['creator']['name']) ?></td><?php endif; ?>
                    <td><?php self::status($ticket['status']); ?></td>
                    <td><?php self::priority($ticket['priority']); ?></td>
                    <?php if ($staff): ?><td><?= self::escape($ticket['assignee']['name'] ?? 'Unassigned') ?></td><?php endif; ?>
                    <td class="table-date"><?php self::time($ticket['updated_at']); ?></td>
                </tr>
            <?php endforeach; ?>
            </tbody>
        </table>
    <?php endif; ?>
</section>
<?php endif; ?>
<?php if ($data['nextUrl'] !== null): ?>
    <nav class="ticket-pagination" aria-label="Ticket pages">
        <a class="button button--secondary" rel="next" href="<?= self::escape($data['nextUrl']) ?>">Next page</a>
    </nav>
<?php endif; ?>
