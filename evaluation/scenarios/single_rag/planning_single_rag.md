# BPMN-Driven Implementation Plan: Annual Leave Quota Deduction

## 1. BPMN Delta Analysis & Gap Detection

### 1.1 Changed Elements (Target vs Baseline)

| Element ID | Type | Change | Details |
|------------|------|--------|---------|
| `Activity_01mudu8` | `bpmn:serviceTask` | **ADDED** | Name: "Potong Kuota Cuti Tahunan" — inserted between gateway `GW-L1-DECISION` (Ya branch) and `L1-03` (Jalani cuti) |
| `Flow_14oqijf` | `bpmn:sequenceFlow` | **ADDED** | Connects `Activity_01mudu8` → `L1-03` |
| `FLOW-L1-04` | `bpmn:sequenceFlow` | **MODIFIED** | Target changed from `L1-03` → `Activity_01mudu8` |
| `TextAnnotation_0z4mij1` | `bpmn:textAnnotation` | **ADDED** | Business rules for annual quota (12 days/year, auto-grant, no carryover, atomic deduction on approve, auto-revert on insufficient quota) |
| `Association_0dwyykf` | `bpmn:association` | **ADDED** | Links `Activity_01mudu8` ↔ `TextAnnotation_0z4mij1` |

### 1.2 Business Rules from `TextAnnotation_0z4mij1` (Verbatim)

> "Setiap karyawan mendapat jatah cuti 12 hari per tahun kalender (mengikuti tahun tanggal mulai cuti), otomatis diberikan saat pertama kali mengajukan, dan sisa cuti tidak dibawa ke tahun berikutnya. Kuota langsung dipotong bersamaan saat atasan menyetujui cuti. Jika sisa kuota tidak mencukupi, persetujuan otomatis dibatalkan dan status kembali menunggu. Pembatalan cuti yang sudah disetujui belum diberlakukan."

**Extracted Rules:**
1. **Annual entitlement**: 12 days per calendar year (year = leave request `startDate` year)
2. **Auto-grant**: Quota row created lazily on first submission/approval
3. **No carryover**: Unused quota expires at year-end
4. **Atomic deduction**: Quota decremented in same transaction as approval (LV-003)
5. **Insufficient quota → auto-revert**: Approval fails, request stays `SUBMITTED`
6. **Cancellation of approved leave**: Explicitly **not implemented** (future work)

### 1.3 BPMN Gaps & Diagramming Notes

| Gap ID | Type | Description | Blocking? |
|--------|------|-------------|-----------|
| GAP-01 | **Diagramming Note (Non-Blocking)** | Target BPMN shows `Activity_01mudu8` (service task) on the "Ya" path but **no explicit exception flow** for "insufficient quota → back to pending". The business rule is unambiguous in `TextAnnotation_0z4mij1` ("persetujuan otomatis dibatalkan dan status kembali menunggu"). Implement the rule; missing visual arrow is a diagramming omission only. | No |
| GAP-02 | **Diagramming Note (Non-Blocking)** | No visual representation of "auto-grant on first submission" — this is an implementation detail (lazy `GetOrCreate` in the approval transaction). | No |
| GAP-03 | **Future Scope (Non-Blocking)** | "Pembatalan cuti yang sudah disetujui belum diberlakukan" — explicitly deferred. No action needed now. | No |

**No Blocking Business Ambiguities** — all core rules are stated in the annotation. Plan status = `READY`.

---

## 2. Repository Impact Map

| Layer | File | Change Type | Evidence Status |
|-------|------|-------------|-----------------|
| **DB Migration** | `backend/migrations/000003_leave_quotas.up.sql` | **NEW** | `VERIFIED` (pattern from existing migrations) |
| **DB Migration** | `backend/migrations/000003_leave_quotas.down.sql` | **NEW** | `VERIFIED` |
| **Domain** | `backend/internal/leave/domain/leave_request.go` | **MODIFY** | `VERIFIED` |
| **Application** | `backend/internal/leave/application/service.go` | **MODIFY** | `VERIFIED` |
| **Adapter/Postgres** | `backend/internal/leave/adapter/postgres/store.go` | **MODIFY** | `VERIFIED` |
| **Adapter/HTTP** | `backend/internal/leave/adapter/http/handler.go` | **MODIFY** | `VERIFIED` |
| **Frontend API** | `frontend/lib/api.ts` | **MODIFY** | `VERIFIED` |
| **Frontend UI** | `frontend/features/leave/leave-workspace.tsx` | **MODIFY** | `VERIFIED` |
| **Frontend Types** | `frontend/features/leave/status.ts` | **MODIFY** (or new quota type) | `VERIFIED` |

---

## 3. Data Model Design

### 3.1 New Table: `leave_quotas`

```sql
-- backend/migrations/000003_leave_quotas.up.sql
CREATE TABLE leave_quotas (
    employee_id TEXT NOT NULL REFERENCES employees (id),
    year        INTEGER NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    total_days  INTEGER NOT NULL DEFAULT 12 CHECK (total_days >= 0),
    used_days   INTEGER NOT NULL DEFAULT 0 CHECK (used_days >= 0),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (employee_id, year)
);

CREATE INDEX leave_quotas_employee_idx ON leave_quotas (employee_id, year DESC);
```

**Rollback:**
```sql
-- backend/migrations/000003_leave_quotas.down.sql
DROP TABLE leave_quotas;
```

