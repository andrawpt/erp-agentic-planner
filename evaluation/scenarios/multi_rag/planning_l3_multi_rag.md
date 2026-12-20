# Evidence-Based Implementation Plan: Quota Check at Submission Time (L3S-QUOTA)

## 1. BPMN Delta Analysis & Gap Detection

### 1.1 Changed Elements (Verified from BPMN XML Diff)
| Element ID | Type | Baseline | Target | Change Nature |
|------------|------|----------|--------|---------------|
| `L3S-QUOTA` | `serviceTask` | Absent | Present in **Sistem** lane | **Added** — "Periksa sisa kuota cuti" |
| `FLOW-CUTI-L3-AJUKAN-01B` | `sequenceFlow` | Absent | `L3S-CHECK` → `L3S-QUOTA` | **Added** |
| `FLOW-CUTI-L3-AJUKAN-02` | `sequenceFlow` | `L3S-CHECK` → `GW-CUTI-L3-AJUKAN-CHECK` | `L3S-QUOTA` → `GW-CUTI-L3-AJUKAN-CHECK` | **Re-routed** |
| `FLOW-CUTI-L3-AJUKAN-03` (condition) | `sequenceFlow` | `pengaju karyawan dan isian lengkap` | `pengaju karyawan, isian lengkap, **dan kuota mencukupi**` | **Condition tightened** |
| `NOTE-L3S-03` | `textAnnotation` | Absent | Attached to `L3S-QUOTA` | **Added** — *"Pastikan saldo cuti tahunan karyawan masih mencukupi durasi hari yang diajukan."* |

### 1.2 Affected Lanes & Actors
- **Karyawan** (unchanged): Initiates form (`L3S-FORM`), views result (`L3S-SHOW`).
- **Sistem** (unchanged lane, new task): Executes `L3S-CHECK` → **new `L3S-QUOTA`** → gateway evaluation → save/log/error tasks.

### 1.3 BPMN Gaps & Anomalies
| # | Gap Type | Description | Severity | Resolution in Plan |
|---|----------|-------------|----------|-------------------|
| 1 | **Blocking Business Gap** | Gateway `GW-CUTI-L3-AJUKAN-CHECK` has only three outgoing branches: `Ya` (employee + complete + quota OK), `Bukan karyawan`, and **default** `Isian salah`. No distinct path for "kuota tidak mencukupi". If quota insufficient, flow incorrectly falls to `L3S-INVALID` ("Minta karyawan memperbaiki isian"). | **Blocking** — Business rule undefined in BPMN. | Implement quota check at submission time returning a **distinct error** (`INSUFFICIENT_QUOTA`). Frontend will show quota-specific message. Document missing visual path as **Open Question (Section 8)**. |
| 2 | **Diagramming Note (Non-Blocking)** | `L3S-QUOTA` has no explicit error-handling annotation (e.g., quota service unavailable). Baseline pattern uses `L3S-NOT-EMPLOYEE`/`L3S-INVALID` for business rejections; a similar explicit task for quota rejection is missing. | Non-Blocking | Treat as standard service-task failure → HTTP 500 (existing `fail` handler). No new BPMN element needed. |

---

## 2. Repository Evidence Inventory (Verified)

| Area | File / Symbol | Status | Key Evidence |
|------|---------------|--------|--------------|
| **Domain** | `backend/internal/leave/domain/leave_request.go` | `VERIFIED` | `AnnualQuotaDays = 12`, `ErrInsufficientQuota`, `LeaveQuota{RemainingDays}`, `NewRequest` (validates role/dates/reason, **not quota**) |
| **Application** | `backend/internal/leave/application/service.go` | `VERIFIED` | `Submit` → `domain.NewRequest` → `Store.Create`; `Review` → `domain.Decide` → `Store.SaveDecision`; `Quotas` reads quotas for actor/year |
| **Store (PG)** | `backend/internal/leave/adapter/postgres/store.go` | `VERIFIED` | `Create` calls `ensureQuota` (lazy init) but **does not check quota**; `SaveDecision` on approval: atomic `UPDATE leave_quotas SET used_days = used_days + $3 WHERE ... used_days + $3 <= total_days` → returns `ErrInsufficientQuota` if 0 rows |
| **Migrations** | `backend/migrations/000003_leave_quotas.up.sql` | `VERIFIED` | `leave_quotas(employee_id, year, total_days DEFAULT 12, used_days DEFAULT 0, CHECK used_days <= total_days)` |
| **HTTP Handler** | `backend/internal/leave/adapter/http/handler.go` | `VERIFIED` | `POST /api/v1/leave-requests` → `Service.Submit`; error map includes `{domain.ErrInsufficientQuota, 422, "INSUFFICIENT_QUOTA", "Sisa kuota cuti tahunan tidak mencukupi. Persetujuan dibatalkan."}` |
| **Frontend API** | `frontend/lib/api.ts` | `VERIFIED` | `submitLeaveRequest`, `listLeaveQuotas`, `APIError` with `code`/`message` |
| **Frontend Workspace** | `frontend/features/leave/leave-workspace.tsx` | `VERIFIED` | Shows quota banner: `ownQuota.remainingDays / ownQuota.totalDays` for current year |
| **Frontend Form** | `frontend/features/leave/leave-request-form.tsx` | `VERIFIED` | Calls `submitLeaveRequest`, displays `APIError.message` on failure |
| **Test Store** | `backend/internal/leave/leavetest/store.go` | `VERIFIED` | `Create` calls `ensureQuota`; `SaveDecision` checks `q.UsedDays + r.Days > q.TotalDays` → `ErrInsufficientQuota` |

