<?php

declare(strict_types=1);

namespace Relay;

use DateTimeImmutable;
use DateTimeZone;
use PDO;
use PDOException;
use PDOStatement;
use RuntimeException;
use stdClass;
use Throwable;

final class Store
{
    public const STATUSES = [
        'open' => 'Open',
        'waiting_on_customer' => 'Waiting on customer',
        'resolved' => 'Resolved',
    ];

    public const PRIORITIES = [
        'low' => 'Low',
        'normal' => 'Normal',
        'high' => 'High',
        'urgent' => 'Urgent',
    ];

    public const FILTER_KEYS = ['q', 'status', 'priority', 'assignee_id', 'organization_id'];

    private PDO $db;
    private readonly TicketAccess $access;
    public readonly string $directory;

    public function __construct()
    {
        $configured = getenv('SUPPORT_DATA_DIR');
        $directory = $configured === false || $configured === '' ? dirname(__DIR__) . '/data' : $configured;
        if (!is_dir($directory) && !@mkdir($directory, 0700, true) && !is_dir($directory)) {
            throw new RuntimeException('Could not create the support data directory.');
        }
        $this->directory = realpath($directory) ?: $directory;
        $this->db = new PDO('sqlite:' . $this->directory . '/relay.sqlite3', options: [
            PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        ]);
        $this->db->exec('PRAGMA busy_timeout = 5000');
        $this->db->exec('PRAGMA foreign_keys = ON');
        $this->access = new TicketAccess($this->db);
        if ($this->schemaVersion() < 7) {
            $this->transaction($this->migrate(...), 'BEGIN IMMEDIATE');
        }
    }

    private function schemaVersion(): int
    {
        return (int) $this->db->query('PRAGMA user_version')->fetchColumn();
    }