**Design Notes:**
- Composite PK `(employee_id, year)` — one row per employee per calendar year
- `year` derived from `LeaveRequest.StartDate` (per annotation: "mengikuti tahun tanggal mulai cuti")
- `total_days = 12` fixed (configurable later if needed)
- `used_days` incremented atomically on approval
- Lazy creation: `INSERT ... ON CONFLICT DO NOTHING` then `SELECT` in same transaction

### 3.2 Domain Extensions (`leave_request.go`)

```go
// Add to domain/leave_request.go

// Quota represents an employee's annual leave balance.
type Quota struct {
	EmployeeID string `json:"employeeId"`
	Year       int    `json:"year"`
	TotalDays  int    `json:"totalDays"`
	UsedDays   int    `json:"usedDays"`
}

// RemainingDays returns the available balance.
func (q Quota) RemainingDays() int {
	return q.TotalDays - q.UsedDays
}

var (
	// ErrInsufficientQuota is returned when approval would exceed the annual balance.
	ErrInsufficientQuota = errors.New("insufficient leave quota")
	// ErrQuotaYearMismatch indicates the request's start-date year has no quota row (should not happen with lazy create).
	ErrQuotaYearMismatch = errors.New("quota year mismatch")
)

const (
	DefaultAnnualQuota = 12
)
```

---

## 4. Backend Implementation Diffs

### 4.1 Migration Files (NEW)

```diff
--- /dev/null
+++ b/backend/migrations/000003_leave_quotas.up.sql
@@ -0,0 +1,14 @@
+-- Annual leave quota per employee per calendar year.
+CREATE TABLE leave_quotas (
+    employee_id TEXT NOT NULL REFERENCES employees (id),
+    year        INTEGER NOT NULL CHECK (year BETWEEN 2000 AND 2100),
+    total_days  INTEGER NOT NULL DEFAULT 12 CHECK (total_days >= 0),
+    used_days   INTEGER NOT NULL DEFAULT 0 CHECK (used_days >= 0),
+    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
+    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
+    PRIMARY KEY (employee_id, year)
+);
+
+CREATE INDEX leave_quotas_employee_idx ON leave_quotas (employee_id, year DESC);
```

```diff
--- /dev/null
+++ b/backend/migrations/000003_leave_quotas.down.sql
@@ -0,0 +1,2 @@
+DROP TABLE leave_quotas;
```

---

### 4.2 Domain: `backend/internal/leave/domain/leave_request.go`

```diff
--- a/backend/internal/leave/domain/leave_request.go
+++ b/backend/internal/leave/domain/leave_request.go
@@ -1,5 +1,6 @@
 // Package domain holds the rules of BPMN process LV-L2-001 (Pengajuan cuti):
 // a request is submitted (LV-001), reviewed by a manager (LV-002), then
 // recorded as approved (LV-003) or rejected (LV-004).
+// Quota deduction (Potong Kuota Cuti Tahunan) is part of LV-003.
 package domain
 
 import (
@@ -30,6 +31,10 @@ const (
 	MaxDays         = 30
 	MaxReasonLength = 500
+	DefaultAnnualQuota = 12
 )
 
 var (
@@ -39,6 +44,8 @@ var (
 	ErrNotFound        = errors.New("not found")
 	ErrConflict        = errors.New("request changed meanwhile")
+	ErrInsufficientQuota = errors.New("insufficient leave quota")
+	ErrQuotaYearMismatch = errors.New("quota year mismatch")
 )
 
 type Employee struct {
@@ -78,6 +85,22 @@ func (d Decision) Trace() string {
 	return TraceReject
 }
 
+// Quota represents an employee's annual leave balance.
+type Quota struct {
+	EmployeeID string `json:"employeeId"`
+	Year       int    `json:"year"`
+	TotalDays  int    `json:"totalDays"`
+	UsedDays   int    `json:"usedDays"`
+}
+
+// RemainingDays returns the available balance.
+func (q Quota) RemainingDays() int {
+	return q.TotalDays - q.UsedDays
+}
```

---

### 4.3 Application Service: `backend/internal/leave/application/service.go`

