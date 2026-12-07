<?php $path = '/views/' . self::escape($data['id']); ?>
<a class="back" href="<?= $path ?>"><span aria-hidden="true">←</span> Back to saved view</a>
<header class="page-heading"><h1><?= self::escape($title) ?></h1></header>
<form class="panel form-panel form-stack" action="<?= $path ?>/edit" method="post">
    <?php self::csrf($token); ?>
    <label for="view-name">View name</label>
    <input id="view-name" name="name" maxlength="100" required value="<?= self::old($data['form'], 'name') ?>">
    <div class="ticket-filters edit-view-filters">
        <?php require __DIR__ . '/ticket-filters.php'; ?>
    </div>
    <button class="button" type="submit">Save changes</button>
</form>
<form class="view-delete" action="<?= $path ?>/delete" method="post">
    <?php self::csrf($token); ?>
    <button class="button button--secondary" type="submit">Delete view</button>
</form>
