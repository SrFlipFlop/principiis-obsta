<?php

declare(strict_types=1);

namespace Relay;

use PDO;

final class TicketAccess
{
    public function __construct(private readonly PDO $db)
    {
    }

    public static function isStaff(array $user): bool
    {
        return $user['role'] === 'staff';
    }

    public static function requireStaff(array $user, string $message): void
    {
        if (!self::isStaff($user)) {
            throw new Problem(403, $message);
        }
    }

    public static function requireCustomerToOpenTicket(array $user): void
    {
        if ($user['role'] !== 'customer') {
            throw new Problem(403, 'Only customers can open tickets.');
        }
    }

    /** @return array{string, list<string>} SQL predicate for the tickets table and its bound parameters. */
    public function ticketScope(array $user): array
    {
        if (self::isStaff($user)) {
            return ['1 = 1', []];
        }
        // Check account status in the same snapshot as the ticket, in case a transfer overlapped session lookup.
        return [
            'EXISTS (SELECT 1 FROM users WHERE users.id = ? AND users.active = 1)
            AND (tickets.creator_id = ? OR EXISTS (
                SELECT 1 FROM ticket_observers
                WHERE ticket_observers.ticket_id = tickets.id AND ticket_observers.customer_id = ?
            ))',
            [$user['id'], $user['id'], $user['id']],
        ];
    }

    /** SQL predicate for replies on tickets within ticketScope. */
    public function entryScope(array $user): string
    {
        return self::isStaff($user) ? '1 = 1' : "replies.type = 'reply'";
    }

    public function requireEntryAuthor(array $user, string $type): void
    {
        if ($type === 'note') {
            self::requireStaff($user, 'Only staff can add internal notes.');
        }
    }

    public function requireDraftKind(array $user, string $kind): void
    {
        if (!in_array($kind, ['reply', 'note'], true)) {
            throw new Problem(404, 'Draft type not found.');
        }
        if ($kind === 'note') {
            self::requireStaff($user, 'Only staff can use internal note drafts.');
        }
    }

    public function isOrganizationMember(string $organizationId, string $customerId): bool
    {
        $query = $this->db->prepare('SELECT 1 FROM organization_members WHERE organization_id = ? AND customer_id = ?');
        $query->execute([$organizationId, $customerId]);
        return $query->fetchColumn() !== false;
    }

    public function canManageObservers(array $ticket, array $user): bool
    {
        return $ticket['organization_id'] !== null
            && (self::isStaff($user) || $ticket['creator_id'] === $user['id']);
    }

    public function requireObserverManagement(array $ticket, array $user): string
    {
        if ($ticket['organization_id'] === null) {
            throw new Problem(422, 'Only organization tickets can have observers.');
        }
        if (!$this->canManageObservers($ticket, $user)) {
            throw new Problem(403, 'Only the ticket creator and staff can manage observers.');
        }
        return $ticket['organization_id'];
    }

    /** Check whether an authorized observer manager can also invite new observers. */
    public function canInviteObservers(string $organizationId, array $user): bool
    {
        return self::isStaff($user) || $this->isOrganizationMember($organizationId, $user['id']);
    }

    public function requireObserverInvitation(array $ticket, array $user, string $customerId): string
    {
        $organizationId = $this->requireObserverManagement($ticket, $user);
        if (!$this->canInviteObservers($organizationId, $user)) {
            throw new Problem(403, 'You must be a current organization member to add observers.');
        }
        if (!$this->isOrganizationMember($organizationId, $customerId)) {
            throw Problem::field('customer_id', 'Select a current organization member.');
        }
        return $organizationId;
    }
}
