<?php $register = $data['register']; ?>
<section class="panel account-panel">
    <h1><?= self::escape($title) ?></h1>
    <p class="lede"><?= $register ? 'Open support tickets and keep track of replies.' : 'Access your support tickets and conversations.' ?></p>
    <form method="post" action="<?= $register ? '/register' : '/login' ?>" class="form-stack">
        <?php self::csrf($token); ?>
        <?php if ($register): ?>
            <label for="name">Name</label>
            <input id="name" name="name" autocomplete="name" value="<?= self::old($data['form'], 'name') ?>" required>
        <?php endif; ?>
        <label for="email">Email address</label>
        <input id="email" name="email" type="email" autocomplete="<?= $register ? 'email' : 'username' ?>" value="<?= self::old($data['form'], 'email') ?>" required>
        <label for="password">Password</label>
        <input id="password" name="password" type="password" autocomplete="<?= $register ? 'new-password' : 'current-password' ?>" required>
        <button type="submit" class="button"><?= $register ? 'Create account' : 'Sign in' ?></button>
    </form>
</section>