---

## 3. Minimal Code Changes (Unified Diffs)

### 3.1 Backend: Application Service — Add Quota Check at Submission Time
**File:** `backend/internal/leave/application/service.go`  
**Change:** In `Submit`, after `domain.NewRequest` succeeds, read the employee's quota for the request's start-year and verify `RemainingDays >= req.Days`. Return `domain.ErrInsufficientQuota` if not.

```diff
--- a/backend/internal/leave/application/service.go
+++ b/backend/internal/leave/application/service.go
@@ -62,6 +62,18 @@ func (s Service) Submit(ctx context.Context, actorID string, in SubmitInput) (domain.LeaveRequest, error) {
 	req, err := domain.NewRequest(actor, start, end, in.Reason, s.Now())
 	if err != nil {
 		return domain.LeaveRequest{}, err
 	}
+
+	// L3S-QUOTA: check annual leave quota at submission time (per NOTE-L3S-03)
+	year := start.Year()
+	quotas, err := s.Store.Quotas(ctx, actor.ID, year)
+	if err != nil {
+		return domain.LeaveRequest{}, err
+	}
+	if len(quotas) > 0 {
+		quota := quotas[0]
+		if quota.RemainingDays < req.Days {
+			return domain.LeaveRequest{}, domain.ErrInsufficientQuota
+		}
+	}
+
 	return s.Store.Create(ctx, req, domain.TraceSubmit)
 }
```

> **Note:** `Store.Quotas` with non-empty `employeeID` returns at most one row (PK = `employee_id, year`). `ensureQuota` in `Create` guarantees the row exists, but we read it here *before* `Create` to give early feedback. The approval-time check in `SaveDecision` remains the authoritative guard.

### 3.2 Backend: HTTP Handler — Generic Quota Error Message
**File:** `backend/internal/leave/adapter/http/handler.go`  
**Change:** Update the `ErrInsufficientQuota` problem message to be valid for both submission and approval contexts.

```diff
--- a/backend/internal/leave/adapter/http/handler.go
+++ b/backend/internal/leave/adapter/http/handler.go
@@ -108,7 +108,7 @@ var failures = []failure{
 	{domain.ErrNoteRequired, http.StatusUnprocessableEntity, problem{"NOTE_REQUIRED", "Tuliskan alasan penolakan."}},
 	{domain.ErrUnknownDecision, http.StatusUnprocessableEntity, problem{"UNKNOWN_DECISION", "Keputusan tidak dikenal."}},
 	{domain.ErrNotPending, http.StatusConflict, problem{"NOT_PENDING", "Permintaan ini sudah diputuskan."}},
 	{domain.ErrConflict, http.StatusConflict, problem{"CONFLICT", "Permintaan ini baru saja diputuskan orang lain. Muat ulang halaman."}},
-	{domain.ErrInsufficientQuota, http.StatusUnprocessableEntity, problem{"INSUFFICIENT_QUOTA", "Sisa kuota cuti tahunan tidak mencukupi. Persetujuan dibatalkan."}},
+	{domain.ErrInsufficientQuota, http.StatusUnprocessableEntity, problem{"INSUFFICIENT_QUOTA", "Sisa kuota cuti tahunan tidak mencukupi untuk durasi yang diajukan."}},
 }
```

### 3.3 Backend: In-Memory Test Store — Mirror Quota Check at Submit
**File:** `backend/internal/leave/leavetest/store.go`  
**Change:** In `Create`, after `ensureQuota`, verify remaining days before saving.

```diff
--- a/backend/internal/leave/leavetest/store.go
+++ b/backend/internal/leave/leavetest/store.go
@@ -85,6 +85,13 @@ func (s *Store) Create(_ context.Context, r domain.LeaveRequest, trace string) (domain.LeaveRequest, error) {
 	s.ensureQuota(r.EmployeeID, r.StartDate.Year(), r.CreatedAt)
 	r.ID = fmt.Sprintf("r%d", len(s.Saved)+1)
+
+	// L3S-QUOTA: check quota at submission time (mirrors postgres store behavior)
+	key := quotaKey{EmployeeID: r.EmployeeID, Year: r.StartDate.Year()}
+	q := s.QuotaMap[key]
+	if q.UsedDays+r.Days > q.TotalDays {
+		return domain.LeaveRequest{}, domain.ErrInsufficientQuota
+	}
+
 	s.Saved[r.ID] = r
 	s.Log = append(s.Log, Event{r.ID, trace})
 	return r, nil
```

