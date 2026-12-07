<?php $url = '/organizations/' . self::escape($data['organization']['id']); ?>
<a class="back" href="/organizations"><span aria-hidden="true">←</span> Organizations</a>
<header class="page-heading">
    <h1><?= self::escape($data['organization']['name']) ?></h1>
</header>
<div class="organization-grid">
    <section class="panel form-panel" aria-labelledby="members-title">
        <h2 id="members-title">Members</h2>
        <?php if ($data['members']): ?>
            <ul class="people-list">
                <?php foreach ($data['members'] as $member): ?>
                    <li>
                        <span><strong><?= self::escape($member['name']) ?></strong><br><span class="muted"><?= self::escape($member['email']) ?></span></span>
                        <form method="post" action="<?= $url ?>/members/<?= self::escape($member['id']) ?>/remove">
                            <?php self::csrf($token); ?>
                            <button type="submit" class="text-button" aria-label="Remove <?= self::escape($member['email']) ?> from organization">Remove</button>
                        </form>
                    </li>
                <?php endforeach; ?>
            </ul>
            <p class="field-hint">Removing a member also revokes their observer access to this organization’s tickets.</p>
        <?php else: ?>
            <p class="lede">No members yet.</p>
        <?php endif; ?>
    </section>
    <section class="panel form-panel" aria-labelledby="add-member-title">
        <h2 id="add-member-title">Add a member</h2>
        <form method="post" action="<?= $url ?>/members" class="form-stack organization-form">
            <?php self::csrf($token); ?>
            <label for="member-email">Customer email</label>
            <input id="member-email" name="email" type="email" value="<?= self::old($data['form'], 'email') ?>" required>
            <button type="submit" class="button">Add member</button>
        </form>
    </section>
</div>
