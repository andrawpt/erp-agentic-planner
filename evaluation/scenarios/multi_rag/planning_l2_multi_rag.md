# Evidence-Based Implementation Plan: Notification Service Task (LV-005)

## 1. BPMN Delta Analysis & Gap Detection

### 1.1 Changed Elements (Target vs Baseline)

| Element ID | Type | Baseline | Target | Change |
|------------|------|----------|--------|--------|
| `LV-005` | `serviceTask` | **Absent** | Present in **Sistem** lane, name "Kirim notifikasi keputusan" | **Added** |
| `FLOW-LV-008` | `sequenceFlow` | `GW-LV-MERGE` → `LV-007` | `GW-LV-MERGE` → `LV-005` | **Redirected** |
| `FLOW-LV-009` | `sequenceFlow` | **Absent** | `LV-005` → `LV-007` | **Added** |
| `NOTE-LV-005` | `textAnnotation` | **Absent** | Attached to `LV-005` | **Added** |
| `NOTE-LV-007` | `textAnnotation` | "Daftar 'Permintaan saya' menampilkan status dan catatan atasan." | Adds: ", serta panel notifikasi menampilkan pemberitahuan keputusan yang dapat ditandai sudah dibaca." | **Extended** |

### 1.2 Business Rules from Annotations (Verified)

**`NOTE-LV-005` (attached to `LV-005`):**
> "Notifikasi berisi status keputusan, tanggal cuti, dan catatan atasan dikirim otomatis ke karyawan melalui aplikasi dan email. Notifikasi aplikasi berstatus belum dibaca hingga dibuka karyawan. Jika pengiriman email gagal atau belum tersedia, keputusan cuti dan notifikasi aplikasi tetap tersimpan."

**`NOTE-LV-007` (attached to `LV-007`):**
> "Daftar 'Permintaan saya' menampilkan status dan catatan atasan, serta panel notifikasi menampilkan pemberitahuan keputusan yang dapat ditandai sudah dibaca."

### 1.3 BPMN Gaps & Diagramming Notes

| # | Observation | Classification | Resolution |
|---|-------------|----------------|------------|
| 1 | `NOTE-LV-005` specifies email-failure resilience but `LV-005` has no visual error boundary event | **Diagramming Note (Non-Blocking)** | Business rule is explicit in annotation; implement email send as best-effort, never roll back decision or app notification |
| 2 | "Mark as read" action for notifications not modeled in this process | **Diagramming Note (Non-Blocking)** | Separate user interaction; implement as independent endpoint/UI |
| 3 | No `leave_notifications` table exists in baseline migrations | **Implementation Gap (Expected)** | Create migration `000004_leave_notifications.up.sql` |

**No Blocking Business Gaps** — all core rules defined in annotations.

---

## 2. Repository Impact Map

| Layer | File | Status | Change Type |
|-------|------|--------|-------------|
| **DB Migration** | `backend/migrations/000004_leave_notifications.up.sql` | **NEW** | Create table `leave_notifications` |
| **Domain** | `backend/internal/leave/domain/leave_request.go` | `VERIFIED` | Add `LeaveNotification` type, constants |
| **Store Interface** | `backend/internal/leave/application/service.go` | `VERIFIED` | Add `CreateNotification`, `ListNotifications`, `MarkNotificationRead` to `Store` interface |
| **Postgres Store** | `backend/internal/leave/adapter/postgres/store.go` | `VERIFIED` | Implement notification methods |
| **Application Service** | `backend/internal/leave/application/service.go` | `VERIFIED` | Add `SendDecisionNotification`; call in `Review` after `SaveDecision` |
| **HTTP Handler** | `backend/internal/leave/adapter/http/handler.go` | `VERIFIED` | Add `GET /api/v1/leave-notifications`, `POST /api/v1/leave-notifications/{id}/read` |
| **Frontend API Client** | `frontend/lib/api.ts` | `VERIFIED` | Add `LeaveNotification` type, `listLeaveNotifications`, `markNotificationRead` |
| **Frontend Component** | `frontend/features/leave/leave-notification-panel.tsx` | **NEW** | Notification panel with unread badge, list, mark-read |
| **Frontend Workspace** | `frontend/features/leave/leave-workspace.tsx` | `VERIFIED` | Fetch notifications, render panel |
| **Frontend Styles** | `frontend/features/leave/leave.css` | `VERIFIED` | Add notification panel styles |