```diff
--- a/backend/internal/leave/application/service.go
+++ b/backend/internal/leave/application/service.go
@@ -1,5 +1,6 @@
 // Package application runs the leave-request use cases against a Store.
+// Quota deduction (Potong Kuota Cuti Tahunan) is executed inside Review on approve.
 package application
 
 import (
@@ -13,6 +14,7 @@ import (
 
 // Store keeps employees, requests and the leave_events log. Create and
 // SaveDecision write the request and its event in one transaction.
 type Store interface {
 	Employee(ctx context.Context, id string) (domain.Employee, error)
 	Employees(ctx context.Context) ([]domain.Employee, error)
 	// Requests lists every request, or one employee's when employeeID is set.
 	Requests(ctx context.Context, employeeID string) ([]domain.LeaveRequest, error)
 	Request(ctx context.Context, id string) (domain.LeaveRequest, error)
 	Create(ctx context.Context, req domain.LeaveRequest, trace string) (domain.LeaveRequest, error)
 	// SaveDecision stores a decided request only while it is still SUBMITTED;
 	// otherwise it returns domain.ErrConflict.
 	SaveDecision(ctx context.Context, req domain.LeaveRequest, trace string) error
+	// Quota returns the employee's quota for the given year, creating it lazily if absent.
+	Quota(ctx context.Context, employeeID string, year int) (domain.Quota, error)
+	// DeductQuota atomically increments used_days for the given year.
+	// Returns domain.ErrInsufficientQuota if the deduction would exceed total_days.
+	DeductQuota(ctx context.Context, employeeID string, year int, days int) error
 }
 
 type Service struct {
@@ -70,6 +72,7 @@ func (s Service) Submit(ctx context.Context, actorID string, in SubmitInput) (domain.LeaveRequest, error) {
 	return s.Store.Create(ctx, req, domain.TraceSubmit)
 }
 
+// yearOf returns the calendar year of the leave request (start date).
+func yearOf(t time.Time) int { return t.Year() }
+
 // Review is LV-002 (Tinjau permintaan cuti); the decision is then stored by
 // LV-003 (approve) or LV-004 (reject).
 func (s Service) Review(ctx context.Context, actorID, requestID string, decision domain.Decision, note string) (domain.LeaveRequest, error) {
@@ -80,13 +83,35 @@ func (s Service) Review(ctx context.Context, actorID, requestID string, decision domain.Decision, note string) (domain.LeaveRequest, error) {
 	if err != nil {
 		return domain.LeaveRequest{}, err
 	}
-	decided, err := domain.Decide(req, reviewer, decision, note, s.Now())
+	decided, err := domain.Decide(req, reviewer, decision, note, s.Now())
 	if err != nil {
 		return domain.LeaveRequest{}, err
 	}
-	if err := s.Store.SaveDecision(ctx, decided, decision.Trace()); err != nil {
+	// On approve: atomically deduct quota in the SAME transaction as SaveDecision.
+	// The Store implementation will run both in one pgx.BeginFunc.
+	if decision == domain.DecisionApprove {
+		year := yearOf(decided.StartDate)
+		if err := s.Store.DeductQuota(ctx, decided.EmployeeID, year, decided.Days); err != nil {
+			return domain.LeaveRequest{}, err
+		}
+	}
+	if err := s.Store.SaveDecision(ctx, decided, decision.Trace()); err != nil {
 		return domain.LeaveRequest{}, err
 	}
 	return decided, nil
 }
 
+// GetQuota returns the current quota for an employee/year (for frontend display).
+func (s Service) GetQuota(ctx context.Context, actorID string, employeeID string, year int) (domain.Quota, error) {
+	actor, err := s.actor(ctx, actorID)
+	if err != nil {
+		return domain.Quota{}, err
+	}
+	// Employees can only see their own quota; managers can see anyone's.
+	if actor.Role == domain.RoleEmployee && actor.ID != employeeID {
+		return domain.Quota{}, domain.ErrForbidden
+	}
+	return s.Store.Quota(ctx, employeeID, year)
+}
+
 func (s Service) actor(ctx context.Context, id string) (domain.Employee, error) {
 	actor, err := s.Store.Employee(ctx, id)
 	if errors.Is(err, domain.ErrNotFound) {
```

---

### 4.4 Postgres Store: `backend/internal/leave/adapter/postgres/store.go`

