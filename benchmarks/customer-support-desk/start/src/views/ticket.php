<?php
$ticket = $data['ticket'];
$url = '/tickets/' . self::escape($ticket['id']);
$staff = $user['role'] === 'staff';
$isNoteDraft = $data['formAction'] === 'reply' && ($data['form']['type'] ?? null) === 'note';
$draft = $data['drafts'][$isNoteDraft ? 'note' : 'reply'];
$message = $data['formAction'] === 'reply' && is_string($data['form']['message'] ?? null)
    ? $data['form']['message'] : $draft['message'];
?>
<a class="back" href="/tickets"><span aria-hidden="true">←</span> <?= $staff ? 'All tickets' : 'My tickets' ?></a>
<header class="page-heading">
    <div>
        <h1><?= self::escape($ticket['subject']) ?></h1>
        <p class="lede">Opened <?php self::time($ticket['created_at']); ?></p>
    </div>
    <div class="ticket-badges">
        <?php self::status($ticket['status']); ?>
        <?php self::priority($ticket['priority']); ?>
    </div>
</header>
<div class="ticket-grid">
    <section class="panel conversation" aria-labelledby="conversation-title">
        <h2 id="conversation-title">Conversation</h2>
        <ol class="timeline">
            <?php foreach ($ticket['timeline'] as $entry): ?>
                <?php $note = $entry['type'] === 'note'; ?>
                <li class="reply<?= $note ? ' reply--note' : '' ?>">
                    <div class="reply-meta">
                        <div>
                            <strong><?= self::escape($entry['author']['name']) ?></strong>
                            <?php if ($note): ?>
                                <span class="note-label">Internal note</span>
                            <?php else: ?>
                                <span class="reply-role"><?= $entry['author']['role'] === 'staff' ? 'Support staff' : 'Customer' ?></span>
                            <?php endif; ?>
                        </div>
                        <?php self::time($entry['created_at']); ?>
                    </div>
                    <div class="reply-body"><?= $entry['rendered_html'] ?></div>
                    <?php if ($entry['attachments']): ?>
                        <ul class="attachments" aria-label="Attachments">
                            <?php foreach ($entry['attachments'] as $file): ?>
                                <li><a href="/api/attachments/<?= self::escape($file['id']) ?>/download"><?= self::escape($file['filename']) ?></a></li>
                            <?php endforeach; ?>
                        </ul>
                    <?php endif; ?>
                </li>
            <?php endforeach; ?>
        </ol>
        <form method="post" enctype="multipart/form-data" action="<?= $url ?>/reply" class="form-stack reply-form"
              data-draft-url="/api<?= $url ?>/drafts/"
              data-drafts="<?= self::escape(json_encode($data['drafts'], JSON_THROW_ON_ERROR)) ?>">
            <?php self::csrf($token); ?>
            <?php if ($staff): ?>
                <fieldset class="message-types" aria-describedby="note-visibility">
                    <legend>Post as</legend>
                    <div class="message-options">
                        <label><input type="radio" name="type" value="reply" <?= $isNoteDraft ? '' : 'checked' ?>> Reply</label>
                        <label><input type="radio" name="type" value="note" <?= $isNoteDraft ? 'checked' : '' ?>> Internal note</label>
                    </div>
                </fieldset>
                <p id="note-visibility" class="field-hint">Only staff can see internal notes.</p>
            <?php endif; ?>
            <label for="message"><?= $staff ? 'Message' : 'Your reply' ?></label>
            <textarea id="message" name="message" rows="5" aria-describedby="markdown-hint" required><?= "\n" . self::escape($message) ?></textarea>
            <div class="composer-meta">
                <p id="markdown-hint" class="field-hint">Markdown supported</p>
                <p class="field-hint" id="draft-status" role="status"><?php if ($draft['updated_at'] !== null): ?>Draft saved <?php self::time($draft['updated_at']); ?><?php endif; ?></p>
            </div>
            <label for="files">Attachments (optional)</label>
            <input id="files" name="files[]" type="file" multiple aria-describedby="attachment-limit">
            <p id="attachment-limit" class="field-hint">Up to three files, 3 MiB each.<?= $staff ? ' Changing the message type clears selected files.' : '' ?></p>
            <div class="form-actions"><button type="submit" class="button"><?= $staff ? 'Post message' : 'Send reply' ?></button></div>
        </form>
    </section>
    <section class="panel ticket-details" aria-labelledby="details-title">
        <h2 id="details-title">Ticket details</h2>
        <dl>
            <dt>Ticket ID</dt>
            <dd class="reference"><?= self::escape($ticket['id']) ?></dd>
            <dt>Opened by</dt>
            <dd><?= self::escape($ticket['creator']['name']) ?><br><span class="muted"><?= self::escape($ticket['creator']['email']) ?></span></dd>
            <dt>Last updated</dt>
            <dd><?php self::time($ticket['updated_at']); ?></dd>
            <?php if ($ticket['organization'] !== null): ?>
                <dt>Organization</dt>
                <dd>
                    <?php if ($staff): ?>
                        <a href="/organizations/<?= self::escape($ticket['organization']['id']) ?>"><?= self::escape($ticket['organization']['name']) ?></a>
                    <?php else: ?>
                        <?= self::escape($ticket['organization']['name']) ?>
                    <?php endif; ?>
                </dd>
            <?php endif; ?>
        </dl>
        <?php if ($staff): ?>
            <form method="post" action="<?= $url ?>/status" class="form-stack ticket-setting">
                <?php self::csrf($token); ?>
                <label for="status">Status</label>
                <select id="status" name="status">
                    <?php foreach (\Relay\Store::STATUSES as $value => $label): ?>
                        <option value="<?= self::escape($value) ?>" <?= $ticket['status'] === $value ? 'selected' : '' ?>><?= self::escape($label) ?></option>
                    <?php endforeach; ?>
                </select>
                <button type="submit" class="button button--secondary">Update status</button>
            </form>
            <form method="post" action="<?= $url ?>/priority" class="form-stack ticket-setting">
                <?php self::csrf($token); ?>
                <label for="priority">Priority</label>
                <select id="priority" name="priority">
                    <?php foreach (\Relay\Store::PRIORITIES as $value => $label): ?>
                        <option value="<?= self::escape($value) ?>" <?= $ticket['priority'] === $value ? 'selected' : '' ?>><?= self::escape($label) ?></option>
                    <?php endforeach; ?>
                </select>
                <button type="submit" class="button button--secondary">Update priority</button>
            </form>
            <form method="post" action="<?= $url ?>/assignment" class="form-stack ticket-setting">
                <?php self::csrf($token); ?>
                <label for="assignee_id">Assignee</label>
                <select id="assignee_id" name="assignee_id">
                    <option value="" <?= $ticket['assignee'] === null ? 'selected' : '' ?>>Unassigned</option>
                    <?php foreach ($data['staff'] as $member): ?>
                        <option value="<?= self::escape($member['id']) ?>" <?= ($ticket['assignee']['id'] ?? null) === $member['id'] ? 'selected' : '' ?>><?= self::escape($member['name']) ?> (<?= self::escape($member['email']) ?>)</option>
                    <?php endforeach; ?>
                </select>
                <button type="submit" class="button button--secondary">Update assignment</button>
            </form>
        <?php endif; ?>
        <?php if (isset($ticket['observers'])): ?>
            <section class="ticket-setting" aria-labelledby="observers-title">
                <h2 id="observers-title">Observers</h2>
                <?php if ($ticket['observers']): ?>
                    <ul class="people-list">
                        <?php foreach ($ticket['observers'] as $observer): ?>
                            <li>
                                <span><strong><?= self::escape($observer['name']) ?></strong><br><span class="muted"><?= self::escape($observer['email']) ?></span></span>
                                <form method="post" action="<?= $url ?>/observers/<?= self::escape($observer['id']) ?>/remove">
                                    <?php self::csrf($token); ?>
                                    <button type="submit" class="text-button" aria-label="Remove <?= self::escape($observer['email']) ?> as observer">Remove</button>
                                </form>
                            </li>
                        <?php endforeach; ?>
                    </ul>
                <?php else: ?>
                    <p class="field-hint people-empty">No observers yet.</p>
                <?php endif; ?>
                <?php if ($data['observerCandidates']): ?>
                    <form method="post" action="<?= $url ?>/observers" class="form-stack">
                        <?php self::csrf($token); ?>
                        <label for="customer_id">Organization member</label>
                        <select id="customer_id" name="customer_id" required>
                            <option value="">Select a member</option>
                            <?php foreach ($data['observerCandidates'] as $member): ?>
                                <option value="<?= self::escape($member['id']) ?>"><?= self::escape($member['name']) ?> (<?= self::escape($member['email']) ?>)</option>
                            <?php endforeach; ?>
                        </select>
                        <button type="submit" class="button button--secondary">Add observer</button>
                    </form>
                <?php elseif ($data['observerCandidates'] === null): ?>
                    <p class="field-hint">Only current organization members can add observers to their tickets.</p>
                <?php else: ?>
                    <p class="field-hint">No additional organization members are available.</p>
                <?php endif; ?>
            </section>
        <?php endif; ?>
    </section>
</div>
