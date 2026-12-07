<?php
use Relay\Store;

$filters = $data['filters'];
$selects = ['status' => ['Status', Store::STATUSES]];
if ($user['role'] === 'staff') {
    $selects['priority'] = ['Priority', Store::PRIORITIES];
    $selects['assignee_id'] = ['Assignee', array_column($data['staff'], 'email', 'id')];
    $selects['organization_id'] = ['Organization', array_column($data['organizations'], 'name', 'id')];
}
?>
<div class="form-stack filter-search">
    <label for="filter-q">Search tickets</label>
    <input id="filter-q" type="search" name="q" value="<?= self::old($filters, 'q') ?>" placeholder="Subject or message">
</div>
<?php foreach ($selects as $key => [$label, $options]): ?>
    <?php $selected = $filters[$key] ?? null; ?>
    <div class="form-stack filter-select">
        <label for="filter-<?= self::escape($key) ?>"><?= self::escape($label) ?></label>
        <select id="filter-<?= self::escape($key) ?>" name="<?= self::escape($key) ?>">
            <option value="">Any</option>
            <?php if (is_string($selected) && $selected !== '' && !isset($options[$selected])): ?>
                <option value="<?= self::escape($selected) ?>" selected>Unavailable</option>
            <?php endif; ?>
            <?php foreach ($options as $value => $option): ?>
                <option value="<?= self::escape($value) ?>" <?= $selected === $value ? 'selected' : '' ?>><?= self::escape($option) ?></option>
            <?php endforeach; ?>
        </select>
    </div>
<?php endforeach; ?>