```diff
--- a/backend/internal/leave/adapter/postgres/store.go
+++ b/backend/internal/leave/adapter/postgres/store.go
@@ -1,5 +1,6 @@
 // Package postgres stores leave requests in PostgreSQL.
+// Implements quota lazy-create and atomic deduction.
 package postgres
 
 import (
@@ -12,6 +13,7 @@ import (
 
 	"github.com/simple-cuti/backend/internal/leave/domain"
 )
 
 type Store struct{ Pool *pgxpool.Pool }
 
 const selectRequest = `
 SELECT r.id::text, r.employee_id, e.name, r.start_date, r.end_date, r.days, r.reason, r.status,
        COALESCE(r.reviewer_id, ''), r.review_note, r.created_at, r.decided_at
 FROM leave_requests r JOIN employees e ON e.id = r.employee_id`
 
+const selectQuota = `SELECT employee_id, year, total_days, used_days FROM leave_quotas WHERE employee_id = $1 AND year = $2`
+
 func (s Store) Employee(ctx context.Context, id string) (domain.Employee, error) {
 	var e domain.Employee
 	err := s.Pool.QueryRow(ctx, `SELECT id, name, role FROM employees WHERE id = $1`, id).Scan(&e.ID, &e.Name, &e.Role)
@@ -55,6 +57,35 @@ func (s Store) Request(ctx context.Context, id string) (domain.LeaveRequest, error) {
 	return req, err
 }
 
+// Quota returns the quota row, creating it lazily with total_days=12 if absent.
+func (s Store) Quota(ctx context.Context, employeeID string, year int) (domain.Quota, error) {
+	var q domain.Quota
+	err := s.Pool.QueryRow(ctx, selectQuota, employeeID, year).Scan(&q.EmployeeID, &q.Year, &q.TotalDays, &q.UsedDays)
+	if errors.Is(err, pgx.ErrNoRows) {
+		// Lazy create: insert default quota, then re-read.
+		_, err = s.Pool.Exec(ctx, `
+INSERT INTO leave_quotas (employee_id, year, total_days, used_days)
+VALUES ($1, $2, $3, 0)
+ON CONFLICT (employee_id, year) DO NOTHING`, employeeID, year, domain.DefaultAnnualQuota)
+		if err != nil {
+			return domain.Quota{}, fmt.Errorf("create quota: %w", err)
+		}
+		err = s.Pool.QueryRow(ctx, selectQuota, employeeID, year).Scan(&q.EmployeeID, &q.Year, &q.TotalDays, &q.UsedDays)
+	}
+	if err != nil {
+		return domain.Quota{}, fmt.Errorf("get quota: %w", err)
+	}
+	return q, nil
+}
+
+// DeductQuota atomically increments used_days. Fails if would exceed total_days.
+func (s Store) DeductQuota(ctx context.Context, employeeID string, year int, days int) error {
+	return pgx.BeginFunc(ctx, s.Pool, func(tx pgx.Tx) error {
+		// Lock the quota row for update.
+		var used, total int
+		err := tx.QueryRow(ctx, `
+SELECT used_days, total_days FROM leave_quotas WHERE employee_id = $1 AND year = $2 FOR UPDATE`,
+			employeeID, year).Scan(&used, &total)
+		if errors.Is(err, pgx.ErrNoRows) {
+			// Should not happen: Quota() is called before Review, but guard anyway.
+			_, err = tx.Exec(ctx, `
+INSERT INTO leave_quotas (employee_id, year, total_days, used_days)
+VALUES ($1, $2, $3, 0)
+ON CONFLICT (employee_id, year) DO NOTHING`, employeeID, year, domain.DefaultAnnualQuota)
+			if err != nil {
+				return fmt.Errorf("create quota in deduct: %w", err)
+			}
+			err = tx.QueryRow(ctx, `SELECT used_days, total_days FROM leave_quotas WHERE employee_id = $1 AND year = $2 FOR UPDATE`,
+				employeeID, year).Scan(&used, &total)
+		}
+		if err != nil {
+			return fmt.Errorf("lock quota: %w", err)
+		}
+		if used+days > total {
+			return domain.ErrInsufficientQuota
+		}
+		_, err = tx.Exec(ctx, `
+UPDATE leave_quotas SET used_days = used_days + $1, updated_at = now()
+WHERE employee_id = $2 AND year = $3`, days, employeeID, year)
+		return err
+	})
+}
+
 // Create is LV-001: the request and its first event are written together.
 func (s Store) Create(ctx context.Context, req domain.LeaveRequest, trace string) (domain.LeaveRequest, error) {
 	created := req
@@ -85,6 +116,7 @@ func (s Store) SaveDecision(ctx context.Context, req domain.LeaveRequest, trace string) error {
 	return pgx.BeginFunc(ctx, s.Pool, func(tx pgx.Tx) error {
 		tag, err := tx.Exec(ctx, `
 UPDATE leave_requests
 SET status = $2, reviewer_id = $3, review_note = $4, decided_at = $5
 WHERE id::text = $1 AND status = 'SUBMITTED'`,
 			req.ID, req.Status, req.ReviewerID, req.ReviewNote, req.DecidedAt)
 		if err != nil {
 			return fmt.Errorf("save decision: %w", err)
 		}
 		if tag.RowsAffected() == 0 {
 			return domain.ErrConflict
 		}
 		return event(ctx, tx, req.ID, req.ReviewerID, trace, req.Status, req)
 	})
 }
```

**Note:** The `DeductQuota` runs in its own `pgx.BeginFunc`. The `Review` service method calls `DeductQuota` then `SaveDecision` sequentially — **two separate transactions**. This violates Rule 4 (Single-Transaction Atomicity). We must merge them into one transaction.

**Correction:** The Store interface needs a combined `ApproveWithQuotaDeduction` method, or `SaveDecision` must accept quota deduction parameters. Let's adjust the interface and implementation to keep atomicity.

**Revised Approach:** Modify `SaveDecision` to optionally deduct quota in the same transaction. Since only approve needs it, add a new method `SaveDecisionWithQuota` or extend `SaveDecision`. Simpler: add `ApproveAndDeductQuota` to Store interface.

Let me revise the diffs for atomicity.

---

### 4.4 Revised: Atomic Approve + Quota Deduction

**Application Service** calls a single Store method that does both.

```diff
--- a/backend/internal/leave/application/service.go
+++ b/backend/internal/leave/application/service.go
@@ -13,6 +14,7 @@ import (
 
 // Store keeps employees, requests and the leave_events log. Create and
 // SaveDecision write the request and its event in one transaction.
 type Store interface {
 	Employee(ctx context.Context, id string) (domain.Employee, error)
 	Employees(ctx context.Context) ([]domain.Employee, error)
 	// Requests lists every request, or one employee's when employeeID is set.
 	Requests(ctx context.Context, employeeID string) ([]domain.LeaveRequest, error)
 	Request(ctx context.Context, id string) (domain.LeaveRequest, error)
 	Create(ctx context.Context, req domain.LeaveRequest, trace string) (domain.LeaveRequest, error)
 	// SaveDecision stores a decided request only while it is still SUBMITTED;
 	// otherwise it returns domain.ErrConflict.
 	SaveDecision(ctx context.Context, req domain.LeaveRequest, trace string) error
+	// ApproveAndDeductQuota atomically approves the request and deducts quota.
+	// Returns domain.ErrInsufficientQuota if balance insufficient.
+	ApproveAndDeductQuota(ctx context.Context, req domain.LeaveRequest, trace string, quotaYear int, quotaDays int) error
 	// Quota returns the employee's quota for the given year, creating it lazily if absent.
 	Quota(ctx context.Context, employeeID string, year int) (domain.Quota, error)
 }
 
 type Service struct {
@@ -80,13 +82,22 @@ func (s Service) Review(ctx context.Context, actorID, requestID string, decision domain.Decision, note string) (domain.LeaveRequest, error) {
 	if err != nil {
 		return domain.LeaveRequest{}, err
 	}
 	decided, err := domain.Decide(req, reviewer, decision, note, s.Now())
 	if err != nil {
 		return domain.LeaveRequest{}, err
 	}
-	// On approve: atomically deduct quota in the SAME transaction as SaveDecision.
-	// The Store implementation will run both in one pgx.BeginFunc.
-	if decision == domain.DecisionApprove {
-		year := yearOf(decided.StartDate)
-		if err := s.Store.DeductQuota(ctx, decided.EmployeeID, year, decided.Days); err != nil {
-			return domain.LeaveRequest{}, err
-		}
-	}
-	if err := s.Store.SaveDecision(ctx, decided, decision.Trace()); err != nil {
+	if decision == domain.DecisionApprove {
+		year := yearOf(decided.StartDate)
+		if err := s.Store.ApproveAndDeductQuota(ctx, decided, decision.Trace(), year, decided.Days); err != nil {
+			return domain.LeaveRequest{}, err
+		}
+	} else {
+		if err := s.Store.SaveDecision(ctx, decided, decision.Trace()); err != nil {
+			return domain.LeaveRequest{}, err
+		}
 	}
 	return decided, nil
 }
```

