<?php

declare(strict_types=1);

namespace Relay;

use JsonException;
use stdClass;

final class App
{
    private Session $session;

    public function __construct(private readonly Store $store)
    {
        $this->session = new Session($store);
    }

    public function run(string $method, string $path, bool $isApi): void
    {
        if ($path === '/ready') {
            self::allow($method, 'GET');
            self::json(['status' => 'ready']);
            return;
        }
        if ($isApi) {
            $this->api($method, $path);
            return;
        }
        $this->browser($method, $path);
    }

    private function api(string $method, string $path): void
    {
        if ($path === '/api/customers' && $method === 'POST') {
            $customer = $this->store->createUser(self::body(), 'customer');
            unset($customer['role']);
            self::json($customer, 201);
            return;
        }

        if ($path === '/api/session') {
            self::allow($method, 'GET', 'POST', 'DELETE');
            if ($method === 'POST') {
                $user = $this->store->authenticate(self::body());
                $this->session->signIn($user);
                self::json(['user' => $user]);
                return;
            }
            $user = $this->requireUser();
            if ($method === 'DELETE') {
                $this->session->signOut();
                http_response_code(204);
                return;
            }
            self::json(['user' => $user]);
            return;
        }

        $user = $this->requireUser();

        if ($path === '/api/customers') {
            self::allow($method, 'GET', 'POST');
            self::json($this->store->customers($user));
            return;
        }

        if (preg_match('~^/api/customers/([^/]+)/transfer$~D', $path, $parts)) {
            self::allow($method, 'POST');
            self::json($this->store->transferCustomer(rawurldecode($parts[1]), $user, self::body()));
            return;
        }

        if ($path === '/api/views' || preg_match('~^/api/views/([^/]+)(/tickets)?$~D', $path)) {
            $this->apiViews($method, explode('/', $path), $user);
            return;
        }

        if ($path === '/api/organizations') {
            self::allow($method, 'GET', 'POST');
            if ($method === 'POST') {
                self::json($this->store->createOrganization($user, self::body()), 201);
                return;
            }
            self::json($this->store->organizations($user));
            return;
        }

        if (preg_match('~^/api/organizations/([^/]+)/members(?:/([^/]+))?$~D', $path, $parts)) {
            $id = rawurldecode($parts[1]);
            if (isset($parts[2])) {
                self::allow($method, 'DELETE');
                $this->store->removeMember($id, $user, rawurldecode($parts[2]));
            } else {
                self::allow($method, 'GET', 'PUT');
                if ($method === 'GET') {
                    self::json($this->store->organizationWithMembers($id, $user)['members']);
                    return;
                }
                $this->store->addMember($id, $user, self::body());
            }
            http_response_code(204);
            return;
        }

        if ($path === '/api/tickets') {
            self::allow($method, 'GET', 'POST');
            if ($method === 'POST') {
                [$input, $files] = self::messageBody(1);
                self::json($this->store->createTicket($user, $input, $files), 201);
                return;
            }
            self::json($this->store->tickets($user, $_GET));
            return;
        }

        if ($path === '/api/tickets/export') {
            self::allow($method, 'GET');
            $this->exportTickets($user);
            return;
        }

        if (preg_match('~^/api/tickets/([^/]+)/observers(?:/([^/]+))?$~D', $path, $parts)) {
            $id = rawurldecode($parts[1]);
            if (isset($parts[2])) {
                self::allow($method, 'DELETE');
                $this->store->removeObserver($id, $user, rawurldecode($parts[2]));
            } else {
                self::allow($method, 'PUT');
                $this->store->addObserver($id, $user, self::body());
            }
            http_response_code(204);
            return;
        }

        if (preg_match('~^/api/tickets/([^/]+)/drafts/([^/]+)$~D', $path, $parts)) {
            self::allow($method, 'GET', 'PUT', 'DELETE');
            $id = rawurldecode($parts[1]);
            $kind = rawurldecode($parts[2]);
            if ($method === 'DELETE') {
                $this->store->deleteDraft($id, $user, $kind);
                http_response_code(204);
                return;
            }
            self::json($method === 'PUT'
                ? $this->store->saveDraft($id, $user, $kind, self::body())
                : $this->store->draft($id, $user, $kind));
            return;
        }

        if (preg_match('~^/api/tickets/([^/]+)(?:/(replies|notes))?$~D', $path, $parts)) {
            $id = rawurldecode($parts[1]);
            if (isset($parts[2])) {
                self::allow($method, 'POST');
                $type = $parts[2] === 'notes' ? 'note' : 'reply';
                [$input, $files] = self::messageBody(3);
                self::json($this->store->addEntry($id, $user, $input, $type, $files), 201);
                return;
            }
            self::allow($method, 'GET', 'PATCH');
            self::json($method === 'PATCH'
                ? $this->store->updateTicket($id, $user, self::body())
                : $this->store->ticket($id, $user));
            return;
        }

        if (preg_match('~^/api/attachments/([^/]+)/download$~D', $path, $parts)) {
            self::allow($method, 'GET');
            $file = $this->store->attachment(rawurldecode($parts[1]), $user);
            $filename = str_replace(['"', '\\', '%', '/'], '_', preg_replace('/[^\x20-\x7e]/', '_', $file['filename']));
            header('Content-Type: application/octet-stream');
            header('Content-Length: ' . $file['size']);
            header('Content-Disposition: attachment; filename="' . $filename . '"; filename*=UTF-8'
                . "''" . rawurlencode($file['filename']));
            echo $file['bytes'];
            return;
        }

        throw new Problem(404, 'Endpoint not found.');
    }