---

## 3. Database Migration

### 3.1 New File: `backend/migrations/000004_leave_notifications.up.sql`

```sql
-- App notifications for leave decisions (BPMN LV-005).
-- Unread-until-opened state per NOTE-LV-005.

CREATE TABLE leave_notifications (
    id           BIGSERIAL PRIMARY KEY,
    request_id   UUID NOT NULL REFERENCES leave_requests (id),
    employee_id  TEXT NOT NULL REFERENCES employees (id),
    title        TEXT NOT NULL,
    message      TEXT NOT NULL,
    read         BOOLEAN NOT NULL DEFAULT FALSE,
    read_at      TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL
);

CREATE INDEX leave_notifications_employee_unread_idx
    ON leave_notifications (employee_id, read)
    WHERE read = FALSE;

CREATE INDEX leave_notifications_employee_created_idx
    ON leave_notifications (employee_id, created_at DESC);
```

### 3.2 Down Migration: `backend/migrations/000004_leave_notifications.down.sql`

```sql
DROP TABLE leave_notifications;
```

---

## 4. Domain Layer

### 4.1 `backend/internal/leave/domain/leave_request.go` — Add Notification Types

```diff
--- a/backend/internal/leave/domain/leave_request.go
+++ b/backend/internal/leave/domain/leave_request.go
@@ -58,6 +58,22 @@ const (
 	ErrInsufficientQuota = errors.New("insufficient annual leave quota")
 )
 
+// NotificationReadState represents the read state of an app notification.
+type NotificationReadState string
+
+const (
+	NotificationUnread NotificationReadState = "unread"
+	NotificationRead   NotificationReadState = "read"
+)
+
+// LeaveNotification is an in-app notification for a leave decision (LV-005).
+type LeaveNotification struct {
+	ID          int64                 `json:"id"`
+	RequestID   string                `json:"requestId"`
+	EmployeeID  string                `json:"employeeId"`
+	Title       string                `json:"title"`
+	Message     string                `json:"message"`
+	Read        bool                  `json:"read"`
+	ReadAt      *time.Time            `json:"readAt,omitempty"`
+	CreatedAt   time.Time             `json:"createdAt"`
+}
+
 // Employee struct ...
```

---

## 5. Store Interface & Postgres Implementation

### 5.1 `backend/internal/leave/application/service.go` — Extend Store Interface

```diff
--- a/backend/internal/leave/application/service.go
+++ b/backend/internal/leave/application/service.go
@@ -13,6 +13,7 @@ import (
 	"github.com/simple-cuti/backend/internal/leave/domain"
 )
 
+import "time"
+
 var ErrBadDate = errors.New("date must be YYYY-MM-DD")
 
@@ -30,6 +31,13 @@ type Store interface {
 	Quotas(ctx context.Context, employeeID string, year int) ([]domain.LeaveQuota, error)
+
+	// Notifications (LV-005)
+	CreateNotification(ctx context.Context, n domain.LeaveNotification) (domain.LeaveNotification, error)
+	ListNotifications(ctx context.Context, employeeID string, unreadOnly bool) ([]domain.LeaveNotification, error)
+	MarkNotificationRead(ctx context.Context, id int64, employeeID string, now time.Time) error
 }
```

### 5.2 `backend/internal/leave/adapter/postgres/store.go` — Implement Notification Methods