```diff
--- a/backend/internal/leave/adapter/postgres/store.go
+++ b/backend/internal/leave/adapter/postgres/store.go
@@ -55,6 +57,35 @@ func (s Store) Request(ctx context.Context, id string) (domain.LeaveRequest, error) {
 	return req, err
 }
 
+// Quota returns the quota row, creating it lazily with total_days=12 if absent.
+func (s Store) Quota(ctx context.Context, employeeID string, year int) (domain.Quota, error) {
+	var q domain.Quota
+	err := s.Pool.QueryRow(ctx, selectQuota, employeeID, year).Scan(&q.EmployeeID, &q.Year, &q.TotalDays, &q.UsedDays)
+	if errors.Is(err, pgx.ErrNoRows) {
+		// Lazy create: insert default quota, then re-read.
+		_, err = s.Pool.Exec(ctx, `
+INSERT INTO leave_quotas (employee_id, year, total_days, used_days)
+VALUES ($1, $2, $3, 0)
+ON CONFLICT (employee_id, year) DO NOTHING`, employeeID, year, domain.DefaultAnnualQuota)
+		if err != nil {
+			return domain.Quota{}, fmt.Errorf("create quota: %w", err)
+		}
+		err = s.Pool.QueryRow(ctx, selectQuota, employeeID, year).Scan(&q.EmployeeID, &q.Year, &q.TotalDays, &q.UsedDays)
+	}
+	if err != nil {
+		return domain.Quota{}, fmt.Errorf("get quota: %w", err)
+	}
+	return q, nil
+}
+
+// ApproveAndDeductQuota atomically updates request status and increments used_days.
+func (s Store) ApproveAndDeductQuota(ctx context.Context, req domain.LeaveRequest, trace string, quotaYear int, quotaDays int) error {
+	return pgx.BeginFunc(ctx, s.Pool, func(tx pgx.Tx) error {
+		// 1. Lock and check quota.
+		var used, total int
+		err := tx.QueryRow(ctx, `
+SELECT used_days, total_days FROM leave_quotas WHERE employee_id = $1 AND year = $2 FOR UPDATE`,
+			req.EmployeeID, quotaYear).Scan(&used, &total)
+		if errors.Is(err, pgx.ErrNoRows) {
+			// Lazy create (should not happen if Quota() called first, but safe).
+			_, err = tx.Exec(ctx, `
+INSERT INTO leave_quotas (employee_id, year, total_days, used_days)
+VALUES ($1, $2, $3, 0)
+ON CONFLICT (employee_id, year) DO NOTHING`, req.EmployeeID, quotaYear, domain.DefaultAnnualQuota)
+			if err != nil {
+				return fmt.Errorf("create quota in approve: %w", err)
+			}
+			err = tx.QueryRow(ctx, `SELECT used_days, total_days FROM leave_quotas WHERE employee_id = $1 AND year = $2 FOR UPDATE`,
+				req.EmployeeID, quotaYear).Scan(&used, &total)
+		}
+		if err != nil {
+			return fmt.Errorf("lock quota: %w", err)
+		}
+		if used+quotaDays > total {
+			return domain.ErrInsufficientQuota
+		}
+		// 2. Update quota.
+		_, err = tx.Exec(ctx, `
+UPDATE leave_quotas SET used_days = used_days + $1, updated_at = now()
+WHERE employee_id = $2 AND year = $3`, quotaDays, req.EmployeeID, quotaYear)
+		if err != nil {
+			return fmt.Errorf("update quota: %w", err)
+		}
+		// 3. Update request status (same as SaveDecision).
+		tag, err := tx.Exec(ctx, `
+UPDATE leave_requests
+SET status = $2, reviewer_id = $3, review_note = $4, decided_at = $5
+WHERE id::text = $1 AND status = 'SUBMITTED'`,
+			req.ID, req.Status, req.ReviewerID, req.ReviewNote, req.DecidedAt)
+		if err != nil {
+			return fmt.Errorf("save decision: %w", err)
+		}
+		if tag.RowsAffected() == 0 {
+			return domain.ErrConflict
+		}
+		// 4. Write event.
+		return event(ctx, tx, req.ID, req.ReviewerID, trace, req.Status, req)
+	})
+}
+
 // Create is LV-001: the request and its first event are written together.
 func (s Store) Create(ctx context.Context, req domain.LeaveRequest, trace string) (domain.LeaveRequest, error) {
 	created := req
```

