<a class="back" href="/tickets"><span aria-hidden="true">←</span> My tickets</a>
<header class="page-heading">
    <div>
        <h1>New ticket</h1>
        <p class="lede">Tell us what you need help with.</p>
    </div>
</header>
<section class="panel form-panel">
    <form method="post" enctype="multipart/form-data" action="/tickets/new" class="form-stack">
        <?php self::csrf($token); ?>
        <label for="subject">Subject</label>
        <input id="subject" name="subject" value="<?= self::old($data['form'], 'subject') ?>" aria-describedby="subject-limit" required>
        <p id="subject-limit" class="field-hint">Up to 200 characters.</p>
        <label for="organization_id">Organization</label>
        <select id="organization_id" name="organization_id">
            <option value="">Personal</option>
            <?php foreach ($data['organizations'] as $organization): ?>
                <option value="<?= self::escape($organization['id']) ?>" <?= ($data['form']['organization_id'] ?? null) === $organization['id'] ? 'selected' : '' ?>><?= self::escape($organization['name']) ?></option>
            <?php endforeach; ?>
        </select>
        <label for="message">Message</label>
        <textarea id="message" name="message" rows="7" required><?= "\n" . self::old($data['form'], 'message') ?></textarea>
        <label for="files">Attachment (optional)</label>
        <input id="files" name="files[]" type="file" aria-describedby="attachment-limit">
        <p id="attachment-limit" class="field-hint">One file, up to 3 MiB.</p>
        <div class="form-actions">
            <button type="submit" class="button">Open ticket</button>
            <a class="button button--secondary" href="/tickets">Cancel</a>
        </div>
    </form>
</section>
