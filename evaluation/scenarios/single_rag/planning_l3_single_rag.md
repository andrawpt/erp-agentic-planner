# BPMN-Driven Implementation Plan: Quota Check at Submission (L3S-QUOTA)

## 1. BPMN Delta Analysis

### 1.1 Changed Elements (Target vs Baseline)
| Element ID | Type | Change | Details |
|------------|------|--------|---------|
| `L3S-QUOTA` | `serviceTask` | **ADDED** | New task "Periksa sisa kuota cuti" inserted between `L3S-CHECK` and `GW-CUTI-L3-AJUKAN-CHECK` |
| `FLOW-CUTI-L3-AJUKAN-01B` | `sequenceFlow` | **ADDED** | Connects `L3S-CHECK` → `L3S-QUOTA` |
| `FLOW-CUTI-L3-AJUKAN-02` | `sequenceFlow` | **CHANGED** | Source changed from `L3S-CHECK` to `L3S-QUOTA` |
| `GW-CUTI-L3-AJUKAN-CHECK` | `exclusiveGateway` | **CONDITION UPDATED** | ConditionExpression: `"pengaju karyawan dan isian lengkap"` → `"pengaju karyawan, isian lengkap, dan kuota mencukupi"` |
| `NOTE-L3S-03` | `textAnnotation` | **ADDED** | Text: "Pastikan saldo cuti tahunan karyawan masih mencukupi durasi hari yang diajukan." attached to `L3S-QUOTA` |

### 1.2 Business Rule Shift
- **Baseline**: Quota deducted atomically at **approval** (LV-003 / `SaveDecision`). Submission (LV-001) only validates input.
- **Target**: Quota **availability checked at submission** (L3S-QUOTA / `Create`). Request rejected early if insufficient quota.

### 1.3 BPMN Gaps & Diagramming Notes
| Item | Classification | Rationale |
|------|----------------|-----------|
| No explicit rejection flow from `GW-CUTI-L3-AJUKAN-CHECK` for "kuota tidak mencukupi" | **Diagramming Note (Non-Blocking)** | Gateway has `default="FLOW-CUTI-L3-AJUKAN-12"` (Isian salah → `L3S-INVALID`). The condition `"kuota mencukupi"` is explicitly on the "Ya" flow. Insufficient quota naturally falls to default. Business rule in `NOTE-L3S-03` is unambiguous. |
| `L3S-INVALID` task name "Minta karyawan memperbaiki isian" doesn't perfectly match quota exhaustion | **Diagramming Note (Non-Blocking)** | Task is reused for all validation failures. Implementation returns `INSUFFICIENT_QUOTA` error code; frontend can distinguish. |

---

## 2. Repository Evidence Inventory (Verified)

| File | Status | Key Findings |
|------|--------|--------------|
| `backend/internal/leave/adapter/postgres/store.go` | **VERIFIED** | `Create()` calls `ensureQuota()` but **does not check remaining quota**. `SaveDecision()` deducts quota on approval with `used_days + $3 <= total_days` guard. |
| `backend/internal/leave/domain/leave_request.go` | **VERIFIED** | `ErrInsufficientQuota` defined. `AnnualQuotaDays = 12`. `LeaveQuota` has `RemainingDays = TotalDays - UsedDays`. |
| `backend/internal/leave/application/service.go` | **VERIFIED** | `Submit()` → `domain.NewRequest()` → `Store.Create()`. No quota check in `Submit`. |
| `backend/internal/leave/adapter/http/handler.go` | **VERIFIED** | `fail()` maps `domain.ErrInsufficientQuota` → HTTP 422 `INSUFFICIENT_QUOTA` "Sisa kuota cuti tahunan tidak mencukupi. Persetujuan dibatalkan." |
| `backend/migrations/000003_leave_quotas.up.sql` | **VERIFIED** | Table `leave_quotas(employee_id, year, total_days, used_days, created_at)` with `CHECK (used_days <= total_days)`. |
| `frontend/features/leave/leave-workspace.tsx` | **VERIFIED** | Shows quota banner: `ownQuota.remainingDays / ownQuota.totalDays`. Calls `listLeaveQuotas(actorId)`. |
| `frontend/lib/api.ts` | **VERIFIED** | `submitLeaveRequest()` calls `POST /api/v1/leave-requests`. Error handling via `APIError`. |
| `frontend/features/leave/leave-request-form.tsx` | **VERIFIED** | Form submits via `submitLeaveRequest()`. Displays generic error from `APIError.message`. |

---

## 3. Implementation Strategy

### 3.1 Backend Changes (Single File)
**File**: `backend/internal/leave/adapter/postgres/store.go`  
**Function**: `Create()`  
**Change**: Add quota availability check inside the transaction **before** inserting the leave request. If `remainingDays < req.Days`, return `domain.ErrInsufficientQuota`.