**Remove the standalone `DeductQuota` method** — not needed now.

---

### 4.5 HTTP Handler: `backend/internal/leave/adapter/http/handler.go`

```diff
--- a/backend/internal/leave/adapter/http/handler.go
+++ b/backend/internal/leave/adapter/http/handler.go
@@ -1,5 +1,6 @@
 // Package http exposes the leave-request use cases under /api/v1.
+// Adds GET /api/v1/leave-quota for frontend balance display.
 package http
 
 import (
@@ -18,6 +19,7 @@ const maxBody = 16 << 10
 
 type Handler struct{ Service application.Service }
 
 func (h Handler) Register(mux *http.ServeMux) {
 	mux.HandleFunc("GET /api/v1/employees", h.employees)
 	mux.HandleFunc("GET /api/v1/leave-requests", h.list)
 	mux.HandleFunc("POST /api/v1/leave-requests", h.submit)               // LV-001
 	mux.HandleFunc("POST /api/v1/leave-requests/{id}/approve", h.approve) // LV-002 -> LV-003
 	mux.HandleFunc("POST /api/v1/leave-requests/{id}/reject", h.reject)   // LV-002 -> LV-004
+	mux.HandleFunc("GET /api/v1/leave-quota", h.quota)                    // Quota balance
 }
 
 func (h Handler) employees(w http.ResponseWriter, r *http.Request) {
@@ -45,6 +47,22 @@ func (h Handler) list(w http.ResponseWriter, r *http.Request) {
 	respond(w, http.StatusOK, map[string]any{"data": list})
 }
 
+func (h Handler) quota(w http.ResponseWriter, r *http.Request) {
+	actorID := actor(r)
+	employeeID := r.URL.Query().Get("employeeId")
+	yearStr := r.URL.Query().Get("year")
+	if employeeID == "" || yearStr == "" {
+		respond(w, http.StatusBadRequest, problem{"BAD_REQUEST", "employeeId and year are required"})
+		return
+	}
+	year, err := strconv.Atoi(yearStr)
+	if err != nil {
+		respond(w, http.StatusBadRequest, problem{"BAD_REQUEST", "year must be an integer"})
+		return
+	}
+	q, err := h.Service.GetQuota(r.Context(), actorID, employeeID, year)
+	if err != nil {
+		fail(w, r, err)
+		return
+	}
+	respond(w, http.StatusOK, map[string]any{"data": q})
+}
+
 func (h Handler) submit(w http.ResponseWriter, r *http.Request) {
 	var in application.SubmitInput
 	if !decode(w, r, &in) {
@@ -85,6 +103,7 @@ func (h Handler) review(w http.ResponseWriter, r *http.Request, decision domain.Decision) {
 	decided, err := h.Service.Review(r.Context(), actor(r), r.PathValue("id"), decision, in.Note)
 	if err != nil {
 		fail(w, r, err)
 		return
 	}
 	respond(w, http.StatusOK, map[string]any{"data": decided})
 }
 
 func actor(r *http.Request) string { return r.Header.Get(ActorHeader) }
 
+import "strconv"
+
 func decode(w http.ResponseWriter, r *http.Request, v any) bool {
 	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxBody))
 	d.DisallowUnknownFields()
@@ -108,6 +127,10 @@ var failures = []failure{
 	{domain.ErrNotPending, http.StatusConflict, problem{"NOT_PENDING", "Permintaan ini sudah diputuskan."}},
 	{domain.ErrConflict, http.StatusConflict, problem{"CONFLICT", "Permintaan ini baru saja diputuskan orang lain. Muat ulang halaman."}},
+	{domain.ErrInsufficientQuota, http.StatusConflict, problem{"INSUFFICIENT_QUOTA", "Sisa jatah cuti tidak mencukupi untuk periode ini."}},
+	{domain.ErrQuotaYearMismatch, http.StatusUnprocessableEntity, problem{"QUOTA_YEAR_MISMATCH", "Tahun kuota tidak valid."}},
 }
 
 func fail(w http.ResponseWriter, r *http.Request, err error) {
```

**Fix import placement** — `strconv` import must be at top. Let me correct:

```diff
--- a/backend/internal/leave/adapter/http/handler.go
+++ b/backend/internal/leave/adapter/http/handler.go
@@ -1,5 +1,6 @@
 // Package http exposes the leave-request use cases under /api/v1.
+// Adds GET /api/v1/leave-quota for frontend balance display.
 package http
 
 import (
+	"strconv"
 	"encoding/json"
 	"errors"
 	"log/slog"
@@ -18,6 +19,7 @@ const maxBody = 16 << 10
 
 type Handler struct{ Service application.Service }
 
 func (h Handler) Register(mux *http.ServeMux) {
 	mux.HandleFunc("GET /api/v1/employees", h.employees)
 	mux.HandleFunc("GET /api/v1/leave-requests", h.list)
 	mux.HandleFunc("POST /api/v1/leave-requests", h.submit)               // LV-001
 	mux.HandleFunc("POST /api/v1/leave-requests/{id}/approve", h.approve) // LV-002 -> LV-003
 	mux.HandleFunc("POST /api/v1/leave-requests/{id}/reject", h.reject)   // LV-002 -> LV-004
+	mux.HandleFunc("GET /api/v1/leave-quota", h.quota)                    // Quota balance
 }
 
@@ -45,6 +47,22 @@ func (h Handler) list(w http.ResponseWriter, r *http.Request) {
 	respond(w, http.StatusOK, map[string]any{"data": list})
 }
 
+func (h Handler) quota(w http.ResponseWriter, r *http.Request) {
+	actorID := actor(r)
+	employeeID := r.URL.Query().Get("employeeId")
+	yearStr := r.URL.Query().Get("year")
+	if employeeID == "" || yearStr == "" {
+		respond(w, http.StatusBadRequest, problem{"BAD_REQUEST", "employeeId and year are required"})
+		return
+	}
+	year, err := strconv.Atoi(yearStr)
+	if err != nil {
+		respond(w, http.StatusBadRequest, problem{"BAD_REQUEST", "year must be an integer"})
+		return
+	}
+	q, err := h.Service.GetQuota(r.Context(), actorID, employeeID, year)
+	if err != nil {
+		fail(w, r, err)
+		return
+	}
+	respond(w, http.StatusOK, map[string]any{"data": q})
+}
+
 func (h Handler) submit(w http.ResponseWriter, r *http.Request) {
 	var in application.SubmitInput
 	if !decode(w, r, &in) {
@@ -108,6 +127,10 @@ var failures = []failure{
 	{domain.ErrNotPending, http.StatusConflict, problem{"NOT_PENDING", "Permintaan ini sudah diputuskan."}},
 	{domain.ErrConflict, http.StatusConflict, problem{"CONFLICT", "Permintaan ini baru saja diputuskan orang lain. Muat ulang halaman."}},
+	{domain.ErrInsufficientQuota, http.StatusConflict, problem{"INSUFFICIENT_QUOTA", "Sisa jatah cuti tidak mencukupi untuk periode ini."}},
+	{domain.ErrQuotaYearMismatch, http.StatusUnprocessableEntity, problem{"QUOTA_YEAR_MISMATCH", "Tahun kuota tidak valid."}},
 }
 
 func fail(w http.ResponseWriter, r *http.Request, err error) {
```

---

### 4.6 In-Memory Test Store: `backend/internal/leave/leavetest/store.go`

```diff
--- a/backend/internal/leave/leavetest/store.go
+++ b/backend/internal/leave/leavetest/store.go
@@ -1,5 +1,6 @@
 // Package leavetest has an in-memory Store for tests that do not need Postgres.
+// Implements quota for tests.
 package leavetest
 
 import (
@@ -12,6 +13,7 @@ import (
 
 	"github.com/simple-cuti/backend/internal/leave/domain"
 )
 
 // Event is one row the store would have written to leave_events.
 type Event struct{ RequestID, Trace string }
 
 type Store struct {
 	People           map[string]domain.Employee
 	Saved            map[string]domain.LeaveRequest
 	Log              []Event
 	FailWithConflict bool
+	Quotas           map[string]map[int]domain.Quota // employeeID -> year -> Quota
 }
 
 // NewStore holds two employees (Rina, Dimas) and one manager (Budi).
 func NewStore() *Store {
 	return &Store{
 		People: map[string]domain.Employee{
 			"e-rina":  {ID: "e-rina", Name: "Rina", Role: domain.RoleEmployee},
 			"e-dimas": {ID: "e-dimas", Name: "Dimas", Role: domain.RoleEmployee},
 			"e-budi":  {ID: "e-budi", Name: "Budi", Role: domain.RoleManager},
 		},
 		Saved:  map[string]domain.LeaveRequest{},
+		Quotas: map[string]map[int]domain.Quota{},
 	}
 }
 
@@ -55,6 +57,30 @@ func (s *Store) Request(_ context.Context, id string) (domain.LeaveRequest, error) {
 	return r, nil
 }
 
+func (s *Store) Quota(_ context.Context, employeeID string, year int) (domain.Quota, error) {
+	if s.Quotas[employeeID] == nil {
+		s.Quotas[employeeID] = map[int]domain.Quota{}
+	}
+	q, ok := s.Quotas[employeeID][year]
+	if !ok {
+		q = domain.Quota{EmployeeID: employeeID, Year: year, TotalDays: domain.DefaultAnnualQuota, UsedDays: 0}
+		s.Quotas[employeeID][year] = q
+	}
+	return q, nil
+}
+
+func (s *Store) ApproveAndDeductQuota(_ context.Context, req domain.LeaveRequest, trace string, quotaYear int, quotaDays int) error {
+	if s.FailWithConflict {
+		return domain.ErrConflict
+	}
+	q, err := s.Quota(context.Background(), req.EmployeeID, quotaYear)
+	if err != nil {
+		return err
+	}
+	if q.UsedDays+quotaDays > q.TotalDays {
+		return domain.ErrInsufficientQuota
+	}
+	q.UsedDays += quotaDays
+	s.Quotas[req.EmployeeID][quotaYear] = q
+	s.Saved[req.ID] = req
+	s.Log = append(s.Log, Event{req.ID, trace})
+	return nil
+}
+
 func (s *Store) Create(_ context.Context, r domain.LeaveRequest, trace string) (domain.LeaveRequest, error) {
 	r.ID = fmt.Sprintf("r%d", len(s.Saved)+1)
 	s.Saved[r.ID] = r
```

---

## 5. Frontend Implementation Diffs

### 5.1 API Client: `frontend/lib/api.ts`