    private function apiViews(string $method, array $parts, array $user): void
    {
        if (!isset($parts[3])) {
            self::allow($method, 'GET', 'POST');
            if ($method === 'POST') {
                self::json($this->store->createView($user, self::body()), 201);
            } else {
                self::json($this->store->views($user));
            }
            return;
        }

        $id = rawurldecode($parts[3]);
        if (isset($parts[4])) {
            self::allow($method, 'GET');
            self::json($this->store->viewResults($id, $user, $_GET)['tickets']);
            return;
        }
        self::allow($method, 'GET', 'PATCH', 'DELETE');
        if ($method === 'DELETE') {
            $this->store->deleteView($id, $user);
            http_response_code(204);
            return;
        }
        self::json($method === 'PATCH'
            ? $this->store->updateView($id, $user, self::body())
            : $this->store->view($id, $user));
    }

    private function browser(string $method, string $path): void
    {
        if ($path === '/') {
            self::allow($method, 'GET');
            self::redirect($this->session->user() ? '/tickets' : '/login', 302);
            return;
        }

        if ($path === '/login' || $path === '/register') {
            self::allow($method, 'GET', 'POST');
            if ($this->session->user()) {
                self::redirect('/tickets');
                return;
            }
            $this->accountPage($method, $path === '/register');
            return;
        }

        $user = $this->session->user();
        if (!$user) {
            self::redirect('/login', 302);
            return;
        }

        if ($path === '/logout') {
            self::allow($method, 'POST');
            $this->session->checkToken($_POST['csrf'] ?? null);
            $this->session->signOut();
            $this->session->flash('You signed out.');
            self::redirect('/login');
            return;
        }

        if ($path === '/tickets') {
            self::allow($method, 'GET');
            $this->ticketListPage($user, $_GET);
            return;
        }

        if ($path === '/views' || preg_match('~^/views/[a-f0-9]{32}(?:/(edit|delete|export))?$~D', $path)) {
            $this->browserViews($method, explode('/', $path), $user);
            return;
        }

        if ($path === '/organizations' || preg_match('~^/organizations/[a-f0-9]{32}(?:/members(?:/[a-f0-9]{32}/remove)?)?$~D', $path)) {
            $this->organizationsPage($method, $path, $user);
            return;
        }

        if ($path === '/customers') {
            self::allow($method, 'GET');
            $this->page('customers', 'Customers', $user, ['customers' => $this->store->customers($user)]);
            return;
        }

        if (preg_match('~^/customers/([a-f0-9]{32})(/transfer)?$~D', $path, $parts)) {
            $this->customerPage($method, $parts[1], isset($parts[2]), $user);
            return;
        }

        if ($path === '/tickets/new') {
            self::allow($method, 'GET', 'POST');
            TicketAccess::requireCustomerToOpenTicket($user);
            $error = null;
            if ($method === 'POST') {
                try {
                    Uploads::checkPostSize();
                    $this->session->checkToken($_POST['csrf'] ?? null);
                    $input = $_POST;
                    if (($input['organization_id'] ?? null) === '') {
                        $input['organization_id'] = null;
                    }
                    $ticket = $this->store->createTicket($user, $input, Uploads::read(1));
                    $this->session->flash('Your ticket was opened.');
                    self::redirect('/tickets/' . $ticket['id']);
                    return;
                } catch (Problem $problem) {
                    $error = $problem;
                }
            }
            $this->page('new', 'New ticket', $user, [
                'form' => $_POST, 'organizations' => $this->store->organizations($user),
            ], $error);
            return;
        }

        if (preg_match('~^/tickets/([a-f0-9]{32})(?:/(reply|status|priority|assignment|observers)(?:/([a-f0-9]{32})/remove)?)?$~D', $path, $parts)) {
            $id = $parts[1];
            $formAction = $parts[2] ?? null;
            $observerId = $parts[3] ?? null;
            if ($observerId !== null && $formAction !== 'observers') {
                throw new Problem(404, 'Page not found.');
            }
            self::allow($method, $formAction ? 'POST' : 'GET');
            $error = null;
            if ($formAction) {
                try {
                    if ($formAction === 'reply') {
                        Uploads::checkPostSize();
                    }
                    $this->session->checkToken($_POST['csrf'] ?? null);
                    $this->submitTicketForm($id, $user, $formAction, $_POST, $observerId);
                    self::redirect('/tickets/' . $id);
                    return;
                } catch (Problem $problem) {
                    if (!in_array($problem->status, [413, 422], true)) {
                        throw $problem;
                    }
                    $error = $problem;
                }
            }
            $ticket = $this->store->ticket($id, $user);
            $drafts = ['reply' => $this->store->draft($id, $user, 'reply')];
            if ($user['role'] === 'staff') {
                $drafts['note'] = $this->store->draft($id, $user, 'note');
            }
            $this->page('ticket', $ticket['subject'], $user, [
                'ticket' => $ticket, 'form' => $_POST, 'formAction' => $formAction, 'drafts' => $drafts,
                'staff' => $user['role'] === 'staff' ? $this->store->staff() : [],
                'observerCandidates' => $this->store->observerCandidates($id, $user),
            ], $error);
            return;
        }

        throw new Problem(404, 'Page not found.');
    }

