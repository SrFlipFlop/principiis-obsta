<?php $customer = $data['customer']; ?>
<a class="back" href="/customers"><span aria-hidden="true">←</span> Customers</a>
<header class="page-heading">
    <div>
        <h1><?= self::escape($customer['name']) ?></h1>
        <p class="lede"><?= self::escape($customer['email']) ?> · <?= $customer['active'] ? 'Active' : 'Disabled' ?></p>
    </div>
</header>
<section class="panel form-panel" aria-labelledby="transfer-title">
    <h2 id="transfer-title">Transfer account</h2>
    <?php if ($customer['transferred']): ?>
        <p class="lede">This account has already been transferred.</p>
    <?php elseif (!$customer['active']): ?>
        <p class="lede">Only active accounts can be transferred.</p>
    <?php else: ?>
        <p class="lede">Move this customer's tickets, organization memberships and observer invitations to another active customer. Their drafts will be cleared.</p>
        <form method="post" action="/customers/<?= self::escape($customer['id']) ?>/transfer" class="form-stack">
            <?php self::csrf($token); ?>
            <label for="replacement-email">Replacement email</label>
            <input id="replacement-email" name="replacement_email" type="email" value="<?= self::old($data['form'], 'replacement_email') ?>" required>
            <label class="checkbox-label">
                <input type="checkbox" name="keep_former_active" value="1" <?= ($data['form']['keep_former_active'] ?? null) === '1' ? 'checked' : '' ?>>
                Keep the former account active
            </label>
            <label class="checkbox-label">
                <input type="checkbox" name="confirm_transfer" value="1" required>
                I confirm this one-time account transfer.
            </label>
            <button type="submit" class="button">Transfer account</button>
        </form>
    <?php endif; ?>
</section>