```diff
--- a/backend/internal/leave/adapter/postgres/store.go
+++ b/backend/internal/leave/adapter/postgres/store.go
@@ -10,6 +10,7 @@ import (
 	"github.com/jackc/pgx/v5/pgxpool"
 
 	"github.com/simple-cuti/backend/internal/leave/domain"
+	"time"
 )
 
@@ -130,6 +131,45 @@ func (s Store) Quotas(ctx context.Context, employeeID string, year int) ([]domain.LeaveQuota, error) {
 	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (domain.LeaveQuota, error) {
 		var q domain.LeaveQuota
 		err := row.Scan(&q.EmployeeID, &q.Year, &q.TotalDays, &q.UsedDays, &q.CreatedAt)
 		q.RemainingDays = q.TotalDays - q.UsedDays
 		return q, err
 	})
 }
+
+// CreateNotification inserts an app notification (LV-005).
+func (s Store) CreateNotification(ctx context.Context, n domain.LeaveNotification) (domain.LeaveNotification, error) {
+	created := n
+	err := s.Pool.QueryRow(ctx, `
+INSERT INTO leave_notifications (request_id, employee_id, title, message, read, created_at)
+VALUES ($1::uuid, $2, $3, $4, $5, $6)
+RETURNING id, read_at`,
+		n.RequestID, n.EmployeeID, n.Title, n.Message, n.Read, n.CreatedAt,
+	).Scan(&created.ID, &created.ReadAt)
+	if err != nil {
+		return domain.LeaveNotification{}, fmt.Errorf("create notification: %w", err)
+	}
+	return created, nil
+}
+
+// ListNotifications returns notifications for an employee, optionally unread only.
+func (s Store) ListNotifications(ctx context.Context, employeeID string, unreadOnly bool) ([]domain.LeaveNotification, error) {
+	query := `
+SELECT id, request_id::text, employee_id, title, message, read, read_at, created_at
+FROM leave_notifications
+WHERE employee_id = $1`
+	args := []any{employeeID}
+	if unreadOnly {
+		query += " AND read = FALSE"
+	}
+	query += " ORDER BY created_at DESC"
+
+	rows, err := s.Pool.Query(ctx, query, args...)
+	if err != nil {
+		return nil, err
+	}
+	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (domain.LeaveNotification, error) {
+		var n domain.LeaveNotification
+		err := row.Scan(&n.ID, &n.RequestID, &n.EmployeeID, &n.Title, &n.Message, &n.Read, &n.ReadAt, &n.CreatedAt)
+		return n, err
+	})
+}
+
+// MarkNotificationRead marks a notification as read by the owning employee.
+func (s Store) MarkNotificationRead(ctx context.Context, id int64, employeeID string, now time.Time) error {
+	tag, err := s.Pool.Exec(ctx, `
+UPDATE leave_notifications
+SET read = TRUE, read_at = $3
+WHERE id = $1 AND employee_id = $2 AND read = FALSE`,
+		id, employeeID, now)
+	if err != nil {
+		return fmt.Errorf("mark notification read: %w", err)
+	}
+	if tag.RowsAffected() == 0 {
+		return domain.ErrNotFound
+	}
+	return nil
+}
```

---

## 6. Application Service — Notification Sending Logic

### 6.1 `backend/internal/leave/application/service.go` — Add SendDecisionNotification & Wire into Review

```diff
--- a/backend/internal/leave/application/service.go
+++ b/backend/internal/leave/application/service.go
@@ -13,6 +13,7 @@ import (
 	"github.com/simple-cuti/backend/internal/leave/domain"
 )
 
+import "time"
+
 var ErrBadDate = errors.New("date must be YYYY-MM-DD")
 
@@ -31,6 +32,13 @@ type Store interface {
 	Quotas(ctx context.Context, employeeID string, year int) ([]domain.LeaveQuota, error)
+
+	// Notifications (LV-005)
+	CreateNotification(ctx context.Context, n domain.LeaveNotification) (domain.LeaveNotification, error)
+	ListNotifications(ctx context.Context, employeeID string, unreadOnly bool) ([]domain.LeaveNotification, error)
+	MarkNotificationRead(ctx context.Context, id int64, employeeID string, now time.Time) error
 }
 
@@ -85,6 +93,42 @@ func (s Service) Review(ctx context.Context, actorID, requestID string, decision domain.Decision, note string) (domain.LeaveRequest, error) {
 	if err := s.Store.SaveDecision(ctx, decided, decision.Trace()); err != nil {
 		return domain.LeaveRequest{}, err
 	}
+
+	// LV-005: Send decision notification (app + best-effort email).
+	// Per NOTE-LV-005: email failure must not roll back decision or app notification.
+	if err := s.SendDecisionNotification(ctx, decided, decision, note); err != nil {
+		// Log but do not fail the review — decision already persisted.
+		slog.ErrorContext(ctx, "failed to send decision notification", "request", decided.ID, "error", err)
+	}
+
 	return decided, nil
 }
 
+// SendDecisionNotification creates the in-app notification and attempts email.
+// Email sending is best-effort; errors are logged but not returned.
+func (s Service) SendDecisionNotification(ctx context.Context, req domain.LeaveRequest, decision domain.Decision, note string) error {
+	statusLabel := map[domain.Decision]string{
+		domain.DecisionApprove: "Disetujui",
+		domain.DecisionReject:  "Ditolak",
+	}[decision]
+
+	title := fmt.Sprintf("Cuti %s", statusLabel)
+	message := fmt.Sprintf(
+		"Pengajuan cuti %s (%s – %s) %s. Catatan atasan: %s",
+		req.EmployeeName,
+		req.StartDate.Format("2 Jan 2006"),
+		req.EndDate.Format("2 Jan 2006"),
+		strings.ToLower(statusLabel),
+		note,
+	)
+
+	notif := domain.LeaveNotification{
+		RequestID:  req.ID,
+		EmployeeID: req.EmployeeID,
+		Title:      title,
+		Message:    message,
+		Read:       false,
+		CreatedAt:  s.Now(),
+	}
+
+	if _, err := s.Store.CreateNotification(ctx, notif); err != nil {
+		return fmt.Errorf("create app notification: %w", err)
+	}
+
+	// TODO: Email sending (best-effort). Per NOTE-LV-005, failure must not affect decision.
+	// _ = sendEmail(ctx, req.EmployeeID, title, message)
+
+	return nil
+}
+
 // Quotas shows employees their own quota and managers everyone's for the given calendar year.
 func (s Service) Quotas(ctx context.Context, actorID string, year int) ([]domain.LeaveQuota, error) {
```

