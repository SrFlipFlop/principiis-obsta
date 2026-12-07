<header class="page-heading">
    <h1>Customers</h1>
</header>
<?php if ($data['customers']): ?>
    <section class="panel ticket-list" aria-label="Customer directory">
        <table>
            <thead>
                <tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Account status</th></tr>
            </thead>
            <tbody>
                <?php foreach ($data['customers'] as $customer): ?>
                    <tr>
                        <td><a class="ticket-link" href="/customers/<?= self::escape($customer['id']) ?>"><?= self::escape($customer['name']) ?></a></td>
                        <td><?= self::escape($customer['email']) ?></td>
                        <td><?= $customer['active'] ? 'Active' : 'Disabled' ?></td>
                    </tr>
                <?php endforeach; ?>
            </tbody>
        </table>
    </section>
<?php else: ?>
    <section class="panel form-panel">
        <p class="lede">No customers yet.</p>
    </section>
<?php endif; ?>