    private function migrate(): void
    {
        $version = $this->schemaVersion();
        if ($version === 0) {
            $this->db->exec(<<<'SQL'
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY NOT NULL,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('customer', 'staff'))
                );
                CREATE TABLE IF NOT EXISTS tickets (
                    id TEXT PRIMARY KEY NOT NULL,
                    subject TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('open', 'waiting_on_customer', 'resolved')),
                    creator_id TEXT NOT NULL REFERENCES users(id),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS replies (
                    sequence INTEGER PRIMARY KEY,
                    id TEXT NOT NULL UNIQUE,
                    ticket_id TEXT NOT NULL REFERENCES tickets(id),
                    author_id TEXT NOT NULL REFERENCES users(id),
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS tickets_creator_updated ON tickets (creator_id, updated_at);
                CREATE INDEX IF NOT EXISTS tickets_updated ON tickets (updated_at);
                CREATE INDEX IF NOT EXISTS replies_ticket_sequence ON replies (ticket_id, sequence);
                PRAGMA user_version = 1;
                SQL);
        }
        if ($version < 2) {
            $this->db->exec(<<<'SQL'
                ALTER TABLE tickets ADD COLUMN priority TEXT NOT NULL DEFAULT 'normal'
                    CHECK (priority IN ('low', 'normal', 'high', 'urgent'));
                ALTER TABLE tickets ADD COLUMN assignee_id TEXT REFERENCES users(id);
                ALTER TABLE tickets ADD COLUMN staff_updated_at TEXT;
                ALTER TABLE replies ADD COLUMN type TEXT NOT NULL DEFAULT 'reply'
                    CHECK (type IN ('reply', 'note'));
                PRAGMA user_version = 2;
                SQL);
        }
        if ($version < 3) {
            $this->db->exec(<<<'SQL'
                CREATE TABLE attachments (
                    sequence INTEGER PRIMARY KEY,
                    id TEXT NOT NULL UNIQUE,
                    entry_id TEXT NOT NULL REFERENCES replies(id),
                    filename TEXT NOT NULL,
                    size INTEGER NOT NULL CHECK (size BETWEEN 1 AND 3145728),
                    bytes BLOB NOT NULL CHECK (length(bytes) = size)
                );
                CREATE INDEX attachments_entry_sequence ON attachments (entry_id, sequence);
                PRAGMA user_version = 3;
                SQL);
        }
        if ($version < 4) {
            $this->db->exec(<<<'SQL'
                ALTER TABLE replies ADD COLUMN is_markdown INTEGER NOT NULL DEFAULT 0
                    CHECK (is_markdown IN (0, 1));
                CREATE TABLE drafts (
                    ticket_id TEXT NOT NULL REFERENCES tickets(id),
                    user_id TEXT NOT NULL REFERENCES users(id),
                    kind TEXT NOT NULL CHECK (kind IN ('reply', 'note')),
                    message TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (ticket_id, user_id, kind)
                );
                PRAGMA user_version = 4;
                SQL);
        }
        if ($version < 5) {
            $this->db->exec(<<<'SQL'
                CREATE TABLE organizations (
                    id TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL
                );
                CREATE TABLE organization_members (
                    organization_id TEXT NOT NULL REFERENCES organizations(id),
                    customer_id TEXT NOT NULL REFERENCES users(id),
                    PRIMARY KEY (organization_id, customer_id)
                );
                CREATE INDEX organization_members_customer ON organization_members (customer_id, organization_id);
                ALTER TABLE tickets ADD COLUMN organization_id TEXT REFERENCES organizations(id);
                CREATE UNIQUE INDEX tickets_id_organization ON tickets (id, organization_id);
                CREATE TABLE ticket_observers (
                    ticket_id TEXT NOT NULL,
                    organization_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    PRIMARY KEY (ticket_id, customer_id),
                    FOREIGN KEY (ticket_id, organization_id) REFERENCES tickets (id, organization_id),
                    FOREIGN KEY (organization_id, customer_id)
                        REFERENCES organization_members (organization_id, customer_id) ON DELETE CASCADE
                );
                CREATE INDEX ticket_observers_member ON ticket_observers (organization_id, customer_id);
                PRAGMA user_version = 5;
                SQL);
        }
        if ($version < 6) {
            $this->db->exec(<<<'SQL'
                CREATE TABLE saved_views (
                    id TEXT PRIMARY KEY NOT NULL,
                    owner_id TEXT NOT NULL REFERENCES users(id),
                    name TEXT NOT NULL,
                    filters TEXT NOT NULL,
                    UNIQUE (owner_id, name)
                );
                CREATE TABLE cursor_signing_key (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    secret TEXT NOT NULL
                );
                PRAGMA user_version = 6;
                SQL);
            $this->db->prepare('INSERT INTO cursor_signing_key (id, secret) VALUES (1, ?)')
                ->execute([bin2hex(random_bytes(32))]);
        }
        if ($version < 7) {
            $this->db->exec(<<<'SQL'
                ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1));
                CREATE TABLE customer_transfers (
                    former_customer_id TEXT PRIMARY KEY NOT NULL REFERENCES users(id),
                    replacement_customer_id TEXT NOT NULL REFERENCES users(id),
                    CHECK (former_customer_id <> replacement_customer_id)
                );
                PRAGMA user_version = 7;
                SQL);
        }
    }

    public function createUser(array $input, string $role): array
    {
        $email = strtolower(self::requiredText($input, 'email', 'Email'));
        if (filter_var($email, FILTER_VALIDATE_EMAIL) === false) {
            throw Problem::field('email', 'Enter a valid email address.');
        }
        $name = self::requiredText($input, 'name', 'Name');
        $password = $input['password'] ?? null;
        if (!is_string($password) || $password === '' || strlen($password) > 72 || str_contains($password, "\0")) {
            throw Problem::field('password', 'Enter a password between 1 and 72 bytes, without null characters.');
        }

        $id = self::id();
        try {
            $this->db->prepare('INSERT INTO users (id, email, name, password_hash, role) VALUES (?, ?, ?, ?, ?)')
                ->execute([$id, $email, $name, password_hash($password, PASSWORD_BCRYPT, ['cost' => 12]), $role]);
        } catch (PDOException $error) {
            if (str_contains($error->getMessage(), 'UNIQUE constraint failed: users.email')) {
                throw new Problem(409, 'An account already uses this email address.', [
                    'email' => 'An account already uses this email address.',
                ]);
            }
            throw $error;
        }

        return ['id' => $id, 'email' => $email, 'name' => $name, 'role' => $role];
    }

    public function authenticate(array $input): array
    {
        $email = $input['email'] ?? null;
        $password = $input['password'] ?? null;
        if (!is_string($email) || !is_string($password)) {
            throw new Problem(422, 'Enter your email address and password.');
        }
        $query = $this->db->prepare('SELECT id, email, name, role, password_hash FROM users WHERE email = ? AND active = 1');
        $query->execute([trim($email)]);
        $user = $query->fetch();
        // Verify a bcrypt hash even when the email is unknown.
        $hash = $user['password_hash'] ?? '$2y$12$BQBbHEKOCXJmt8nza2PlyeJFLF5o01bVfkebHyVIg.t2KMrRh3M02';
        if (strlen($password) > 72 || str_contains($password, "\0") || !password_verify($password, $hash) || !$user) {
            throw new Problem(401, 'The email address or password is incorrect.');
        }
        unset($user['password_hash']);
        return $user;
    }

    public function user(string $id): ?array
    {
        $query = $this->db->prepare('SELECT id, email, name, role FROM users WHERE id = ? AND active = 1');
        $query->execute([$id]);
        return $query->fetch() ?: null;
    }

    public function staff(): array
    {
        return $this->db->query(
            "SELECT id, name, email FROM users WHERE role = 'staff' ORDER BY name COLLATE NOCASE, email"
        )->fetchAll();
    }

    public function customers(array $user): array
    {
        TicketAccess::requireStaff($user, 'Only staff can view the customer directory.');
        $customers = $this->db->query(
            "SELECT id, email, name, active FROM users WHERE role = 'customer' ORDER BY name COLLATE NOCASE, email"
        )->fetchAll();
        return array_map(static function (array $customer): array {
            $customer['active'] = (bool) $customer['active'];
            return $customer;
        }, $customers);
    }

    public function customer(string $id, array $user): array
    {
        TicketAccess::requireStaff($user, 'Only staff can view the customer directory.');
        $query = $this->db->prepare(<<<'SQL'
            SELECT users.id, users.email, users.name, users.active,
                   customer_transfers.former_customer_id IS NOT NULL AS transferred
            FROM users LEFT JOIN customer_transfers ON customer_transfers.former_customer_id = users.id
            WHERE users.id = ? AND users.role = 'customer'
            SQL);
        $query->execute([$id]);
        return $query->fetch() ?: throw new Problem(404, 'Customer account not found.');
    }

    public function transferCustomer(string $id, array $user, array $input): array
    {
        TicketAccess::requireStaff($user, 'Only staff can transfer customer accounts.');
        $email = self::requiredText($input, 'replacement_email', 'Replacement email');
        $keepActive = $input['keep_former_active'] ?? null;
        if (!is_bool($keepActive)) {
            throw Problem::field('keep_former_active', 'Specify whether to keep the former account active.');
        }

        return $this->transaction(function () use ($id, $user, $email, $keepActive): array {
            $former = $this->customer($id, $user);
            if ($former['transferred']) {
                throw new Problem(409, 'This customer account has already been transferred.');
            }
            if (!$former['active']) {
                throw new Problem(409, 'The former customer account must be active.');
            }
            $query = $this->db->prepare("SELECT id FROM users WHERE email = ? AND role = 'customer' AND active = 1");
            $query->execute([$email]);
            $replacement = $query->fetchColumn();
            if ($replacement === false || $replacement === $id) {
                throw Problem::field('replacement_email', 'Enter the email of a different, active customer account.');
            }

            // Copy memberships before observers so their foreign keys are satisfied.
            $this->db->prepare(<<<'SQL'
                INSERT INTO organization_members (organization_id, customer_id)
                SELECT organization_id, ? FROM organization_members WHERE customer_id = ?
                ON CONFLICT (organization_id, customer_id) DO NOTHING
                SQL)->execute([$replacement, $id]);
            $this->db->prepare(<<<'SQL'
                DELETE FROM ticket_observers
                WHERE customer_id = ? AND ticket_id IN (SELECT id FROM tickets WHERE creator_id = ?)
                SQL)->execute([$replacement, $id]);

            $query = $this->db->prepare('UPDATE tickets SET creator_id = ? WHERE creator_id = ?');
            $query->execute([$replacement, $id]);
            $ticketCount = $query->rowCount();

            $this->db->prepare(<<<'SQL'
                INSERT INTO ticket_observers (ticket_id, organization_id, customer_id)
                SELECT ticket_observers.ticket_id, ticket_observers.organization_id, ?
                FROM ticket_observers JOIN tickets ON tickets.id = ticket_observers.ticket_id
                WHERE ticket_observers.customer_id = ? AND tickets.creator_id <> ?
                ON CONFLICT (ticket_id, customer_id) DO NOTHING
                SQL)->execute([$replacement, $id, $replacement]);
            // Removing the former memberships cascades to their observer entries.
            $this->db->prepare('DELETE FROM organization_members WHERE customer_id = ?')->execute([$id]);
            $this->db->prepare('DELETE FROM drafts WHERE user_id = ?')->execute([$id]);
            if (!$keepActive) {
                $this->db->prepare('UPDATE users SET active = 0 WHERE id = ?')->execute([$id]);
            }
            $this->db->prepare('INSERT INTO customer_transfers (former_customer_id, replacement_customer_id) VALUES (?, ?)')
                ->execute([$id, $replacement]);

            return [
                'former_customer_id' => $id,
                'replacement_customer_id' => $replacement,
                'transferred_ticket_count' => $ticketCount,
                'disabled' => !$keepActive,
            ];
        }, 'BEGIN IMMEDIATE');
    }

    public function organizations(array $user): array
    {
        $sql = 'SELECT organizations.id, organizations.name FROM organizations';
        $params = [];
        if ($user['role'] === 'customer') {
            $sql .= ' JOIN organization_members ON organization_members.organization_id = organizations.id
                      WHERE organization_members.customer_id = ?';
            $params[] = $user['id'];
        }
        $query = $this->db->prepare($sql . ' ORDER BY organizations.name COLLATE NOCASE, organizations.id');
        $query->execute($params);
        return $query->fetchAll();
    }

    public function createOrganization(array $user, array $input): array
    {
        TicketAccess::requireStaff($user, 'Only staff can manage organizations.');
        $name = self::requiredText($input, 'name', 'Organization name');
        if (preg_match_all('/./us', $name) > 200) {
            throw Problem::field('name', 'Organization name must be 200 characters or fewer.');
        }
        $id = self::id();
        $this->db->prepare('INSERT INTO organizations (id, name) VALUES (?, ?)')->execute([$id, $name]);
        return ['id' => $id, 'name' => $name];
    }

    public function organizationWithMembers(string $id, array $user): array
    {
        return $this->transaction(function () use ($id, $user): array {
            $organization = $this->findOrganization($id, $user);
            return ['organization' => $organization, 'members' => $this->organizationMembers($id)];
        });
    }

    public function addMember(string $id, array $user, array $input): void
    {
        TicketAccess::requireStaff($user, 'Only staff can manage organizations.');
        $email = self::requiredText($input, 'email', 'Customer email');
        $this->transaction(function () use ($id, $user, $email): void {
            $this->findOrganization($id, $user);
            $query = $this->db->prepare("SELECT id FROM users WHERE email = ? AND role = 'customer'");
            $query->execute([$email]);
            $customerId = $query->fetchColumn();
            if ($customerId === false) {
                throw Problem::field('email', 'Enter the email of an existing customer account.');
            }
            $this->db->prepare('INSERT INTO organization_members (organization_id, customer_id) VALUES (?, ?)
                                ON CONFLICT (organization_id, customer_id) DO NOTHING')
                ->execute([$id, $customerId]);
        }, 'BEGIN IMMEDIATE');
    }

    public function removeMember(string $id, array $user, string $customerId): void
    {
        TicketAccess::requireStaff($user, 'Only staff can manage organizations.');
        $this->transaction(function () use ($id, $user, $customerId): void {
            $this->findOrganization($id, $user);
            $this->db->prepare('DELETE FROM organization_members WHERE organization_id = ? AND customer_id = ?')
                ->execute([$id, $customerId]);
        }, 'BEGIN IMMEDIATE');
    }

    private function findOrganization(string $id, array $user): array
    {
        $organization = $this->organization($id);
        if (!$organization || (!TicketAccess::isStaff($user) && !$this->access->isOrganizationMember($id, $user['id']))) {
            throw new Problem(404, 'Organization not found.');
        }
        return $organization;
    }

    private function organization(string $id): ?array
    {
        $query = $this->db->prepare('SELECT id, name FROM organizations WHERE id = ?');
        $query->execute([$id]);
        return $query->fetch() ?: null;
    }

    private function organizationMembers(string $id): array
    {
        $query = $this->db->prepare('SELECT users.id, users.email, users.name FROM organization_members
                                    JOIN users ON users.id = organization_members.customer_id
                                    WHERE organization_members.organization_id = ?
                                    ORDER BY users.name COLLATE NOCASE, users.email');
        $query->execute([$id]);
        return $query->fetchAll();
    }

    public function addObserver(string $id, array $user, array $input): void
    {
        $customerId = self::requiredText($input, 'customer_id', 'Organization member');
        $this->transaction(function () use ($id, $user, $customerId): void {
            $ticket = $this->findTicket($id, $user);
            $organizationId = $this->access->requireObserverInvitation($ticket, $user, $customerId);
            $this->db->prepare('INSERT INTO ticket_observers (ticket_id, organization_id, customer_id) VALUES (?, ?, ?)
                                ON CONFLICT (ticket_id, customer_id) DO NOTHING')
                ->execute([$id, $organizationId, $customerId]);
        }, 'BEGIN IMMEDIATE');
    }

    public function removeObserver(string $id, array $user, string $customerId): void
    {
        $this->transaction(function () use ($id, $user, $customerId): void {
            $this->access->requireObserverManagement($this->findTicket($id, $user), $user);
            $this->db->prepare('DELETE FROM ticket_observers WHERE ticket_id = ? AND customer_id = ?')
                ->execute([$id, $customerId]);
        }, 'BEGIN IMMEDIATE');
    }

    public function observerCandidates(string $id, array $user): ?array
    {
        return $this->transaction(function () use ($id, $user): ?array {
            $ticket = $this->findTicket($id, $user);
            $organizationId = $ticket['organization_id'];
            if (!$this->access->canManageObservers($ticket, $user)
                || !$this->access->canInviteObservers($organizationId, $user)) {
                return null;
            }
            $existing = array_column($this->observers($id), 'id');
            return array_filter(
                $this->organizationMembers($organizationId),
                static fn (array $member): bool => !in_array($member['id'], $existing, true),
            );
        });
    }

    private function observers(string $id): array
    {
        $query = $this->db->prepare('SELECT users.id, users.email, users.name FROM ticket_observers
                                    JOIN users ON users.id = ticket_observers.customer_id
                                    WHERE ticket_observers.ticket_id = ?
                                    ORDER BY users.name COLLATE NOCASE, users.email');
        $query->execute([$id]);
        return $query->fetchAll();
    }

    public function views(array $user): array
    {
        TicketAccess::requireStaff($user, 'Only staff can use saved views.');
        $query = $this->db->prepare('SELECT id, name, filters FROM saved_views WHERE owner_id = ? ORDER BY name, id');
        $query->execute([$user['id']]);
        return array_map(self::viewData(...), $query->fetchAll());
    }

    public function view(string $id, array $user): array
    {
        TicketAccess::requireStaff($user, 'Only staff can use saved views.');
        $query = $this->db->prepare('SELECT id, name, filters FROM saved_views WHERE id = ? AND owner_id = ?');
        $query->execute([$id, $user['id']]);
        $row = $query->fetch() ?: throw new Problem(404, 'Saved view not found.');
        return self::viewData($row);
    }

    public function createView(array $user, array $input): array
    {
        TicketAccess::requireStaff($user, 'Only staff can use saved views.');
        $view = [
            'id' => self::id(),
            'name' => self::viewName($input),
            'filters' => $this->viewFilters($user, $input['filters'] ?? null),
        ];
        $this->writeView('INSERT INTO saved_views (name, filters, id, owner_id) VALUES (?, ?, ?, ?)', $user, $view);
        return $view;
    }

    public function updateView(string $id, array $user, array $input): array
    {
        TicketAccess::requireStaff($user, 'Only staff can use saved views.');
        return $this->transaction(function () use ($id, $user, $input): array {
            $view = $this->view($id, $user);
            if (array_key_exists('name', $input)) {
                $view['name'] = self::viewName($input);
            }
            if (array_key_exists('filters', $input)) {
                $view['filters'] = $this->viewFilters($user, $input['filters']);
            }
            $this->writeView('UPDATE saved_views SET name = ?, filters = ? WHERE id = ? AND owner_id = ?', $user, $view);
            return $view;
        }, 'BEGIN IMMEDIATE');
    }

    public function deleteView(string $id, array $user): void
    {
        TicketAccess::requireStaff($user, 'Only staff can use saved views.');
        $query = $this->db->prepare('DELETE FROM saved_views WHERE id = ? AND owner_id = ?');
        $query->execute([$id, $user['id']]);
        if ($query->rowCount() === 0) {
            throw new Problem(404, 'Saved view not found.');
        }
    }

    private function writeView(string $sql, array $user, array $view): void
    {
        try {
            $this->db->prepare($sql)->execute([
                $view['name'], json_encode($view['filters'], JSON_THROW_ON_ERROR), $view['id'], $user['id'],
            ]);
        } catch (PDOException $error) {
            if (str_contains($error->getMessage(), 'UNIQUE constraint failed: saved_views.owner_id, saved_views.name')) {
                throw new Problem(409, 'You already have a saved view with this name.');
            }
            throw $error;
        }
    }

    private static function viewData(array $row): array
    {
        $row['filters'] = json_decode($row['filters'], flags: JSON_THROW_ON_ERROR);
        return $row;
    }

    private static function viewName(array $input): string
    {
        $name = self::requiredText($input, 'name', 'View name');
        if (preg_match_all('/./us', $name) > 100) {
            throw Problem::field('name', 'View name must be 100 characters or fewer.');
        }
        return $name;
    }

    private function viewFilters(array $user, mixed $value): stdClass
    {
        if (!$value instanceof stdClass) {
            throw Problem::field('filters', 'Send the filters as an object.');
        }
        $filters = (array) $value;
        if (array_diff(array_keys($filters), self::FILTER_KEYS)) {
            throw Problem::field('filters', 'The view contains an unknown filter.');
        }
        return (object) $this->validateFilters($user, $filters);
    }

    public function tickets(array $user, array $query = []): array
    {
        return $this->listTickets($user, $this->validateFilters($user, $query), $query);
    }

    public function viewResults(string $id, array $user, array $query): array
    {
        $view = $this->view($id, $user);
        return [
            'view' => $view,
            'tickets' => $this->listTickets($user, (array) $view['filters'], $query),
        ];
    }

    private function listTickets(array $user, array $filters, array $query): array
    {
        $staff = TicketAccess::isStaff($user);
        $summaries = static fn (array $row): array => self::summary($row, $staff);
        if (!array_key_exists('page_size', $query)) {
            if (array_key_exists('cursor', $query)) {
                throw Problem::field('cursor', 'Supply page_size with a cursor.');
            }
            return array_map($summaries, $this->queryTickets($user, $filters)->fetchAll());
        }

        $size = $query['page_size'];
        if (!is_string($size) || preg_match('/^[0-9]+$/D', $size) !== 1 || (int) $size < 1 || (int) $size > 100) {
            throw Problem::field('page_size', 'Choose a page size from 1 to 100.');
        }
        $size = (int) $size;
        $key = $this->db->query('SELECT secret FROM cursor_signing_key WHERE id = 1')->fetchColumn();
        $scope = json_encode([$user['id'], $user['role'], $filters, $size], JSON_THROW_ON_ERROR);
        $sign = static fn (string $anchor): string => hash_hmac('sha256', $anchor . ':' . $scope, $key);
        $after = null;
        if (array_key_exists('cursor', $query)) {
            $cursor = $query['cursor'];
            if (!is_string($cursor) || preg_match('/^((?:[a-f0-9]{2})*)\.([a-f0-9]{64})$/D', $cursor, $parts) !== 1
                || !hash_equals($sign($parts[1]), $parts[2])) {
                throw Problem::field('cursor', 'This cursor is invalid for the current queue and page size.');
            }
            $after = hex2bin($parts[1]);
        }

        $rows = $this->queryTickets($user, $filters, $after, $size + 1)->fetchAll();
        $next = null;
        if (count($rows) > $size) {
            array_pop($rows);
            $anchor = bin2hex($rows[$size - 1]['id']);
            $next = $anchor . '.' . $sign($anchor);
        }
        return ['items' => array_map($summaries, $rows), 'next_cursor' => $next];
    }

    public function exportTickets(array $user, array $filters, ?string $viewId = null): iterable
    {
        TicketAccess::requireStaff($user, 'Only staff can export tickets.');
        $filters = $viewId === null ? $this->validateFilters($user, $filters) : (array) $this->view($viewId, $user)['filters'];
        $query = $this->queryTickets($user, $filters);
        return (static function () use ($query): iterable {
            foreach ($query as $row) {
                yield [
                    $row['id'], $row['subject'], $row['status'], $row['priority'], $row['creator_email'],
                    $row['organization_name'] ?? '', $row['assignee_email'] ?? '', $row['created_at'], $row['staff_activity'],
                ];
            }
        })();
    }

    private function validateFilters(array $user, array $input): array
    {
        $filters = [];
        foreach (self::FILTER_KEYS as $field) {
            if (!array_key_exists($field, $input)) {
                continue;
            }
            if ($field !== 'status' && $field !== 'q') {
                TicketAccess::requireStaff($user, 'This ticket filter is available only to staff.');
            }
            $value = $input[$field];
            if ($field === 'q') {
                if (!is_string($value) || preg_match('//u', $value) !== 1) {
                    throw Problem::field('q', 'Enter a search term as text.');
                }
                if (@preg_match(self::searchPattern($value), '') === false) {
                    throw Problem::field('q', 'The search term is too long.');
                }
            }
            $valid = is_string($value) && match ($field) {
                'q' => true,
                'status' => isset(self::STATUSES[$value]),
                'priority' => isset(self::PRIORITIES[$value]),
                'assignee_id' => ($this->user($value)['role'] ?? null) === 'staff',
                'organization_id' => $this->organization($value) !== null,
            };
            if (!$valid) {
                throw Problem::field($field, 'Select a valid filter value.');
            }
            $filters[$field] = $value;
        }
        return $filters;
    }

    private static function searchPattern(string $search): string
    {
        // PCRE provides case-insensitive UTF-8 search with literal punctuation.
        return '~' . preg_quote($search, '~') . '~iu';
    }

    private function queryTickets(array $user, array $filters, ?string $after = null, ?int $limit = null): PDOStatement
    {
        [$ticketScope, $params] = $this->access->ticketScope($user);
        $conditions = [$ticketScope];
        foreach ([
            'status' => 'tickets.status = ?',
            'priority' => 'tickets.priority = ?',
            'assignee_id' => "assignee.id = ? AND assignee.role = 'staff'",
            'organization_id' => 'organizations.id = ?',
        ] as $field => $condition) {
            if (!isset($filters[$field])) {
                continue;
            }
            $conditions[] = $condition;
            $params[] = $filters[$field];
        }
        if ($after !== null) {
            $conditions[] = 'tickets.id > ?';
            $params[] = $after;
        }

        $search = $filters['q'] ?? '';
        if ($search !== '') {
            $pattern = self::searchPattern($search);
            $this->db->sqliteCreateFunction(
                'literal_match',
                static fn (string $text): int => (int) (preg_match($pattern, $text) === 1),
                1,
                PDO::SQLITE_DETERMINISTIC,
            );
            $entryScope = $this->access->entryScope($user);
            $conditions[] = "(literal_match(tickets.subject) OR EXISTS (
                SELECT 1 FROM replies WHERE replies.ticket_id = tickets.id
                AND $entryScope AND literal_match(replies.message)
            ))";
        }

        $sql = self::summarySql() . ' WHERE ' . implode(' AND ', $conditions) . ' ORDER BY tickets.id ASC';
        if ($limit !== null) {
            $sql .= ' LIMIT ' . $limit;
        }
        $query = $this->db->prepare($sql);
        $query->execute($params);
        return $query;
    }

    public function ticket(string $id, array $user): array
    {
        return $this->transaction(fn (): array => $this->loadTicket($id, $user));
    }

    public function createTicket(array $user, array $input, array $files = []): array
    {
        TicketAccess::requireCustomerToOpenTicket($user);
        $subject = self::requiredText($input, 'subject', 'Subject');
        if (preg_match_all('/./us', $subject) > 200) {
            throw Problem::field('subject', 'Subject must be 200 characters or fewer.');
        }
        $message = self::requiredText($input, 'message', 'Message', preserveWhitespace: true);
        $organizationId = $input['organization_id'] ?? null;
        if ($organizationId !== null && !is_string($organizationId)) {
            throw Problem::field('organization_id', 'Select an organization or choose Personal.');
        }

        return $this->transaction(function () use ($user, $subject, $message, $files, $organizationId): array {
            if ($this->user($user['id']) === null) {
                throw new Problem(401, 'Sign in to continue.');
            }
            if ($organizationId !== null && !$this->access->isOrganizationMember($organizationId, $user['id'])) {
                throw Problem::field('organization_id', 'Select an organization you belong to or choose Personal.');
            }
            $id = self::id();
            $now = self::now();
            $this->db->prepare(
                "INSERT INTO tickets (id, subject, status, creator_id, created_at, updated_at, organization_id)
                 VALUES (?, ?, 'open', ?, ?, ?, ?)"
            )->execute([$id, $subject, $user['id'], $now, $now, $organizationId]);
            $this->insertEntry($id, $user, 'reply', $message, $now, $files, isMarkdown: false);
            return $this->loadTicket($id, $user);
        }, 'BEGIN IMMEDIATE');
    }

    public function addEntry(string $id, array $user, array $input, string $type, array $files = []): array
    {
        $this->access->requireEntryAuthor($user, $type);

        return $this->transaction(function () use ($id, $user, $input, $type, $files): array {
            $ticket = $this->findTicket($id, $user);
            $message = self::requiredText($input, 'message', 'Message', preserveWhitespace: true);
            $now = self::now();
            $entry = $this->insertEntry($id, $user, $type, $message, $now, $files, isMarkdown: true);
            if ($type === 'note') {
                $this->db->prepare('UPDATE tickets SET staff_updated_at = ? WHERE id = ?')->execute([$now, $id]);
            } else {
                $status = $user['role'] === 'customer' ? 'open' : $ticket['status'];
                $this->db->prepare('UPDATE tickets SET updated_at = ?, status = ? WHERE id = ?')
                    ->execute([$now, $status, $id]);
            }
            $this->removeDraft($id, $user['id'], $type);
            return $entry;
        }, 'BEGIN IMMEDIATE');
    }

    public function draft(string $id, array $user, string $kind): array
    {
        return $this->transaction(function () use ($id, $user, $kind): array {
            $this->checkDraftAccess($id, $user, $kind);
            $query = $this->db->prepare('SELECT message, updated_at FROM drafts WHERE ticket_id = ? AND user_id = ? AND kind = ?');
            $query->execute([$id, $user['id'], $kind]);
            return $query->fetch() ?: ['message' => '', 'updated_at' => null];
        });
    }

    public function saveDraft(string $id, array $user, string $kind, array $input): array
    {
        return $this->transaction(function () use ($id, $user, $kind, $input): array {
            $this->checkDraftAccess($id, $user, $kind);
            $message = $input['message'] ?? null;
            if (!is_string($message)) {
                throw Problem::field('message', 'Send the draft message as text.');
            }
            $now = self::now();
            $this->db->prepare(<<<'SQL'
                INSERT INTO drafts (ticket_id, user_id, kind, message, updated_at) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (ticket_id, user_id, kind)
                DO UPDATE SET message = excluded.message, updated_at = excluded.updated_at
                SQL)->execute([$id, $user['id'], $kind, $message, $now]);
            return ['message' => $message, 'updated_at' => $now];
        }, 'BEGIN IMMEDIATE');
    }

    public function deleteDraft(string $id, array $user, string $kind): void
    {
        $this->transaction(function () use ($id, $user, $kind): void {
            $this->checkDraftAccess($id, $user, $kind);
            $this->removeDraft($id, $user['id'], $kind);
        }, 'BEGIN IMMEDIATE');
    }

    private function checkDraftAccess(string $id, array $user, string $kind): void
    {
        $this->access->requireDraftKind($user, $kind);
        $this->findTicket($id, $user);
    }

    private function removeDraft(string $id, string $userId, string $kind): void
    {
        $this->db->prepare('DELETE FROM drafts WHERE ticket_id = ? AND user_id = ? AND kind = ?')
            ->execute([$id, $userId, $kind]);
    }

    public function attachment(string $id, array $user): array
    {
        [$ticketScope, $params] = $this->access->ticketScope($user);
        $entryScope = $this->access->entryScope($user);
        $query = $this->db->prepare("SELECT attachments.filename, attachments.size, attachments.bytes
                FROM attachments
                JOIN replies ON replies.id = attachments.entry_id
                JOIN tickets ON tickets.id = replies.ticket_id
                WHERE attachments.id = ? AND $ticketScope AND $entryScope");
        $query->execute([$id, ...$params]);
        return $query->fetch() ?: throw new Problem(404, 'Attachment not found.');
    }

    public function updateTicket(string $id, array $user, array $input): array
    {
        TicketAccess::requireStaff($user, 'Only staff can change ticket settings.');
        $changes = array_intersect_key($input, array_flip(['status', 'priority', 'assignee_id']));
        if (!$changes) {
            throw new Problem(422, 'Provide a status, priority, or assignee.');
        }
        foreach (['status' => self::STATUSES, 'priority' => self::PRIORITIES] as $field => $options) {
            if (array_key_exists($field, $changes) && (!is_string($changes[$field]) || !isset($options[$changes[$field]]))) {
                throw Problem::field($field, "Select a valid ticket $field.");
            }
        }
        $assignee = $changes['assignee_id'] ?? null;
        if ($assignee !== null && !is_string($assignee)) {
            throw Problem::field('assignee_id', 'Select a staff member or leave the ticket unassigned.');
        }

        return $this->transaction(function () use ($id, $user, $changes, $assignee): array {
            $ticket = $this->findTicket($id, $user);
            if ($assignee !== null && ($this->user($assignee)['role'] ?? null) !== 'staff') {
                throw Problem::field('assignee_id', 'Select a staff member or leave the ticket unassigned.');
            }
            $status = $changes['status'] ?? $ticket['status'];
            $priority = $changes['priority'] ?? $ticket['priority'];
            $assignee = array_key_exists('assignee_id', $changes) ? $assignee : $ticket['assignee_id'];
            $publicChange = $status !== $ticket['status'] || $priority !== $ticket['priority'];
            $now = self::now();
            $this->db->prepare(
                'UPDATE tickets SET status = ?, priority = ?, assignee_id = ?, updated_at = ?, staff_updated_at = ? WHERE id = ?'
            )->execute([
                $status,
                $priority,
                $assignee,
                $publicChange ? $now : $ticket['updated_at'],
                $assignee !== $ticket['assignee_id'] ? $now : $ticket['staff_updated_at'],
                $id,
            ]);
            return $this->loadTicket($id, $user);
        }, 'BEGIN IMMEDIATE');
    }

    private function findTicket(string $id, array $user): array
    {
        [$ticketScope, $params] = $this->access->ticketScope($user);
        $query = $this->db->prepare(self::summarySql() . " WHERE tickets.id = ? AND $ticketScope");
        $query->execute([$id, ...$params]);
        $row = $query->fetch();
        if (!$row) {
            throw new Problem(404, 'Ticket not found.');
        }
        return $row;
    }

    private function loadTicket(string $id, array $user): array
    {
        $staff = TicketAccess::isStaff($user);
        $row = $this->findTicket($id, $user);
        $ticket = self::summary($row, $staff);
        $ticket['organization'] = $row['organization_id'] === null ? null : [
            'id' => $row['organization_id'], 'name' => $row['organization_name'],
        ];
        if ($this->access->canManageObservers($row, $user)) {
            $ticket['observers'] = $this->observers($id);
        }
        $entryScope = $this->access->entryScope($user);
        $query = $this->db->prepare("SELECT replies.id, replies.type, replies.message, replies.created_at, replies.is_markdown, users.id AS author_id,
                    users.name AS author_name, users.role AS author_role
                FROM replies JOIN users ON users.id = replies.author_id
                WHERE replies.ticket_id = ? AND $entryScope ORDER BY replies.sequence");
        $query->execute([$id]);
        $rows = $query->fetchAll();
        $query = $this->db->prepare("SELECT attachments.entry_id, attachments.id, attachments.filename, attachments.size
                FROM replies JOIN attachments ON attachments.entry_id = replies.id
                WHERE replies.ticket_id = ? AND $entryScope ORDER BY attachments.sequence");
        $query->execute([$id]);
        $attachments = [];
        foreach ($query as $file) {
            $attachments[$file['entry_id']][] = self::attachmentData($file['id'], $file['filename'], $file['size']);
        }
        $ticket['timeline'] = array_map(
            static fn (array $row): array => self::entryData(
                $row['id'],
                $row['type'],
                $row['message'],
                $row['created_at'],
                ['id' => $row['author_id'], 'name' => $row['author_name'], 'role' => $row['author_role']],
                $attachments[$row['id']] ?? [],
                (bool) $row['is_markdown'],
            ),
            $rows,
        );
        return $ticket;
    }

    private function insertEntry(
        string $ticketId,
        array $user,
        string $type,
        string $message,
        string $now,
        array $files,
        bool $isMarkdown,
    ): array {
        $id = self::id();
        $this->db->prepare(
            'INSERT INTO replies (id, ticket_id, author_id, type, message, created_at, is_markdown) VALUES (?, ?, ?, ?, ?, ?, ?)'
        )->execute([$id, $ticketId, $user['id'], $type, $message, $now, (int) $isMarkdown]);
        $attachments = [];
        if ($files) {
            $insert = $this->db->prepare('INSERT INTO attachments (id, entry_id, filename, size, bytes) VALUES (?, ?, ?, ?, ?)');
            foreach ($files as $file) {
                $fileId = self::id();
                $insert->bindValue(1, $fileId);
                $insert->bindValue(2, $id);
                $insert->bindValue(3, $file['filename']);
                $insert->bindValue(4, $file['size'], PDO::PARAM_INT);
                $insert->bindValue(5, $file['bytes'], PDO::PARAM_LOB);
                $insert->execute();
                $attachments[] = self::attachmentData($fileId, $file['filename'], $file['size']);
            }
        }
        return self::entryData($id, $type, $message, $now, [
            'id' => $user['id'], 'name' => $user['name'], 'role' => $user['role'],
        ], $attachments, $isMarkdown);
    }

    private static function entryData(
        string $id,
        string $type,
        string $message,
        string $createdAt,
        array $author,
        array $attachments,
        bool $isMarkdown,
    ): array
    {
        return [
            'id' => $id,
            'type' => $type,
            'message' => $message,
            'rendered_html' => $isMarkdown ? Markdown::render($message) : Markdown::plainText($message),
            'author' => $author,
            'created_at' => $createdAt,
            'attachments' => $attachments,
        ];
    }

    private static function attachmentData(string $id, string $filename, int $size): array
    {
        return ['id' => $id, 'filename' => $filename, 'size' => $size];
    }

    private static function summarySql(): string
    {
        // Private activity must not affect customer-visible timestamps or ordering.
        return 'SELECT tickets.*, creator.email AS creator_email, creator.name AS creator_name,
                       assignee.email AS assignee_email, assignee.name AS assignee_name,
                       organizations.name AS organization_name,
                       MAX(tickets.updated_at, COALESCE(tickets.staff_updated_at, tickets.updated_at)) AS staff_activity
                FROM tickets JOIN users AS creator ON creator.id = tickets.creator_id
                LEFT JOIN users AS assignee ON assignee.id = tickets.assignee_id
                LEFT JOIN organizations ON organizations.id = tickets.organization_id';
    }

    private static function summary(array $row, bool $staff): array
    {
        $summary = [
            'id' => $row['id'],
            'subject' => $row['subject'],
            'status' => $row['status'],
            'priority' => $row['priority'],
            'creator' => ['id' => $row['creator_id'], 'email' => $row['creator_email'], 'name' => $row['creator_name']],
            'created_at' => $row['created_at'],
            'updated_at' => $staff ? $row['staff_activity'] : $row['updated_at'],
        ];
        if ($staff) {
            $summary['assignee'] = $row['assignee_id'] === null ? null : [
                'id' => $row['assignee_id'], 'name' => $row['assignee_name'], 'email' => $row['assignee_email'],
            ];
        }
        return $summary;
    }

    private static function requiredText(array $input, string $key, string $label, bool $preserveWhitespace = false): string
    {
        $value = $input[$key] ?? null;
        if (!is_string($value) || preg_match('//u', $value) !== 1 || preg_match('/[^\p{Z}\s]/u', $value) !== 1) {
            throw Problem::field($key, $label . ' is required.');
        }

        return $preserveWhitespace ? $value : preg_replace('/^[\p{Z}\s]+|[\p{Z}\s]+$/u', '', $value);
    }

    private function transaction(callable $work, string $begin = 'BEGIN'): mixed
    {
        $this->db->exec($begin);
        try {
            $result = $work();
            $this->db->exec('COMMIT');
            return $result;
        } catch (Throwable $error) {
            $this->db->exec('ROLLBACK');
            throw $error;
        }
    }

    private static function id(): string
    {
        return bin2hex(random_bytes(16));
    }

    private static function now(): string
    {
        return (new DateTimeImmutable('now', new DateTimeZone('UTC')))->format('Y-m-d\TH:i:s.u\Z');
    }
}