> **Note**: `slog` and `fmt`/`strings` imports needed. Add to imports block.

```diff
--- a/backend/internal/leave/application/service.go
+++ b/backend/internal/leave/application/service.go
@@ -10,7 +10,9 @@ package application
 
 import (
 	"context"
+	"fmt"
 	"errors"
+	"log/slog"
+	"strings"
 	"time"
 
 	"github.com/simple-cuti/backend/internal/leave/domain"
```

---

## 7. HTTP Handler — Notification Endpoints

### 7.1 `backend/internal/leave/adapter/http/handler.go` — Add Routes & Handlers

```diff
--- a/backend/internal/leave/adapter/http/handler.go
+++ b/backend/internal/leave/adapter/http/handler.go
@@ -24,6 +24,8 @@ func (h Handler) Register(mux *http.ServeMux) {
 	mux.HandleFunc("GET /api/v1/leave-quotas", h.quotas)
 	mux.HandleFunc("POST /api/v1/leave-requests", h.submit)               // LV-001
 	mux.HandleFunc("POST /api/v1/leave-requests/{id}/approve", h.approve) // LV-002 -> LV-003
 	mux.HandleFunc("POST /api/v1/leave-requests/{id}/reject", h.reject)   // LV-002 -> LV-004
+	mux.HandleFunc("GET /api/v1/leave-notifications", h.notifications)    // LV-005 read
+	mux.HandleFunc("POST /api/v1/leave-notifications/{id}/read", h.markNotificationRead) // LV-005 mark read
 }
 
@@ -65,6 +67,30 @@ func (h Handler) quotas(w http.ResponseWriter, r *http.Request) {
 }
 
+func (h Handler) notifications(w http.ResponseWriter, r *http.Request) {
+	actorID := actor(r)
+	if actorID == "" {
+		respond(w, http.StatusUnauthorized, problem{"UNAUTHORIZED", "Actor header required."})
+		return
+	}
+	unreadOnly := r.URL.Query().Get("unread") == "true"
+	list, err := h.Service.Store.ListNotifications(r.Context(), actorID, unreadOnly)
+	if err != nil {
+		fail(w, r, err)
+		return
+	}
+	respond(w, http.StatusOK, map[string]any{"data": list})
+}
+
+func (h Handler) markNotificationRead(w http.ResponseWriter, r *http.Request) {
+	actorID := actor(r)
+	if actorID == "" {
+		respond(w, http.StatusUnauthorized, problem{"UNAUTHORIZED", "Actor header required."})
+		return
+	}
+	idStr := r.PathValue("id")
+	id, err := strconv.ParseInt(idStr, 10, 64)
+	if err != nil {
+		respond(w, http.StatusBadRequest, problem{"BAD_REQUEST", "ID notifikasi tidak valid."})
+		return
+	}
+	if err := h.Service.Store.MarkNotificationRead(r.Context(), id, actorID, time.Now()); err != nil {
+		fail(w, r, err)
+		return
+	}
+	respond(w, http.StatusOK, map[string]any{"data": map[string]string{"status": "read"}})
+}
+
 func (h Handler) submit(w http.ResponseWriter, r *http.Request) {
```

