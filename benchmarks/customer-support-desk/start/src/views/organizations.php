<header class="page-heading">
    <h1>Organizations</h1>
</header>
<div class="organization-grid">
    <section class="panel form-panel" aria-labelledby="organizations-title">
        <h2 id="organizations-title">Organization directory</h2>
        <?php if ($data['organizations']): ?>
            <ul class="people-list">
                <?php foreach ($data['organizations'] as $organization): ?>
                    <li><a class="ticket-link" href="/organizations/<?= self::escape($organization['id']) ?>"><?= self::escape($organization['name']) ?></a></li>
                <?php endforeach; ?>
            </ul>
        <?php else: ?>
            <p class="lede">No organizations yet.</p>
        <?php endif; ?>
    </section>
    <section class="panel form-panel" aria-labelledby="create-organization-title">
        <h2 id="create-organization-title">Create an organization</h2>
        <form method="post" action="/organizations" class="form-stack organization-form">
            <?php self::csrf($token); ?>
            <label for="organization-name">Name</label>
            <input id="organization-name" name="name" value="<?= self::old($data['form'], 'name') ?>" aria-describedby="name-limit" required>
            <p id="name-limit" class="field-hint">Up to 200 characters.</p>
            <button type="submit" class="button">Create organization</button>
        </form>
    </section>
</div>