    private function ticketListPage(array $user, array $query, ?string $viewId = null, ?Problem $saveError = null): void
    {
        $staff = TicketAccess::isStaff($user);
        $filters = self::browserFilters($query);
        $pagination = array_intersect_key($query, ['page_size' => true, 'cursor' => true]) + ['page_size' => '25'];
        $error = $saveError;
        $queue = null;
        $results = ['items' => [], 'next_cursor' => null];
        if ($viewId !== null) {
            $saved = $this->store->viewResults($viewId, $user, $pagination);
            $queue = $saved['view'];
            $filters = (array) $queue['filters'];
            $results = $saved['tickets'];
        } else {
            try {
                $results = $this->store->tickets($user, $filters + $pagination);
            } catch (Problem $problem) {
                $error = $problem;
            }
        }

        $nextUrl = null;
        if ($results['next_cursor'] !== null) {
            $nextQuery = ($queue === null ? $filters : []) + [
                'page_size' => $pagination['page_size'], 'cursor' => $results['next_cursor'],
            ];
            $nextUrl = self::withQuery($queue === null ? '/tickets' : '/views/' . $viewId, $nextQuery);
        }
        $exportUrl = null;
        if ($staff && !$error) {
            $exportUrl = $queue === null
                ? self::withQuery('/api/tickets/export', $filters)
                : '/views/' . $viewId . '/export';
        }

        $this->page('tickets', $queue['name'] ?? ($staff ? 'All tickets' : 'My tickets'), $user, [
            'tickets' => $results['items'],
            'filters' => $filters,
            'staff' => $staff ? $this->store->staff() : [],
            'organizations' => $staff ? $this->store->organizations($user) : [],
            'views' => $staff ? $this->store->views($user) : [],
            'queue' => $queue,
            'viewName' => $saveError ? ($_POST['name'] ?? '') : '',
            'nextUrl' => $nextUrl,
            'exportUrl' => $exportUrl,
        ], $error);
    }