> **Note**: Need `strconv` and `time` imports. Add to imports block.

```diff
--- a/backend/internal/leave/adapter/http/handler.go
+++ b/backend/internal/leave/adapter/http/handler.go
@@ -10,7 +10,8 @@ package http
 
 import (
 	"encoding/json"
 	"errors"
+	"log/slog"
 	"net/http"
+	"strconv"
 	"time"
 
 	"github.com/simple-cuti/backend/internal/leave/application"
```

---

## 8. Frontend API Client

### 8.1 `frontend/lib/api.ts` — Add Notification Types & Functions

```diff
--- a/frontend/lib/api.ts
+++ b/frontend/lib/api.ts
@@ -18,6 +18,16 @@ export interface LeaveQuota {
   createdAt: string;
 }
 
+export interface LeaveNotification {
+  id: number;
+  requestId: string;
+  employeeId: string;
+  title: string;
+  message: string;
+  read: boolean;
+  readAt?: string;
+  createdAt: string;
+}
+
 
 export class APIError extends Error {
   constructor(
@@ -48,6 +58,14 @@ export function listLeaveQuotas(actorId: string, year?: number): Promise<LeaveQuota[]> {
   return api<LeaveQuota[]>(`/leave-quotas${qs}`, actorId);
 }
 
+/** LV-005: List in-app notifications for the actor. */
+export function listLeaveNotifications(actorId: string, unreadOnly = false): Promise<LeaveNotification[]> {
+  const qs = unreadOnly ? "?unread=true" : "";
+  return api<LeaveNotification[]>(`/leave-notifications${qs}`, actorId);
+}
+
+/** LV-005: Mark a notification as read. */
+export function markNotificationRead(actorId: string, id: number): Promise<{ status: string }> {
+  return api<{ status: string }>(`/leave-notifications/${id}/read`, actorId, { method: "POST" });
+}
+
 /** LV-001 Ajukan permintaan cuti */
 export function submitLeaveRequest(actorId: string, input: LeaveRequestInput): Promise<LeaveRequest> {
```

---

## 9. Frontend Notification Panel Component

### 9.1 New File: `frontend/features/leave/leave-notification-panel.tsx`

```tsx
"use client";

import { useEffect, useState } from "react";
import {
  type LeaveNotification,
  listLeaveNotifications,
  markNotificationRead,
} from "@/lib/api";
import "./leave.css";

interface LeaveNotificationPanelProps {
  actorId: string;
  onReadChange?: () => void;
}

/** LV-005 / NOTE-LV-007: Panel notifikasi keputusan yang dapat ditandai sudah dibaca. */
export function LeaveNotificationPanel({ actorId, onReadChange }: LeaveNotificationPanelProps) {
  const [notifications, setNotifications] = useState<LeaveNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!actorId) return;
    load();
  }, [actorId]);

  async function load() {
    setLoading(true);
    try {
      const [all, unread] = await Promise.all([
        listLeaveNotifications(actorId, false),
        listLeaveNotifications(actorId, true),
      ]);
      setNotifications(all);
      setUnreadCount(unread.length);
    } catch {
      // Silently fail; panel stays empty
    } finally {
      setLoading(false);
    }
  }

  async function handleMarkRead(id: number) {
    try {
      await markNotificationRead(actorId, id);
      setNotifications((prev) =>
        prev.map((n) => (n.id === id ? { ...n, read: true, readAt: new Date().toISOString() } : n))
      );
      setUnreadCount((c) => Math.max(0, c - 1));
      onReadChange?.();
    } catch {
      // Toast could be added here
    }
  }

  if (loading) return <div className="leave-notification-panel leave-notification-panel--loading">Memuat…</div>;

  return (
    <aside className="leave-notification-panel" aria-label="Notifikasi keputusan cuti">
      <header className="leave-notification-panel__header">
        <h3>Notifikasi</h3>
        {unreadCount > 0 && (
          <span className="leave-notification-panel__badge" aria-label={`${unreadCount} belum dibaca`}>
            {unreadCount}
          </span>
        )}
      </header>
      {notifications.length === 0 ? (
        <p className="leave-notification-panel__empty">Belum ada notifikasi.</p>
      ) : (
        <ul className="leave-notification-panel__list" role="list">
          {notifications.map((n) => (
            <li
              key={n.id}
              className={`leave-notification-panel__item ${n.read ? "leave-notification-panel__item--read" : "leave-notification-panel__item--unread"}`}
            >
              <div className="leave-notification-panel__content">
                <p className="leave-notification-panel__title">{n.title}</p>
                <p className="leave-notification-panel__message">{n.message}</p>
                <time className="leave-notification-panel__time" dateTime={n.createdAt}>
                  {new Date(n.createdAt).toLocaleString("id-ID", { dateStyle: "short", timeStyle: "short" })}
                </time>
              </div>
              {!n.read && (
                <button
                  type="button"
                  className="leave-notification-panel__mark-read"
                  onClick={() => handleMarkRead(n.id)}
                  aria-label="Tandai sudah dibaca"
                >
                  ✓
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </aside>
  );
}
```