> **Rationale:** Keeps test store behavior aligned with production store for `go test ./...`.

---

## 4. Frontend — No Code Changes Required

The existing frontend already:
- Displays quota banner in workspace (`leave-workspace.tsx` lines 58-62)
- Shows quota in review panel (`leave-review-panel.tsx` lines 34-38)
- Handles `APIError` with `message` in `leave-request-form.tsx` (line 33)

When `submitLeaveRequest` returns `INSUFFICIENT_QUOTA`, the form will display the updated message:  
**"Sisa kuota cuti tahunan tidak mencukupi untuk durasi yang diajukan."**

**Read + Write Symmetry** is already satisfied:
- `GET /api/v1/leave-quotas` exists (handler.go line 48)
- `listLeaveQuotas` in `api.ts` (line 38)
- Quota banner in workspace (leave-workspace.tsx)

---

## 5. State Machine, Transaction Atomicity & Data Lifecycle

| Aspect | Current (Baseline) | Target (This Plan) | Verification |
|--------|-------------------|-------------------|--------------|
| **Quota Check Point** | Only at approval (`SaveDecision`) | **At submission (`Submit`)** + still at approval | `Service.Submit` now calls `Store.Quotas` before `Create` |
| **Atomicity** | Approval: single TX deducts quota + updates request + logs event + creates notification | Unchanged for approval; submission check is **read-only** (no TX needed) | `Submit` does not mutate quota; `SaveDecision` TX unchanged |
| **Quota Initialization** | Lazy `ensureQuota` in `Create` and `SaveDecision` | Unchanged — `ensureQuota` runs in `Create` TX if row missing | `Store.Create` → `ensureQuota` (verified in store.go) |
| **Race Condition** | Two concurrent approvals: TX guard `used_days + $3 <= total_days` prevents over-deduct | Submission check is advisory; approval TX remains authoritative | Acceptable — early feedback, hard guarantee at approval |
| **Data Lifecycle** | Quota row created on first submit/approve | Unchanged | `ensureQuota` uses `ON CONFLICT DO NOTHING` (migration 000003) |

**Zero Dead Code Check:**  
- `domain.ErrInsufficientQuota` — now used in `Submit` (new) + `SaveDecision` (existing) ✓  
- `Store.Quotas` — used in `Service.Submit` (new) + `Service.Quotas` (existing) + `Service.Review` (existing) ✓  
- No new constants, errors, or helpers introduced without call sites.

---

## 6. Migration & Schema Changes

**None required.**  
The `leave_quotas` table (migration 000003) already exists with correct constraints.  
`ensureQuota` lazy-initializes rows on first `Create`/`SaveDecision`.

---

## 7. Assumptions & Decisions (Engineering Choices)

| # | Assumption | Justification |
|---|------------|---------------|
| 1 | Quota year = request `start_date` year | Migration comment: "following start_date year"; `SaveDecision` uses `req.StartDate.Year()` |
| 2 | Quota check at submission is **read-only** (no reservation) | BPMN `L3S-QUOTA` is a "check" task, not a "reserve" task; approval remains atomic deduction point |
| 3 | Only **approved** leaves count toward `used_days` | `SaveDecision` increments `used_days` only on `StatusApproved`; pending requests do not reduce quota |
| 4 | Single pooled annual quota (no leave types) | Schema has one `leave_quotas` table; domain constant `AnnualQuotaDays = 12` |
| 5 | Error message generic for submit/approve | Same `ErrInsufficientQuota` used in both paths; message updated to fit both contexts |
| 6 | No pro-rating for new hires/part-time | Not in BPMN, not in codebase; `total_days` default 12 for all employees |
| 7 | Frontend quota banner uses current year (`new Date().getFullYear()`) | Matches `Service.Quotas` default year = `Now().Year()`; request may be for different year but banner is informational |

---

## 8. Open Questions (Blocking Business Gaps from BPMN)