    private function browserViews(string $method, array $parts, array $user): void
    {
        TicketAccess::requireStaff($user, 'Only staff can use saved views.');
        $id = $parts[2] ?? null;
        $action = $parts[3] ?? null;
        if ($id === null) {
            self::allow($method, 'POST');
            $this->session->checkToken($_POST['csrf'] ?? null);
            try {
                $view = $this->store->createView($user, [
                    'name' => $_POST['name'] ?? null, 'filters' => (object) self::browserFilters($_POST),
                ]);
            } catch (Problem $problem) {
                $this->ticketListPage($user, $_POST, saveError: $problem);
                return;
            }
            $this->session->flash('View saved.');
            self::redirect('/views/' . $view['id']);
            return;
        }
        if ($action === null) {
            self::allow($method, 'GET');
            $this->ticketListPage($user, $_GET, $id);
            return;
        }
        if ($action === 'export') {
            self::allow($method, 'GET');
            $this->exportTickets($user, $id);
            return;
        }
        if ($action === 'delete') {
            self::allow($method, 'POST');
            $this->session->checkToken($_POST['csrf'] ?? null);
            $this->store->deleteView($id, $user);
            $this->session->flash('View deleted.');
            self::redirect('/tickets');
            return;
        }

        self::allow($method, 'GET', 'POST');
        $view = $this->store->view($id, $user);
        $filters = (array) $view['filters'];
        $form = ['name' => $view['name']];
        $error = null;
        if ($method === 'POST') {
            $this->session->checkToken($_POST['csrf'] ?? null);
            $form = $_POST;
            $changes = ['name' => $_POST['name'] ?? null];
            $newFilters = self::browserFilters($_POST);
            if ($newFilters !== self::browserFilters($filters)) {
                $changes['filters'] = (object) $newFilters;
            }
            $filters = $newFilters;
            try {
                $this->store->updateView($id, $user, $changes);
                $this->session->flash('View updated.');
                self::redirect('/views/' . $id);
                return;
            } catch (Problem $problem) {
                if (!in_array($problem->status, [409, 422], true)) {
                    throw $problem;
                }
                $error = $problem;
            }
        }
        $this->page('edit-view', 'Edit saved view', $user, [
            'id' => $id,
            'form' => $form,
            'filters' => $filters,
            'staff' => $this->store->staff(),
            'organizations' => $this->store->organizations($user),
        ], $error);
    }

    private static function browserFilters(array $input): array
    {
        $defaults = array_fill_keys(Store::FILTER_KEYS, '');
        return array_filter(
            array_replace($defaults, array_intersect_key($input, $defaults)),
            static fn (mixed $value): bool => $value !== '',
        );
    }

    private static function withQuery(string $path, array $query): string
    {
        return $query ? $path . '?' . http_build_query($query, encoding_type: PHP_QUERY_RFC3986) : $path;
    }