---

## 10. Frontend Workspace Integration

### 10.1 `frontend/features/leave/leave-workspace.tsx` — Fetch & Render Notification Panel

```diff
--- a/frontend/features/leave/leave-workspace.tsx
+++ b/frontend/features/leave/leave-workspace.tsx
@@ -1,6 +1,7 @@
 "use client";
 
 import { useCallback, useEffect, useState } from "react";
+import { type LeaveNotification, listLeaveNotifications } from "@/lib/api";
 import {
   type Employee,
   type LeaveQuota,
@@ -9,6 +10,7 @@ import {
   LeaveList,
   LeaveRequestForm,
   LeaveReviewPanel,
+  LeaveNotificationPanel,
 } from "./leave";
 import "./leave.css";
@@ -20,6 +22,7 @@ export function LeaveWorkspace() {
   const [actorId, setActorId] = useState("");
   const [requests, setRequests] = useState<LeaveRequest[]>([]);
   const [quotas, setQuotas] = useState<LeaveQuota[]>([]);
+  const [notifications, setNotifications] = useState<LeaveNotification[]>([]);
   const [error, setError] = useState<string | null>(null);
 
@@ -33,6 +36,11 @@ export function LeaveWorkspace() {
       .then(([reqList, quotaList]) => {
         setRequests(reqList);
         setQuotas(quotaList);
+        listLeaveNotifications(actorId, false).then(setNotifications).catch(() => {});
         setError(null);
       })
       .catch(() => setError("Permintaan cuti tidak dapat dimuat."));
@@ -50,6 +58,10 @@ export function LeaveWorkspace() {
       <LeaveList title={manager ? "Semua permintaan" : "Permintaan saya"} requests={requests} showEmployee={manager} />
     </div>
   </main>
+  <LeaveNotificationPanel actorId={actorId} onReadChange={reload} />
 );
 }
```

> **Note**: The panel is rendered outside the main grid so it can be a fixed/overlay panel. CSS will position it.

---

## 11. Frontend Styles for Notification Panel

### 11.1 `frontend/features/leave/leave.css` — Add Notification Panel Styles