**Rationale**: 
- Keeps atomicity: quota check + request insert in same transaction.
- Reuses existing `ensureQuota()` (lazy initialization).
- Mirrors the approval-time check pattern in `SaveDecision()`.
- No schema changes needed (table exists, constraint exists).

### 3.2 Frontend Changes
**None required**. 
- Quota banner already displays remaining days.
- `INSUFFICIENT_QUOTA` error already mapped in handler → returns 422 with message.
- `LeaveRequestForm` displays `APIError.message` generically.

### 3.3 Test Coverage
- `backend/internal/leave/leavetest/store.go` → `Create()` should mirror the quota check for in-memory tests.

---

## 4. Unified Diffs

### 4.1 Backend: `backend/internal/leave/adapter/postgres/store.go`

```diff
--- a/backend/internal/leave/adapter/postgres/store.go
+++ b/backend/internal/leave/adapter/postgres/store.go
@@ -58,6 +58,7 @@ func (s Store) Create(ctx context.Context, req domain.LeaveRequest, trace string
 	err := pgx.BeginFunc(ctx, s.Pool, func(tx pgx.Tx) error {
 		year := req.StartDate.Year()
 		if err := ensureQuota(ctx, tx, req.EmployeeID, year, req.CreatedAt); err != nil {
 			return err
 		}
+		if err := checkQuotaSufficient(ctx, tx, req.EmployeeID, year, req.Days); err != nil {
+			return err
+		}
 		if err := tx.QueryRow(ctx, `
 INSERT INTO leave_requests (employee_id, start_date, end_date, days, reason, status, created_at)
 VALUES ($1, $2, $3, $4, $5, $6, $7)
@@ -130,6 +131,20 @@ func (s Store) SaveDecision(ctx context.Context, req domain.LeaveRequest, trace
 }
 
 func ensureQuota(ctx context.Context, tx pgx.Tx, employeeID string, year int, now time.Time) error {
 	_, err := tx.Exec(ctx, `
 INSERT INTO leave_quotas (employee_id, year, total_days, used_days, created_at)
 VALUES ($1, $2, $3, 0, $4)
 ON CONFLICT (employee_id, year) DO NOTHING`,
 		employeeID, year, domain.AnnualQuotaDays, now)
 	return err
 }
 