    private function submitTicketForm(string $id, array $user, string $action, array $form, ?string $observerId): void
    {
        if ($action === 'reply') {
            $type = $form['type'] ?? 'reply';
            if ($type !== 'reply' && $type !== 'note') {
                throw Problem::field('type', 'Choose Reply or Internal note.');
            }
            $this->store->addEntry($id, $user, $form, $type, Uploads::read(3));
            $this->session->flash($type === 'note' ? 'Internal note added.' : 'Your reply was sent.');
            return;
        }

        if ($action === 'observers') {
            if ($observerId === null) {
                $this->store->addObserver($id, $user, $form);
                $this->session->flash('Observer added.');
            } else {
                $this->store->removeObserver($id, $user, $observerId);
                $this->session->flash('Observer removed.');
            }
            return;
        }

        $changes = match ($action) {
            'status' => ['status' => $form['status'] ?? null],
            'priority' => ['priority' => $form['priority'] ?? null],
            'assignment' => ['assignee_id' => ($form['assignee_id'] ?? '') === '' ? null : $form['assignee_id']],
        };
        $ticket = $this->store->updateTicket($id, $user, $changes);
        $this->session->flash(match ($action) {
            'status' => 'Status updated to ' . Store::STATUSES[$ticket['status']] . '.',
            'priority' => 'Priority updated to ' . Store::PRIORITIES[$ticket['priority']] . '.',
            'assignment' => $ticket['assignee'] === null ? 'Assignment cleared.' : 'Assigned to ' . $ticket['assignee']['name'] . '.',
        });
    }

    private function organizationsPage(string $method, string $path, array $user): void
    {
        TicketAccess::requireStaff($user, 'Only staff can manage organizations.');
        $parts = explode('/', $path);
        $id = $parts[2] ?? null;
        $memberAction = isset($parts[3]);
        $customerId = $parts[4] ?? null;
        if ($id === null) {
            self::allow($method, 'GET', 'POST');
        } else {
            self::allow($method, $memberAction ? 'POST' : 'GET');
        }
        $error = null;
        if ($method === 'POST') {
            $this->session->checkToken($_POST['csrf'] ?? null);
            try {
                if ($id === null) {
                    $organization = $this->store->createOrganization($user, $_POST);
                    $id = $organization['id'];
                    $this->session->flash('Organization created.');
                } elseif ($customerId === null) {
                    $this->store->addMember($id, $user, $_POST);
                    $this->session->flash('Member added.');
                } else {
                    $this->store->removeMember($id, $user, $customerId);
                    $this->session->flash('Member removed. Their observer access to this organization’s tickets was revoked.');
                }
                self::redirect('/organizations/' . $id);
                return;
            } catch (Problem $problem) {
                if ($problem->status !== 422) {
                    throw $problem;
                }
                $error = $problem;
            }
        }
        if ($id === null) {
            $this->page('organizations', 'Organizations', $user, [
                'organizations' => $this->store->organizations($user), 'form' => $_POST,
            ], $error);
            return;
        }
        $data = $this->store->organizationWithMembers($id, $user);
        $this->page('organization', $data['organization']['name'], $user, [...$data, 'form' => $_POST], $error);
    }

    private function customerPage(string $method, string $id, bool $transfer, array $user): void
    {
        self::allow($method, $transfer ? 'POST' : 'GET');
        $error = null;
        if ($transfer) {
            $this->session->checkToken($_POST['csrf'] ?? null);
            try {
                if (($_POST['confirm_transfer'] ?? null) !== '1') {
                    throw Problem::field('confirm_transfer', 'Confirm the account transfer to continue.');
                }
                $result = $this->store->transferCustomer($id, $user, [
                    'replacement_email' => $_POST['replacement_email'] ?? null,
                    'keep_former_active' => ($_POST['keep_former_active'] ?? null) === '1',
                ]);
                $count = $result['transferred_ticket_count'];
                $tickets = $count === 1 ? 'ticket' : 'tickets';
                $accountStatus = $result['disabled'] ? 'disabled' : 'still active';
                $this->session->flash("Account transferred. {$count} {$tickets} reassigned. The former account is {$accountStatus}.");
                self::redirect('/customers/' . $id);
                return;
            } catch (Problem $problem) {
                if (!in_array($problem->status, [409, 422], true)) {
                    throw $problem;
                }
                $error = $problem;
            }
        }
        $customer = $this->store->customer($id, $user);
        $this->page('customer', $customer['name'], $user, ['customer' => $customer, 'form' => $_POST], $error);
    }