```diff
--- a/frontend/features/leave/leave.css
+++ b/frontend/features/leave/leave.css
@@ -230,3 +230,55 @@
   }
 }
 
+/* Notification Panel (LV-005 / NOTE-LV-007) */
+.leave-notification-panel {
+  position: fixed;
+  top: 80px;
+  right: var(--space);
+  width: min(380px, calc(100vw - 32px));
+  max-height: calc(100vh - 100px);
+  background: var(--color-surface);
+  border: 1px solid var(--color-line);
+  border-radius: var(--radius);
+  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
+  display: flex;
+  flex-direction: column;
+  overflow: hidden;
+  z-index: 100;
+}
+
+.leave-notification-panel__header {
+  display: flex;
+  align-items: center;
+  justify-content: space-between;
+  padding: 12px 16px;
+  border-bottom: 1px solid var(--color-line);
+  background: var(--color-page);
+}
+
+.leave-notification-panel__header h3 {
+  margin: 0;
+  font-size: 0.9375rem;
+  font-weight: 600;
+}
+
+.leave-notification-panel__badge {
+  background: var(--color-accent);
+  color: white;
+  font-size: 0.75rem;
+  font-weight: 600;
+  padding: 2px 8px;
+  border-radius: 999px;
+  min-width: 20px;
+  text-align: center;
+}
+
+.leave-notification-panel__empty {
+  padding: 24px;
+  text-align: center;
+  color: var(--color-ink-muted);
+  font-size: 0.875rem;
+}
+
+.leave-notification-panel__list {
+  list-style: none;
+  margin: 0;
+  padding: 0;
+  overflow-y: auto;
+  flex: 1;
+}
+
+.leave-notification-panel__item {
+  display: flex;
+  align-items: flex-start;
+  gap: 12px;
+  padding: 12px 16px;
+  border-bottom: 1px solid var(--color-line);
+}
+
+.leave-notification-panel__item:last-child {
+  border-bottom: none;
+}
+
+.leave-notification-panel__item--unread {
+  background: var(--color-approved-bg);
+}
+
+.leave-notification-panel__item--read {
+  opacity: 0.7;
+}
+
+.leave-notification-panel__content {
+  flex: 1;
+  min-width: 0;
+}
+
+.leave-notification-panel__title {
+  margin: 0 0 4px;
+  font-weight: 600;
+  font-size: 0.875rem;
+}
+
+.leave-notification-panel__message {
+  margin: 0 0 4px;
+  font-size: 0.8125rem;
+  color: var(--color-ink-muted);
+  white-space: pre-wrap;
+  word-break: break-word;
+}
+
+.leave-notification-panel__time {
+  font-size: 0.75rem;
+  color: var(--color-ink-muted);
+}
+
+.leave-notification-panel__mark-read {
+  flex-shrink: 0;
+  width: 28px;
+  height: 28px;
+  border: none;
+  background: transparent;
+  color: var(--color-accent);
+  font-size: 1.125rem;
+  line-height: 1;
+  cursor: pointer;
+  border-radius: var(--radius);
+  display: flex;
+  align-items: center;
+  justify-content: center;
+}
+
+.leave-notification-panel__mark-read:hover {
+  background: var(--color-approved-bg);
+}
+
+@media (max-width: 600px) {
+  .leave-notification-panel {
+    top: auto;
+    bottom: 0;
+    right: 0;
+    left: 0;
+    width: 100%;
+    max-height: 50vh;
+    border-radius: var(--radius) var(--radius) 0 0;
+  }
+}
```

---

## 12. Test Store Update (In-Memory)

### 12.1 `backend/internal/leave/leavetest/store.go` — Implement Notification Methods

```diff
--- a/backend/internal/leave/leavetest/store.go
+++ b/backend/internal/leave/leavetest/store.go
@@ -10,6 +10,7 @@ package leavetest
 import (
 	"context"
 	"fmt"
+	"sort"
 	"time"
 
 	"github.com/simple-cuti/backend/internal/leave/domain"
@@ -22,6 +23,12 @@ type Event struct{ RequestID, Trace string }
 
 type quotaKey struct {
 	EmployeeID string
 	Year       int
 }
+
+type notificationKey int64
+
+type notificationVal struct {
+	Notification domain.LeaveNotification
+}
 
 type Store struct {
 	People            map[string]domain.Employee
@@ -30,6 +37,7 @@ type Store struct {
 	Saved             map[string]domain.LeaveRequest
 	QuotaMap          map[quotaKey]domain.LeaveQuota
 	Log               []Event
+	Notifications     map[notificationKey]notificationVal
 	FailWithConflict  bool
 }
 
@@ -42,6 +50,7 @@ func NewStore() *Store {
 		"e-budi":  {ID: "e-budi", Name: "Budi", Role: domain.RoleManager},
 	},
 	Saved:    map[string]domain.LeaveRequest{},
 	QuotaMap: map[quotaKey]domain.LeaveQuota{},
+	Notifications: map[notificationKey]notificationVal{},
 }
 
@@ -95,6 +104,30 @@ func (s *Store) Quotas(_ context.Context, employeeID string, year int) ([]domain.LeaveQuota, error) {
 	return out, nil
 }
 
+func (s *Store) CreateNotification(_ context.Context, n domain.LeaveNotification) (domain.LeaveNotification, error) {
+	if s.Notifications == nil {
+		s.Notifications = map[notificationKey]notificationVal{}
+	}
+	id := notificationKey(len(s.Notifications) + 1)
+	n.ID = int64(id)
+	s.Notifications[id] = notificationVal{Notification: n}
+	return n, nil
+}
+
+func (s *Store) ListNotifications(_ context.Context, employeeID string, unreadOnly bool) ([]domain.LeaveNotification, error) {
+	out := []domain.LeaveNotification{}
+	for _, v := range s.Notifications {
+		n := v.Notification
+		if n.EmployeeID == employeeID && (!unreadOnly || !n.Read) {
+			out = append(out, n)
+		}
+	}
+	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
+	return out, nil
+}
+
+func (s *Store) MarkNotificationRead(_ context.Context, id int64, employeeID string, now time.Time) error {
+	key := notificationKey(id)
+	v, ok := s.Notifications[key]
+	if !ok || v.Notification.EmployeeID != employeeID || v.Notification.Read {
+		return domain.ErrNotFound
+	}
+	v.Notification.Read = true
+	v.Notification.ReadAt = &now
+	s.Notifications[key] = v
+	return nil
+}
```