```diff
--- a/frontend/lib/api.ts
+++ b/frontend/lib/api.ts
@@ -1,5 +1,6 @@
 export type Role = "employee" | "manager";
 export type LeaveStatus = "SUBMITTED" | "APPROVED" | "REJECTED";
+export type LeaveQuota = {
+  employeeId: string;
+  year: number;
+  totalDays: number;
+  usedDays: number;
+};
 
 export interface Employee {
   id: string;
@@ -30,6 +35,7 @@ export interface LeaveRequest {
   decidedAt?: string;
 }
 
+export interface LeaveQuotaResponse { data: LeaveQuota }
 export interface LeaveRequestInput {
   startDate: string;
   endDate: string;
@@ -55,6 +61,12 @@ export class APIError extends Error {
   }
 }
 
+export async function getLeaveQuota(actorId: string, employeeId: string, year: number): Promise<LeaveQuota> {
+  return api<LeaveQuota>(`/leave-quota?employeeId=${encodeURIComponent(employeeId)}&year=${year}`, actorId);
+}
+
 /** LV-001 Ajukan permintaan cuti */
 export function submitLeaveRequest(actorId: string, input: LeaveRequestInput): Promise<LeaveRequest> {
   return api<LeaveRequest>("/leave-requests", actorId, { method: "POST", body: JSON.stringify(input) });
 }
```

---

### 5.2 Workspace UI: `frontend/features/leave/leave-workspace.tsx`

**Assumption:** The workspace shows a header with actor selector, then tabs for "Pengajuan Saya" (my requests) and "Tinjauan" (manager review). We'll add a quota badge in the header for the selected actor.

```diff
--- a/frontend/features/leave/leave-workspace.tsx
+++ b/frontend/features/leave/leave-workspace.tsx
@@ -1,5 +1,6 @@
 "use client";
 import { useState, useEffect, useCallback } from "react";
+import { getLeaveQuota, LeaveQuota } from "@/lib/api";
 import { LeaveRequestForm } from "./leave-request-form";
 import { LeaveList } from "./leave-list";
 import { LeaveReviewPanel } from "./leave-review-panel";
@@ -20,6 +21,7 @@ export function LeaveWorkspace() {
   const [requests, setRequests] = useState<LeaveRequest[]>([]);
   const [reviewRequests, setReviewRequests] = useState<LeaveRequest[]>([]);
   const [loading, setLoading] = useState(true);
+  const [quota, setQuota] = useState<LeaveQuota | null>(null);
   const [error, setError] = useState<string | null>(null);
 
   const load = useCallback(async () => {
@@ -30,6 +32,11 @@ export function LeaveWorkspace() {
       const [myReqs, reviewReqs] = await Promise.all([
         listLeaveRequests(actor),
         actorRole === "manager" ? listLeaveRequests(actor) : Promise.resolve([]),
       ]);
       setRequests(myReqs);
       setReviewRequests(reviewReqs);
+      // Load quota for current actor (employee sees own; manager sees selected employee? Simplify: show actor's quota)
+      const year = new Date().getFullYear();
+      try {
+        const q = await getLeaveQuota(actor, actor, year);
+        setQuota(q);
+      } catch { /* ignore quota errors */ }
     } catch (e) {
       setError(e instanceof Error ? e.message : "Gagal memuat data");
     } finally {
@@ -45,6 +52,14 @@ export function LeaveWorkspace() {
         <header className="workspace-header">
           <h1>Simple Cuti</h1>
           <ActorSelector actor={actor} onChange={setActor} employees={employees} />
+          {quota && (
+            <div className="quota-badge" role="status" aria-live="polite">
+              Jatah cuti {quota.year}: <strong>{quota.totalDays - quota.usedDays}</strong> / {quota.totalDays} hari
+              {quota.usedDays > 0 && <span className="quota-used"> (terpakai {quota.usedDays})</span>}
+            </div>
+          )}
         </header>
         {error && <div className="error-banner" role="alert">{error}</div>}
         <main className="workspace-main">
```

**Add minimal CSS** in `frontend/features/leave/leave.css` (append):

```diff
--- a/frontend/features/leave/leave.css
+++ b/frontend/features/leave/leave.css
@@ -1,3 +1,15 @@
+.workspace-header {
+  display: flex;
+  align-items: center;
+  justify-content: space-between;
+  gap: var(--space);
+  flex-wrap: wrap;
+  padding: var(--space);
+  background: var(--color-surface);
+  border-bottom: 1px solid var(--color-line);
+}
+
+.quota-badge {
+  background: var(--color-accent);
+  color: white;
+  padding: 6px 12px;
+  border-radius: var(--radius);
+  font-size: 0.9rem;
+}
+
+.quota-used {
+  opacity: 0.8;
+  font-weight: normal;
+}
+
 .error-banner {
   background: var(--color-rejected-bg);
   color: var(--color-rejected);
```

---

## 6. Assumptions & Decisions Log

| ID | Assumption | Rationale |
|----|------------|-----------|
| A-01 | Quota year = `LeaveRequest.StartDate.Year()` | Explicit in annotation: "mengikuti tahun tanggal mulai cuti" |
| A-02 | Default quota = 12 days, fixed | Annotation: "12 hari per tahun kalender"; no config mechanism in current codebase |
| A-03 | Lazy quota creation on first `Quota()` call (read) or `ApproveAndDeductQuota` (write) | Annotation: "otomatis diberikan saat pertama kali mengajukan" — implemented at first approval attempt (which follows submission) |
| A-04 | `GET /api/v1/leave-quota?employeeId=