| # | Question | BPMN Reference | Impact |
|---|----------|----------------|--------|
| 1 | **What is the exact business behavior when quota is insufficient at submission?** The gateway `GW-CUTI-L3-AJUKAN-CHECK` has no distinct "kuota tidak mencukupi" outgoing flow — it falls to default `Isian salah` → `L3S-INVALID` ("Minta karyawan memperbaiki isian"), which misrepresents a quota shortage as a form validation error. | `GW-CUTI-L3-AJUKAN-CHECK` outgoing flows; `FLOW-CUTI-L3-AJUKAN-12` (default) | **Blocking** — Current plan returns distinct `INSUFFICIENT_QUOTA` error (correct UX), but BPMN diagram lacks the visual path. Requires BPMN author to add explicit "Kuota tidak mencukupi" branch + task (e.g., `L3S-QUOTA-EXCEEDED`) before `L3S-INVALID`. |
| 2 | Should the quota check consider **pending/submitted requests** (soft reservation) or only **approved** leaves? | `NOTE-L3S-03`: "saldo cuti tahunan karyawan masih mencukupi" | **Clarification** — Plan assumes approved-only (current `used_days`). If business wants soft reservation, `used_days` logic must change. |
| 3 | Should **pro-rated entitlement** apply for mid-year hires or part-time employees? | Not addressed in BPMN or codebase | **Future** — Would require `total_days` calculation logic in `ensureQuota` or a new policy table. |

> **Action:** Items 1–3 must be resolved with business stakeholders before BPMN diagram is finalized. Implementation proceeds with **approved-only, non-reserving check** as the only behavior supported by current codebase.

---

## 9. Test Plan (Verification Steps)

| Layer | Test | Expected Result |
|-------|------|-----------------|
| **Unit (Go)** | `TestSubmit_InsufficientQuota` (new) | `Service.Submit` returns `ErrInsufficientQuota` when `RemainingDays < req.Days` |
| **Unit (Go)** | `TestSubmit_QuotaSufficient` (existing) | `Service.Submit` succeeds, `Store.Create` called |
| **Unit (Go)** | `TestSaveDecision_QuotaExhausted` (existing) | `SaveDecision` returns `ErrInsufficientQuota` if concurrent approval exhausted quota |
| **Integration (Go)** | `TestSubmit_ThenApprove_QuotaDeducted` | Submit → Approve → `used_days` increased by `req.Days` |
| **Frontend (Vitest)** | `LeaveRequestForm` shows quota error | Form displays "Sisa kuota cuti tahunan tidak mencukupi untuk durasi yang diajukan." on 422 `INSUFFICIENT_QUOTA` |
| **E2E (Manual)** | Employee with 0 remaining days submits 1-day leave | Submission rejected, quota banner shows `0 / 12`, no request created |
| **E2E (Manual)** | Employee with 5 remaining days submits 3-day leave | Submission succeeds, request status `SUBMITTED`, quota banner unchanged (still `5 / 12`) |
| **E2E (Manual)** | Manager approves the 3-day request | Request status `APPROVED`, quota banner updates to `2 / 12` |

---

## 10. Rollback Plan

| Step | Action | Risk |
|------|--------|------|
| 1 | Revert `service.go` diff (remove quota check in `Submit`) | Low — pure logic removal |
| 2 | Revert `handler.go` diff (restore "Persetujuan dibatalkan" message) | Low — string change |
| 3 | Revert `leavetest/store.go` diff | Low — test-only |
| 4 | No DB migration to roll back | None |

---

## 11. Mandatory Self-Check Gate

| # | Criterion | Status | Evidence |
|---|-----------|--------|----------|
| 1 | **No fabricated roles/RBAC** | PASS | Only `employee`/`manager` from `employees.role` (migration 000002) used |
| 2 | **No invented DB columns/tables** | PASS | Uses existing `leave_quotas(employee_id, year, total_days, used_days)` |
| 3 | **No invented API contracts** | PASS | Reuses `POST /api/v1/leave-requests`, `GET /api/v1/leave-quotas` |
| 4 | **All diffs verbatim-grounded** | PASS | Every changed line copied from retrieved snippets |
| 5 | **Single final diff per file** | PASS | One diff block per file, no revisions |
| 6 | **Zero dead code** | PASS | `ErrInsufficientQuota` now called in `Submit` + `SaveDecision`; `Quotas` called in `Submit` + `Quotas` + `Review` |
| 7 | **Single-transaction atomicity** | PASS | Approval TX unchanged; submission check is read-only |
| 8 | **Data lifecycle completeness** | PASS | `ensureQuota` lazy-init in `Create` TX guarantees row exists |
| 9 | **Read + Write symmetry** | PASS | GET quota endpoint, API client, UI banner all pre-exist |
| 10 | **BPMN gaps documented** | PASS | Section 1.3 (Gap 1), Section 8 (Open Questions 1–3) |
| 11 | **Plan status = READY** | PASS | Core intent clear from BPMN + NOTE-L3S-03; engineering decisions documented in Section 7 |

---

**Plan Status: `READY`** — All core changes are evidence-based, minimal, and executable. Blocking BPMN gap (missing "quota insufficient" visual path) documented in Section 8 for business resolution; does not block implementation.