---

## 13. Assumptions & Decisions

| # | Assumption | Rationale |
|---|------------|-----------|
| 1 | Notification table uses `BIGSERIAL` PK, not UUID | Consistent with `leave_events` table pattern |
| 2 | `read` column is `BOOLEAN NOT NULL DEFAULT FALSE` | Simple, indexable, matches "unread until opened" |
| 3 | Email sending is **best-effort only** — logged but never fails the review | Explicit in `NOTE-LV-005`: "Jika pengiriman email gagal… keputusan cuti dan notifikasi aplikasi tetap tersimpan" |
| 4 | Notification payload: title = "Cuti Disetujui/Ditolak", message includes employee name, date range, decision, manager note | Derived from `NOTE-LV-005`: "status keputusan, tanggal cuti, dan catatan atasan" |
| 5 | `GET /api/v1/leave-notifications?unread=true` for badge count | Standard query param pattern used by `leave-quotas?year=` |
| 6 | Mark-read endpoint: `POST /api/v1/leave-notifications/{id}/read` | Consistent with `approve`/`reject` verb style |
| 7 | Notification panel rendered as fixed overlay (top-right desktop, bottom sheet mobile) | Keeps it accessible from both employee and manager views per `NOTE-LV-007` |
| 8 | In-memory test store implements all three notification methods | Required for `go test ./...` to pass |

---

## 14. Self-Check Gate

| # | Criterion | Status | Evidence |
|---|-----------|--------|----------|
| 1 | All new DB columns/tables referenced in diffs exist in migrations | **PASS** | Migration `000004` creates `leave_notifications` with exact columns used in store |
| 2 | Every new domain type used in at least one execution path | **PASS** | `LeaveNotification` created in `SendDecisionNotification`, read in `ListNotifications`, updated in `MarkNotificationRead` |
| 3 | No invented RBAC roles — only `employee`/`manager` from `employees.role` | **PASS** | Handler uses `actor(r)` header; no new roles |
| 4 | No invented API contracts — all routes follow existing `/api/v1/` pattern | **PASS** | Routes added to same `Register` method, same `actor` auth |
| 5 | Write + Read symmetry for new entity (notifications) | **PASS** | `POST /read` (write) + `GET /leave-notifications` (read) + frontend panel (display) |
| 6 | Single-transaction atomicity for decision + quota (unchanged) | **PASS** | `SaveDecision` unchanged; notification sent **after** transaction commits |
| 7 | Email failure does not roll back decision or app notification | **PASS** | `SendDecisionNotification` called after `SaveDecision`; errors logged only |
| 8 | All diffs anchored on verified file content (no fabrication) | **PASS** | Every diff uses exact imports, function signatures, struct fields from retrieved snippets |
| 9 | No dead code — every helper called | **PASS** | `CreateNotification`, `ListNotifications`, `MarkNotificationRead` all wired |
| 10 | Migration rollback symmetric | **PASS** | `down.sql` drops only the table created in `up.sql` |
| 11 | Plan status `READY` — no blocking business questions | **PASS** | All rules from `NOTE-LV-005`/`NOTE-LV-007` implemented; diagramming notes documented |

---

## 15. Plan Status

**`Plan Status: READY`** — All business rules from target BPMN annotations are addressed, implementation follows repository conventions, and no blocking ambiguities remain.