    private function accountPage(string $method, bool $register): void
    {
        $error = null;
        if ($method === 'POST') {
            $this->session->checkToken($_POST['csrf'] ?? null);
            try {
                if ($register) {
                    $user = $this->store->createUser($_POST, 'customer');
                    $this->session->signIn($user);
                    $this->session->flash('Your customer account was created.');
                } else {
                    $this->session->signIn($this->store->authenticate($_POST));
                    $this->session->flash('You signed in.');
                }
                self::redirect('/tickets');
                return;
            } catch (Problem $problem) {
                $error = $problem;
            }
        }
        $this->page('account', $register ? 'Create an account' : 'Sign in', null, [
            'register' => $register, 'form' => $_POST,
        ], $error);
    }

    private function page(string $view, string $title, ?array $user, array $data = [], ?Problem $error = null): void
    {
        if ($error) {
            http_response_code($error->status);
        }
        View::render($view, $title, $user, $data, $this->session->token(), $this->session->takeFlash(), $error);
    }

    public static function errorPage(int $status, string $message): void
    {
        http_response_code($status);
        View::render('error', 'Request unavailable', null, ['message' => $message]);
    }

    private function requireUser(): array
    {
        return $this->session->user() ?? throw new Problem(401, 'Sign in to continue.');
    }

    private function exportTickets(array $user, ?string $viewId = null): void
    {
        $rows = $this->store->exportTickets($user, $_GET, $viewId);
        header('Content-Type: text/csv; charset=utf-8');
        header('Content-Disposition: attachment; filename="relay-tickets.csv"');
        $stream = fopen('php://output', 'wb');
        fputcsv($stream, [
            'ticket_id', 'subject', 'status', 'priority', 'customer_email', 'organization', 'assignee_email',
            'created_at', 'updated_at',
        ], escape: '', eol: "\r\n");
        foreach ($rows as $row) {
            fputcsv($stream, $row, escape: '', eol: "\r\n");
        }
        fclose($stream);
    }

    private static function body(): array
    {
        if (self::contentType() !== 'application/json') {
            throw new Problem(415, 'Use Content-Type application/json.');
        }
        try {
            $value = json_decode(file_get_contents('php://input'), false, 512, JSON_THROW_ON_ERROR);
        } catch (JsonException) {
            throw new Problem(400, 'Send a valid JSON object.');
        }
        if (!$value instanceof stdClass) {
            throw new Problem(400, 'Send a valid JSON object.');
        }
        return get_object_vars($value);
    }

    private static function messageBody(int $limit): array
    {
        if (self::contentType() === 'multipart/form-data') {
            Uploads::checkPostSize();
            return [$_POST, Uploads::read($limit)];
        }
        return [self::body(), []];
    }

    private static function contentType(): string
    {
        return strtolower(trim(explode(';', $_SERVER['CONTENT_TYPE'] ?? '', 2)[0]));
    }

    private static function allow(string $method, string ...$allowed): void
    {
        if (!in_array($method, $allowed, true)) {
            header('Allow: ' . implode(', ', $allowed));
            throw new Problem(405, 'Method not allowed.');
        }
    }

    private static function redirect(string $path, int $status = 303): void
    {
        header('Location: ' . $path, true, $status);
    }

    public static function json(array $data, int $status = 200): void
    {
        http_response_code($status);
        header('Content-Type: application/json; charset=utf-8');
        echo json_encode($data, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    }
}