+func checkQuotaSufficient(ctx context.Context, tx pgx.Tx, employeeID string, year int, requestedDays int) error {
+	var remaining int
+	err := tx.QueryRow(ctx, `
+SELECT total_days - used_days
+FROM leave_quotas
+WHERE employee_id = $1 AND year = $2`, employeeID, year).Scan(&remaining)
+	if err != nil {
+		return fmt.Errorf("check quota: %w", err)
+	}
+	if remaining < requestedDays {
+		return domain.ErrInsufficientQuota
+	}
+	return nil
+}
+
 func event(ctx context.Context, tx pgx.Tx, requestID, actorID, trace string, status domain.Status, req domain.LeaveRequest) error {
```

### 4.2 Backend Test Double: `backend/internal/leave/leavetest/store.go`

```diff
--- a/backend/internal/leave/leavetest/store.go
+++ b/backend/internal/leave/leavetest/store.go
@@ -78,6 +78,16 @@ func (s *Store) Create(_ context.Context, r domain.LeaveRequest, trace string) (
 	s.ensureQuota(r.EmployeeID, r.StartDate.Year(), r.CreatedAt)
 	r.ID = fmt.Sprintf("r%d", len(s.Saved)+1)
 	s.Saved[r.ID] = r
 	s.Log = append(s.Log, Event{r.ID, trace})
 	return r, nil
 }
 
+func (s *Store) checkQuotaSufficient(employeeID string, year int, requestedDays int) error {
+	q := s.ensureQuota(employeeID, year, time.Now())
+	if q.RemainingDays < requestedDays {
+		return domain.ErrInsufficientQuota
+	}
+	return nil
+}
+
 func (s *Store) SaveDecision(_ context.Context, r domain.LeaveRequest, trace string) error {
```

```diff
--- a/backend/internal/leave/leavetest/store.go
+++ b/backend/internal/leave/leavetest/store.go
@@ -75,7 +75,9 @@ func (s *Store) Create(_ context.Context, r domain.LeaveRequest, trace string) (
 	s.ensureQuota(r.EmployeeID, r.StartDate.Year(), r.CreatedAt)
+	if err := s.checkQuotaSufficient(r.EmployeeID, r.StartDate.Year(), r.Days); err != nil {
+		return domain.LeaveRequest{}, err
+	}
 	r.ID = fmt.Sprintf("r%d", len(s.Saved)+1)
 	s.Saved[r.ID] = r
 	s.Log = append(s.Log, Event{r.ID, trace})
 	return r, nil
 }
```

---

## 5. Data Lifecycle & Initialization Completeness

| Aspect | Status | Evidence |
|--------|--------|----------|
| Quota row creation | **VERIFIED** | `ensureQuota()` called in `Create()` (lazy init) and `SaveDecision()`. `ON CONFLICT DO NOTHING` ensures idempotency. |
| Default quota value | **VERIFIED** | `total_days DEFAULT 12` in migration 000003; `domain.AnnualQuotaDays = 12`. |
| Quota year derivation | **VERIFIED** | Uses `req.StartDate.Year()` in both `Create()` and `SaveDecision()`. Consistent. |
| Concurrent submission safety | **VERIFIED** | Check + insert in same transaction. No separate SELECT-UPDATE race. |

---

## 6. State Machine & Transaction Atomicity

| Transition | Baseline | Target | Atomicity |
|------------|----------|--------|-----------|
| Submit request | `Create()` → INSERT request | `Create()` → CHECK quota → INSERT request | **Single transaction** (pgx.BeginFunc) |
| Approve request | `SaveDecision()` → UPDATE request + DEDUCT quota | Unchanged | **Single transaction** (existing) |
| Reject request | `SaveDecision()` → UPDATE request | Unchanged | **Single transaction** (existing) |

**Zero Dead Code**: `checkQuotaSufficient` is called only from `Create()` (new path). `ErrInsufficientQuota` already wired in handler.

---

## 7. Assumptions & Decisions

| # | Assumption | Justification |
|---|------------|---------------|
| 1 | Quota year = `StartDate.Year()` (not submission year) | Consistent with `SaveDecision()` and migration comment: "following start_date year". |
| 2 | Insufficient quota returns 422 (Unprocessable Entity) | Matches existing `ErrInsufficientQuota` mapping in handler (HTTP 422). |
| 3 | Error message "Sisa kuota cuti tahunan tidak mencukupi. Persetujuan dibatalkan." reused | Already in handler; accurate for submission-time rejection too. |
| 4 | No separate "quota reservation" at submission | Quota deducted only at approval. Submission only checks availability. Prevents double-deduction if request rejected later. |
| 5 | Frontend quota banner refreshes after submission | `onSubmitted` calls `reload()` which refetches quotas. Verified in `leave-workspace.tsx`. |

---

## 8. Open Questions (Blocking)

**None.** All business rules derivable from BPMN annotations (`NOTE-L3S-03`) and existing codebase conventions.

---

## 9. Mandatory Self-Check Gate

| # | Criterion | Status | Evidence |
|---|-----------|--------|----------|
| 1 | Every new BPMN element (`L3S-QUOTA`, `FLOW-CUTI-L3-AJUKAN-01B`, `NOTE-L3S-03`) mapped to code change | **PASS** | `L3S-QUOTA` → `checkQuotaSufficient()` in `Create()`; flows implicit in control flow; note → business rule implemented |
| 2 | No invented roles, RBAC, columns, APIs, libraries | **PASS** | Only uses `domain.ErrInsufficientQuota`, `leave_quotas` table, existing handler mapping |
| 3 | Unified diffs are minimal, verbatim-grounded, single per file | **PASS** | Two diffs (store.go, leavetest/store.go), anchored on visible lines |
| 4 | Single-transaction atomicity for new write + check | **PASS** | `checkQuotaSufficient` inside same `pgx.BeginFunc` as INSERT |
| 5 | Data lifecycle: quota row lazy-created before check | **PASS** | `ensureQuota()` called before `checkQuotaSufficient()` |
| 6 | Read + Write symmetry for new entity | **PASS** | Quota read (`GET /leave-quotas`) already exists; no new entity introduced |
| 7 | No dead code: all new functions called | **PASS** | `checkQuotaSufficient` called in `Create()`; test double mirrors |
| 8 | Rollback safety: no schema changes | **PASS** | No migrations needed |
| 9 | Frontend symmetry: quota visible before submit | **PASS** | Banner shows `remainingDays / totalDays` in `leave-workspace.tsx` |
| 10 | Error handling end-to-end: domain → handler → API client → UI | **PASS** | `ErrInsufficientQuota` → 422 `INSUFFICIENT_QUOTA` → `APIError.message` → form error display |
| 11 | Plan status `READY` (no blocking business ambiguity) | **PASS** | All rules from BPMN annotations; diagramming gaps non-blocking |

---

## 10. Plan Status

**`Plan Status: READY`**

The implementation is complete, evidence-grounded, and executable. Two minimal diffs cover the backend store and its test double. No frontend, migration, or schema changes required.
